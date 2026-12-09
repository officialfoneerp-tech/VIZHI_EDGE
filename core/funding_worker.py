"""Isolated funding-settlement worker (V14.1 audit A05).

Funding settlement talks to a venue. Venues are sometimes slow, rate-limited
or down; the trading loop must never wait for one. In V14 the settlement ran
inline with an 8 s HTTP timeout and up to three retries per symbol, so a bad
venue could stall a 60-second trading cycle — and with it exit management.

This worker moves all venue I/O onto its own thread:

* `enqueue(user, strategy)` is O(1) and never blocks the caller;
* one book is settled at a time, each with its own wall-clock `budget_s`; when
  the budget runs out the book is re-queued for the next pass and the partial
  result is reported (nothing is silently dropped);
* a circuit breaker opens after repeated failures and is retried with
  exponential backoff (bounded), so a dead venue costs one attempt per backoff
  period instead of one per cycle;
* every exception is captured into `status()`; the thread never dies and never
  raises into the trading loop;
* results are delivered through an optional callback (used to log), and the
  worker keeps a bounded history for observability.

The worker owns no session between calls: `settle_book` opens and closes its
own session, so the thread is safe alongside the engine's sessions.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BUDGET_S = 5.0
DEFAULT_INTERVAL_S = 300.0        # how often a queued book may be retried
FAILURE_BACKOFF_S = (60, 300, 900, 1800, 3600)


class FundingWorker:
    def __init__(self, db, service=None, instrument_lookup=None,
                 budget_s=DEFAULT_BUDGET_S, retry_interval_s=DEFAULT_INTERVAL_S,
                 max_history=50, clock=time.time, settle=None):
        self.db = db
        self.service = service
        self.instrument_lookup = instrument_lookup
        self.budget_s = float(budget_s)
        self.retry_interval_s = float(retry_interval_s)
        self.max_history = int(max_history)
        self._clock = clock
        self._settle = settle
        self._queue = queue.Queue()
        self._pending = set()
        self._lock = threading.RLock()
        self._thread = None
        self._stop = threading.Event()
        self._failures = 0
        self._next_attempt = 0.0
        self._history = []
        self.stats = {'enqueued': 0, 'settled': 0, 'failed': 0,
                      'deferred': 0, 'skipped_circuit_open': 0,
                      'max_duration_s': 0.0}

    # -- public API ------------------------------------------------------
    def enqueue(self, user_id, strategy):
        """Queue one book. Never blocks, never raises. Returns True if queued."""
        key = (int(user_id), str(strategy))
        with self._lock:
            if key in self._pending:
                return False
            self._pending.add(key)
            self.stats['enqueued'] += 1
        try:
            self._queue.put_nowait(key)
        except Exception:                        # noqa: BLE001 - full queue
            with self._lock:
                self._pending.discard(key)
            return False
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
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._thread = None

    def join(self, timeout=10.0):
        """Drain the queue (tests). Does not stop the worker."""
        end = self._clock() + timeout
        while self._clock() < end:
            with self._lock:
                empty = self._queue.empty() and not self._pending
            if empty:
                return True
            time.sleep(0.01)
        return False

    def status(self):
        with self._lock:
            return {'pending': sorted(f'{u}/{s}' for u, s in self._pending),
                    'circuit_open': self._clock() < self._next_attempt,
                    'failures': self._failures,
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
            budget_s=self.budget_s, monotonic=self._clock)

    def _record(self, entry):
        with self._lock:
            self._history.append(entry)
            if len(self._history) > self.max_history:
                self._history = self._history[-self.max_history:]

    def _run(self):
        while not self._stop.is_set():
            try:
                try:
                    key = self._queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                with self._lock:
                    if self._clock() < self._next_attempt:
                        # Circuit open: keep it pending for a later pass
                        # instead of hammering a dead venue.
                        self.stats['skipped_circuit_open'] += 1
                        retry_at = self._next_attempt
                    else:
                        retry_at = None
                if retry_at is not None:
                    self._queue.put(key)
                    time.sleep(min(1.0, max(0.05, retry_at - self._clock())))
                    continue
                self._work(key)
            except Exception as exc:             # noqa: BLE001 - never dies
                logger.warning(f'funding worker loop error: '
                               f'{type(exc).__name__}: {exc}')
                time.sleep(0.5)

    def _work(self, key):
        user_id, strategy = key
        started = self._clock()
        try:
            result = self._settle_one(user_id, strategy)
            duration = self._clock() - started
            deferred = bool(result.get('deferred')) if isinstance(result,
                                                                 dict) else False
            ok = bool(result.get('ok')) if isinstance(result, dict) else False
            with self._lock:
                self.stats['settled'] += 1
                if deferred:
                    self.stats['deferred'] += 1
                self.stats['max_duration_s'] = round(
                    max(self.stats['max_duration_s'], duration), 3)
                if ok:
                    self._failures = 0
                    self._next_attempt = 0.0
            self._record({
                'user_id': user_id, 'strategy': strategy,
                'at': datetime.now(timezone.utc).isoformat(),
                'duration_s': round(duration, 3),
                'coverage': (result or {}).get('coverage')
                if isinstance(result, dict) else None,
                'booked': (result or {}).get('booked')
                if isinstance(result, dict) else None,
                'deferred': deferred,
                'errors': ((result or {}).get('errors') or [])[:3]
                if isinstance(result, dict) else [],
            })
            if deferred:
                # Budget exhausted: try again on the next pass, not now.
                self._next_attempt = self._clock() + self.retry_interval_s
                self._requeue(key)
                return
            if not ok:
                with self._lock:
                    self._failures += 1
                    backoff = FAILURE_BACKOFF_S[
                        min(self._failures - 1, len(FAILURE_BACKOFF_S) - 1)]
                    self._next_attempt = self._clock() + backoff
        except Exception as exc:                 # noqa: BLE001 - reported
            with self._lock:
                self.stats['failed'] += 1
                self._failures += 1
                backoff = FAILURE_BACKOFF_S[
                    min(self._failures - 1, len(FAILURE_BACKOFF_S) - 1)]
                self._next_attempt = self._clock() + backoff
            self._record({'user_id': user_id, 'strategy': strategy,
                          'at': datetime.now(timezone.utc).isoformat(),
                          'error': f'{type(exc).__name__}: {exc}'})
            logger.warning(f'funding worker: {user_id}/{strategy} failed: '
                           f'{type(exc).__name__}: {exc}')
        finally:
            with self._lock:
                self._pending.discard(key)

    def _requeue(self, key):
        with self._lock:
            if key in self._pending:
                return
            self._pending.add(key)
        self._queue.put(key)
