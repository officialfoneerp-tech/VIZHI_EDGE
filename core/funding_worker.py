"""Isolated funding-settlement worker (V14.1 A05, hardened in V14.2 B01/B02/B05).

Funding settlement talks to a venue. Venues are sometimes slow, rate-limited
or down; the trading loop must never wait for one.

Three defects found by the second independent audit and fixed here:

B01 — **a deferral was never retried.** `_requeue()` refused to re-queue a key
that was still in `_pending`, and `_pending` is only cleared in `_work()`'s
`finally`, so a deferred book was dropped from the queue for ever unless an
unrelated caller happened to enqueue it again. State now lives in `_pending`
itself (with a retry time), so a deferral or a failure always schedules its own
next attempt.

B02 — **one circuit breaker for the whole process.** A Binance outage opened the
breaker for every book, including healthy Gate.io books and other customers'
books, which were then skipped until that backoff expired. Breakers are now
per book (and per failing venue when the settlement reports one), and the queue
is round-robin so a slow book cannot starve the others.

B05 — **deadlines were measured on the wall clock.** `main.py` builds the
worker without a clock, so `clock=time.time` was handed to `settle_book()` as
its *monotonic* deadline source: an NTP step forwards expired every budget
instantly, a step backwards suspended it for as long as the step (and made
`join()` spin for ever). All worker timing now uses `time.monotonic`; the wall
clock is used only to stamp history entries.

The worker owns no session between calls: `settle_book` opens and closes its
own session, so the thread is safe alongside the engine's sessions.

V15 final acceptance adds the remaining operational guarantees:

* **bounded concurrency** (`max_workers`, default 2) so one venue's slow call
  cannot hold every other book behind it;
* **venue-scoped breakers** are enforced on the settlement path
  (`skip_venues`), so an open breaker prevents that venue's requests while a
  healthy venue in the same or another book still progresses;
* a **per-book scope cursor** continues after the last attempted scope, so a
  budget-limited pass cannot restart at the same early scopes for ever.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BUDGET_S = 15.0
# A cold process has to resolve every scope and its venue evidence before
# the first settlement can be booked; a 5 s pass deferred scopes at startup
# and at boundaries (V16.3 first sample, 02:04 sample). The first pass per
# book therefore gets a larger, explicit warm-up budget.
DEFAULT_WARMUP_BUDGET_S = 30.0
DEFAULT_INTERVAL_S = 60.0        # retry a deferred book before the next sample
DEFAULT_BACKOFF_S = (60, 300, 900, 1800, 3600)
DEFAULT_MAX_WORKERS = 3           # bounded concurrency, never one per customer
IDLE_SLEEP_S = 0.05


def key_done(completed, key):
    return key in completed


class FundingWorker:
    def __init__(self, db, service=None, instrument_lookup=None,
                 budget_s=DEFAULT_BUDGET_S, retry_interval_s=DEFAULT_INTERVAL_S,
                 warmup_budget_s=DEFAULT_WARMUP_BUDGET_S,
                 max_history=50, settle=None,
                 backoff_s=DEFAULT_BACKOFF_S,
                 max_workers=DEFAULT_MAX_WORKERS):
        self.db = db
        self.service = service
        self.instrument_lookup = instrument_lookup
        self.budget_s = float(budget_s)
        self.warmup_budget_s = max(float(warmup_budget_s), self.budget_s)
        self.retry_interval_s = float(retry_interval_s)
        self.backoff_s = tuple(backoff_s) or (0.0,)
        self.max_history = int(max_history)
        self.max_workers = max(1, int(max_workers))
        # B05: the deadline/backoff clock is ALWAYS monotonic. V14.1 accepted
        # a caller clock and `main.py` (which passes none) ended up handing
        # `time.time` to the settlement budget; a clock parameter that can
        # break the guarantee is not worth keeping.
        self._clock = time.monotonic
        self._settle = settle
        self._queue = deque()
        self._pending = {}            # key -> state dict
        self._completed = {}          # key -> final state, for status()
        self._breakers = {}           # (key, venue|None) -> state dict
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread = None
        self._executor = None
        self._stop = threading.Event()
        self._history = []
        self.stats = {'enqueued': 0, 'settled': 0, 'failed': 0,
                      'deferred': 0, 'retried': 0,
                      'max_duration_s': 0.0}

    # -- public API ------------------------------------------------------
    def enqueue(self, user_id, strategy):
        """Queue one book. Never blocks, never raises. Returns True if queued."""
        key = (int(user_id), str(strategy))
        with self._lock:
            if key in self._pending:
                # Already scheduled (running or waiting): do not duplicate.
                return False
            self._pending[key] = {'next_at': 0.0, 'failures': 0,
                                  'ok': None, 'deferred': 0,
                                  'venue': None, 'attempts': 0,
                                  'running': False, 'scope_cursor': None}
            self.stats['enqueued'] += 1
            self._queue.append(key)
        self._wake.set()
        return True

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop.clear()
            try:
                self._executor = ThreadPoolExecutor(
                    max_workers=self.max_workers,
                    thread_name_prefix='funding-settle')
            except TypeError:
                # A test/embedding executor may not accept the naming kwarg.
                self._executor = ThreadPoolExecutor(
                    max_workers=self.max_workers)
            self._thread = threading.Thread(target=self._run,
                                            name='funding-worker', daemon=True)
            self._thread.start()
        return self

    def stop(self, timeout=2.0):
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._thread = None
        executor, self._executor = self._executor, None
        if executor is not None:
            # Do not wait for a venue call that is already in flight: its
            # own settlement budget bounds it, and shutdown must not turn a
            # process stop into a multi-second block.
            shutdown = getattr(executor, 'shutdown', None)
            if callable(shutdown):
                shutdown(wait=False, cancel_futures=False)

    def join(self, timeout=10.0):
        """Wait until nothing is pending (tests). Returns True when drained."""
        end = self._clock() + float(timeout)
        while self._clock() < end:
            with self._lock:
                if not self._pending:
                    return True
            time.sleep(0.01)
        return False

    def status(self):
        now = self._clock()
        with self._lock:
            books = {}
            for (uid, strategy), st in {**self._completed,
                                        **self._pending}.items():
                books[f'{uid}/{strategy}'] = {
                    'attempts': st['attempts'],
                    'failures': st['failures'],
                    'deferred': st['deferred'],
                    'ok': bool(st['ok']) if st['ok'] is not None else None,
                    'running': bool(st.get('running')),
                    'circuit_open': st['next_at'] > now,
                    'retry_in_s': round(max(0.0, st['next_at'] - now), 3),
                    'venue': st.get('venue'),
                    'scope_cursor': st.get('scope_cursor'),
                    'done': key_done(self._completed, (uid, strategy)),
                }
            breakers = {}
            for (uid, strategy), venue in self._breakers:
                b = self._breakers[((uid, strategy), venue)]
                breakers[f'{uid}/{strategy}@{venue or "*"}'] = {
                    'failures': b['failures'],
                    'open': b['next_at'] > now,
                    'retry_in_s': round(max(0.0, b['next_at'] - now), 3),
                }
            # V16.5 (audit M3): "ready" used to be `not pending`, which was
            # vacuously true before any book was enqueued. A book is ready
            # only when nothing is queued *and* at least one settle has
            # completed in this process.
            ready = (not self._pending
                     and int(self.stats.get('settled') or 0) > 0)
            return {'pending': sorted(f'{u}/{s}' for u, s in self._pending),
                    'ready': ready,
                    'books': books, 'breakers': breakers,
                    'max_workers': self.max_workers,
                    'running': sum(1 for st in self._pending.values()
                                   if st.get('running')),
                    'history': list(self._history[-self.max_history:]),
                    **self.stats}

    # -- internals -------------------------------------------------------
    def _settle_one(self, user_id, strategy, state=None, skip_venues=None):
        if self._settle is not None:
            return self._settle(user_id, strategy)
        from core.paper_funding import settle_book
        warm = bool((state or {}).get('warmed'))
        budget = self.budget_s if warm else self.warmup_budget_s
        return settle_book(
            self.db, user_id, strategy, service=self.service,
            instrument_lookup=self.instrument_lookup,
            budget_s=budget,
            # B05: a monotonic deadline, whatever the worker was given.
            monotonic=time.monotonic,
            # V15: continue after the last attempted scope, and do not ask a
            # venue whose own breaker is open.
            scope_cursor=(state or {}).get('scope_cursor'),
            skip_venues=tuple(skip_venues or ()))

    def _record(self, entry):
        with self._lock:
            self._history.append(entry)
            if len(self._history) > self.max_history:
                self._history = self._history[-self.max_history:]

    def _run(self):
        executor = self._executor
        inflight = {}
        while not self._stop.is_set():
            dispatched = False
            while len(inflight) < self.max_workers and not self._stop.is_set():
                item = self._next_runnable()
                if item is None:
                    break
                key, state = item
                with self._lock:
                    state['running'] = True
                inflight[executor.submit(self._work, key, state)] = key
                dispatched = True
            if inflight:
                done, _ = wait(list(inflight), timeout=IDLE_SLEEP_S,
                               return_when=FIRST_COMPLETED)
                for future in done:
                    key = inflight.pop(future, None)
                    try:
                        future.result()
                    except Exception as exc:     # noqa: BLE001 - never dies
                        logger.warning(f'funding worker task error: '
                                       f'{type(exc).__name__}: {exc}')
                        with self._lock:
                            state = self._pending.get(key)
                        if state is not None:
                            state['running'] = False
                            self._fail(key, state, [state.get('venue')])
                    else:
                        with self._lock:
                            state = self._pending.get(key)
                            if state is not None:
                                state['running'] = False
                continue
            if not dispatched:
                self._wake.wait(IDLE_SLEEP_S)
                self._wake.clear()

    def _next_runnable(self):
        """Pop the next due key, round-robin; None when everything is running.

        Bounded concurrency means several books run at once. The queue is
        still round-robin: one book that is retried often cannot take every
        slot ahead of the others.
        """
        now = self._clock()
        with self._lock:
            if not self._queue:
                return None
            for _ in range(len(self._queue)):
                key = self._queue.popleft()
                state = self._pending.get(key)
                if state is None:                # completed/removed
                    continue
                if state.get('running'):
                    self._queue.append(key)
                    continue
                if state['next_at'] <= now:
                    return key, state
                self._queue.append(key)          # still backing off
        return None

    def _work(self, key, state):
        user_id, strategy = key
        started = self._clock()
        with self._lock:
            state['attempts'] += 1
        try:
            result = self._settle_one(
                user_id, strategy, state=state,
                skip_venues=self._blocked_venues(key))
            duration = self._clock() - started
            result = result if isinstance(result, dict) else {}
            deferred = bool(result.get('deferred'))
            ok = bool(result.get('ok'))
            failing = list(result.get('failing_venues') or [])
            all_venues = list(result.get('venues') or [])
            if failing:
                state['venue'] = failing[0]
            if 'scope_cursor' in result:
                state['scope_cursor'] = result.get('scope_cursor')
            with self._lock:
                self.stats['settled'] += 1
                self.stats['max_duration_s'] = round(
                    max(self.stats['max_duration_s'], duration), 3)
                if deferred:
                    self.stats['deferred'] += 1
                    state['deferred'] += 1
            self._record({
                'user_id': user_id, 'strategy': strategy,
                'at': datetime.now(timezone.utc).isoformat(),
                'duration_s': round(duration, 3),
                'coverage': result.get('coverage'),
                'booked': result.get('booked'),
                'deferred': deferred,
                'failing_venues': failing,
                'errors': (result.get('errors') or [])[:3],
            })
            if deferred:
                # B01: schedule the retry on the pending entry itself. The key
                # is already pending, so `enqueue()` would refuse; appending it
                # to the queue is what makes the retry happen at all.
                self._schedule_retry(key, state, self.retry_interval_s)
                return
            if ok:
                self._clear_breakers(key)
                with self._lock:
                    state['ok'] = True
                    state['warmed'] = True
                    state['running'] = False
                    state['next_at'] = 0.0
                    self._pending.pop(key, None)
                    self._completed[key] = dict(state)
                    while len(self._completed) > 200:
                        self._completed.pop(next(iter(self._completed)))
                return
            self._fail(key, state, failing or [state.get('venue')],
                       all_venues=all_venues)
        except Exception as exc:                 # noqa: BLE001 - reported
            with self._lock:
                self.stats['failed'] += 1
            self._record({'user_id': user_id, 'strategy': strategy,
                          'at': datetime.now(timezone.utc).isoformat(),
                          'error': f'{type(exc).__name__}: {exc}'})
            logger.warning(f'funding worker: {user_id}/{strategy} failed: '
                           f'{type(exc).__name__}: {exc}')
            self._fail(key, state, [state.get('venue')])

    def _blocked_venues(self, key):
        """Venues whose per-book breaker is open; their requests are skipped."""
        now = self._clock()
        with self._lock:
            return sorted({venue for (book, venue), b in self._breakers.items()
                           if book == key and venue and b['next_at'] > now})

    def _clear_breakers(self, key):
        with self._lock:
            for bkey in [b for b in self._breakers if b[0] == key]:
                self._breakers.pop(bkey, None)

    def _schedule_retry(self, key, state, delay_s):
        with self._lock:
            if key not in self._pending:
                return
            state['next_at'] = self._clock() + float(delay_s)
            self.stats['retried'] += 1
            if key not in self._queue:
                self._queue.append(key)

    def _fail(self, key, state, venues, all_venues=None):
        """Record a failure and open the breaker for THIS book (and venue).

        A book with several venues is not held back entirely when only one
        venue failed: the next pass runs immediately and `skip_venues` leaves
        the open venue out while the healthy venue settles.
        """
        now = self._clock()
        with self._lock:
            state['failures'] += 1
            state['ok'] = False
            step = self.backoff_s[min(state['failures'] - 1,
                                      len(self.backoff_s) - 1)]
            for venue in (list(venues) or [None]):
                bkey = (key, venue)
                b = self._breakers.setdefault(bkey, {'failures': 0,
                                                     'next_at': 0.0})
                b['failures'] += 1
                b['next_at'] = now + float(self.backoff_s[min(
                    b['failures'] - 1, len(self.backoff_s) - 1)])
            remaining = set(all_venues or ())
            if remaining:
                blocked = {v for v in remaining
                           if self._breakers.get((key, v), {}).get('next_at', 0) > now}
                state['next_at'] = 0.0 if blocked != remaining else now + float(step)
            else:
                state['next_at'] = now + float(step)
            self.stats['retried'] += 1
            if key not in self._queue:
                self._queue.append(key)
