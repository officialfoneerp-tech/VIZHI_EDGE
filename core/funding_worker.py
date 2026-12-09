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
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BUDGET_S = 5.0
DEFAULT_INTERVAL_S = 300.0        # how often a deferred book may be retried
DEFAULT_BACKOFF_S = (60, 300, 900, 1800, 3600)
IDLE_SLEEP_S = 0.05


def key_done(completed, key):
    return key in completed


class FundingWorker:
    def __init__(self, db, service=None, instrument_lookup=None,
                 budget_s=DEFAULT_BUDGET_S, retry_interval_s=DEFAULT_INTERVAL_S,
                 max_history=50, settle=None,
                 backoff_s=DEFAULT_BACKOFF_S):
        self.db = db
        self.service = service
        self.instrument_lookup = instrument_lookup
        self.budget_s = float(budget_s)
        self.retry_interval_s = float(retry_interval_s)
        self.backoff_s = tuple(backoff_s) or (0.0,)
        self.max_history = int(max_history)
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
                                  'venue': None, 'attempts': 0}
            self.stats['enqueued'] += 1
            self._queue.append(key)
        self._wake.set()
        return True

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self
            self._stop.clear()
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
                    'circuit_open': st['next_at'] > now,
                    'retry_in_s': round(max(0.0, st['next_at'] - now), 3),
                    'venue': st.get('venue'),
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
            return {'pending': sorted(f'{u}/{s}' for u, s in self._pending),
                    'books': books, 'breakers': breakers,
                    'history': list(self._history[-self.max_history:]),
                    **self.stats}

    # -- internals -------------------------------------------------------
    def _settle_one(self, user_id, strategy):
        if self._settle is not None:
            return self._settle(user_id, strategy)
        from core.paper_funding import settle_book
        return settle_book(
            self.db, user_id, strategy, service=self.service,
            instrument_lookup=self.instrument_lookup,
            budget_s=self.budget_s,
            # B05: a monotonic deadline, whatever the worker was given.
            monotonic=time.monotonic)

    def _record(self, entry):
        with self._lock:
            self._history.append(entry)
            if len(self._history) > self.max_history:
                self._history = self._history[-self.max_history:]

    def _run(self):
        while not self._stop.is_set():
            item = self._next_runnable()
            if item is None:
                self._wake.wait(IDLE_SLEEP_S)
                self._wake.clear()
                continue
            key, state = item
            try:
                self._work(key, state)
            except Exception as exc:             # noqa: BLE001 - never dies
                logger.warning(f'funding worker loop error: '
                               f'{type(exc).__name__}: {exc}')
                time.sleep(0.2)

    def _next_runnable(self):
        """Pop the next due key, round-robin; None when everything is waiting.

        Fairness matters: with one queue drained in order, a book that is
        retried every 50 ms (deferred) would delay every book behind it.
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
                if state['next_at'] <= now:
                    return key, state
                self._queue.append(key)          # still backing off
        return None

    def _work(self, key, state):
        user_id, strategy = key
        started = self._clock()
        state['attempts'] += 1
        try:
            result = self._settle_one(user_id, strategy)
            duration = self._clock() - started
            result = result if isinstance(result, dict) else {}
            deferred = bool(result.get('deferred'))
            ok = bool(result.get('ok'))
            failing = list(result.get('failing_venues') or [])
            if failing:
                state['venue'] = failing[0]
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
                'errors': (result.get('errors') or [])[:3],
            })
            if deferred:
                # B01: schedule the retry on the pending entry itself. The key
                # is already pending, so `enqueue()` would refuse; appending it
                # to the queue is what makes the retry happen at all.
                self._schedule_retry(key, state, self.retry_interval_s)
                return
            if ok:
                with self._lock:
                    state['ok'] = True
                    state['next_at'] = 0.0
                    self._pending.pop(key, None)
                    self._completed[key] = dict(state)
                    while len(self._completed) > 200:
                        self._completed.pop(next(iter(self._completed)))
                return
            self._fail(key, state, failing or [state.get('venue')])
        except Exception as exc:                 # noqa: BLE001 - reported
            with self._lock:
                self.stats['failed'] += 1
            self._record({'user_id': user_id, 'strategy': strategy,
                          'at': datetime.now(timezone.utc).isoformat(),
                          'error': f'{type(exc).__name__}: {exc}'})
            logger.warning(f'funding worker: {user_id}/{strategy} failed: '
                           f'{type(exc).__name__}: {exc}')
            self._fail(key, state, [state.get('venue')])

    def _schedule_retry(self, key, state, delay_s):
        with self._lock:
            if key not in self._pending:
                return
            state['next_at'] = self._clock() + float(delay_s)
            self.stats['retried'] += 1
            if key not in self._queue:
                self._queue.append(key)

    def _fail(self, key, state, venues):
        """Record a failure and open the breaker for THIS book (and venue)."""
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
            state['next_at'] = now + float(step)
            self.stats['retried'] += 1
            if key not in self._queue:
                self._queue.append(key)
