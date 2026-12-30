"""
StatBatch: the minute values of the statistics written as one block (PRIO 164 S3, M3 of
DEV-Core/planung/SKIZZE_P164_SD_SCHONUNG.md; finding B2: every minute value was a commit of its own, ~14 kB of WAL
pages each for a few hundred bytes).

One thread ('StatBatch') looks every POLL_S whether a flush is due: every cfg/sd_mode.effective('stat_flush_s')
(60 s without the SD mode, 600 s from the factory with it). A flush
    1. calls the sources with their own transaction (ConnHistory: its error path - a block, then entry by entry with
       the refused ones kept in popt_cfg.popt - must keep its own commit; inside a foreign transaction a failed
       block would be retried while its first rows were committed: doubles);
    2. calls all other sources inside ONE db.transaction(): port statistics with the run time row, peer_params.
So the database sees at most two commits per flush instead of about ten per minute.

While the batch runs (holding()) the old writers only collect: PortStatistic's writer thread is not started,
ConnHistWorker and PeerParamsWriter skip their rounds, the core tasker writes neither. When it stops (PoPT end,
before the sources' own last writes) or never started (no database, tests), they work exactly as before.
The price (section 6 of the sketch): a power cut loses at most one flush interval of these values. A clean end
writes everything: stop() flushes once, then the sources' save paths write what came after.

A source never stops the others: its exception is logged (throttled) and the flush goes on. Tk-free.
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

POLL_S = 1.0                # the thread looks this often whether a flush is due
TX_BUDGET_S = 1.0           # peer_params inside the transaction at most this long (the DB lock is held meanwhile)


def flush_interval() -> float:
    """ seconds between two flushes: the SD mode's stat_flush_s while it is active, else 60 (cfg/sd_mode) """
    try:
        from cfg import sd_mode
        return float(sd_mode.effective('stat_flush_s'))
    except Exception:       # noqa: BLE001 - the normal interval, never no flush at all
        return 60.0


class StatBatch:
    def __init__(self, get_db, clock=time.monotonic, interval=None):
        """ get_db: callable -> the database (with transaction()) or None. interval: fixed seconds (tests), else
            flush_interval() at every look """
        self._get_db = get_db
        self._clock = clock
        self._interval = interval
        self._own_tx = []           # (name, fn) with a transaction of their own, first
        self._in_tx = []            # (name, fn) inside the one transaction
        self._flush_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._last = clock()
        self.flushes = 0            # tests / status: flushes done

    # ------------------------------------------------------------------ sources
    def register(self, name: str, fn, own_tx: bool = False):
        """ fn() -> rows written (int, None counts 0); called in the batch thread or the caller of flush() """
        target = self._own_tx if own_tx else self._in_tx
        target[:] = [(n, f) for n, f in target if n != name] + [(name, fn)]

    def sources(self) -> tuple:
        return tuple(n for n, _f in self._own_tx) + tuple(n for n, _f in self._in_tx)

    # ------------------------------------------------------------------ flush
    def interval(self) -> float:
        return float(self._interval) if self._interval is not None else flush_interval()

    def due(self) -> bool:
        return self._clock() - self._last >= self.interval()

    def flush(self) -> int:
        """ one flush now (any thread, one at a time): rows written """
        with self._flush_lock:
            self._last = self._clock()
            written = 0
            for name, fn in list(self._own_tx):
                written += self._call(name, fn)
            inside = list(self._in_tx)
            db = self._get_db() if callable(self._get_db) else None
            if inside and db is not None and callable(getattr(db, 'transaction', None)):
                try:
                    with db.transaction():
                        for name, fn in inside:
                            written += self._call(name, fn)
                except Exception as ex:     # noqa: BLE001 - the commit failed: the database layer logged it
                    log_throttled(logger, logging.ERROR, 'stat_batch_tx', f'StatBatch: block not written: {ex!r}')
            self.flushes += 1
            return written

    @staticmethod
    def _call(name, fn) -> int:
        try:
            n = fn()
            return n if isinstance(n, int) and not isinstance(n, bool) else 0
        except Exception as ex:     # noqa: BLE001 - one source never stops the others
            log_throttled(logger, logging.ERROR, ('stat_batch', name), f'StatBatch: {name} failed: {ex!r}',
                          exc_info=True)
            return 0

    # ------------------------------------------------------------------ thread
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        self._stop.clear()
        self._last = self._clock()
        self._thread = threading.Thread(target=self._run, name='StatBatch', daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 3.0) -> bool:
        """ ends the thread after one last flush; True if it ended. The sources write on their own afterwards """
        self._stop.set()
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)        # running (holding) stays True until the last flush is done
        if thread.is_alive():
            logger.warning(f'StatBatch: still writing after {timeout} s (database slow), the sources write '
                           f'their rest themselves')
            return False
        if self._thread is thread:
            self._thread = None
        return True

    def _run(self):
        try:
            while not self._stop.wait(POLL_S):
                if self.due():
                    self.flush()
            self.flush()
        except Exception as ex:     # noqa: BLE001 - the sources write on their own again
            logger.error(f'StatBatch: ended unexpectedly, the sources write on their own again: {ex!r}',
                         exc_info=True)


# ---------------------------------------------------------------------- the batch of this PoPT
_BATCH = [None]
_LOCK = threading.Lock()


def holding() -> bool:
    """ True while the batch thread runs: the old writers then only collect """
    batch = _BATCH[0]
    return batch is not None and batch.running


def current():
    return _BATCH[0]


def start(get_db, sources) -> 'StatBatch':
    """ popt_core: sources = ((name, fn, own_tx), ...); None if it cannot start (the writers go on as before) """
    with _LOCK:
        if _BATCH[0] is not None and _BATCH[0].running:
            return _BATCH[0]
        batch = StatBatch(get_db)
        for name, fn, own_tx in sources:
            batch.register(name, fn, own_tx=own_tx)
        try:
            batch.start()
        except Exception as ex:     # noqa: BLE001 - never stops the core start
            logger.error(f'StatBatch: not started, the statistics write minute by minute: {ex!r}')
            return None
        _BATCH[0] = batch
        logger.info(f'StatBatch: statistics written every {batch.interval():.0f} s ({", ".join(batch.sources())})')
        return batch


def stop(timeout: float = 3.0) -> bool:
    with _LOCK:
        batch = _BATCH[0]
    if batch is None:
        return True
    done = batch.stop(timeout)
    with _LOCK:
        if _BATCH[0] is batch and not batch.running:
            _BATCH[0] = None
    return done
