"""
Connection history writer off the core tasker (LOGS>CORE-6 L1, R42).

The MH (ax25/ax25_util/ax25Statistics, DEV-Statistik) writes finished connections into the database in
conn_hist_task(). Run inside the core tasker, a busy database (shared DB lock: a BBS mail being stored, the
write gate of an index build, a slow SD card) held the whole tasker for seconds (U3 r40: _mh_task up to 5.75 s).
This worker calls conn_hist_task() once a second in its own thread; the MH then skips it in mh_task()
(mh.conn_hist_in_worker). Backoff, locks and the final write at autosave/shutdown (save_conn_hist ->
conn_hist_task(force=True)) stay in the MH as they are.

Stop it first when PoPT ends; the last forced write runs afterwards as before. Tk-free, Python >= 3.8.
"""
import logging
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.stat_batch import holding as stat_batch_holding

INTERVAL_S = 1.0


class ConnHistWorker:
    def __init__(self, mh, interval: float = INTERVAL_S):
        self._mh = mh
        self._interval = float(interval)
        self._stop = threading.Event()
        self._thread = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        """ False if the MH has no conn_hist_task (older MH): it then writes in its own task as before """
        if self.running or not callable(getattr(self._mh, 'conn_hist_task', None)):
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='MH-ConnHist', daemon=True)
        self._thread.start()
        self._mh.conn_hist_in_worker = True
        return True

    def stop(self, timeout: float = 2.0):
        """ Ends the thread; from now on the MH writes in mh_task() again (and save_conn_hist forces) """
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.warning(f"MH: Conn-History writer still busy after {timeout} s (database slow), "
                               f"the last write at shutdown waits for it")
        if getattr(self._mh, 'conn_hist_in_worker', False):
            self._mh.conn_hist_in_worker = False

    def _run(self):
        try:
            while not self._stop.wait(self._interval):
                if stat_batch_holding():
                    continue            # PRIO 164 S3: the StatBatch writes the history at its flush
                try:
                    self._mh.conn_hist_task()
                except Exception as ex:
                    log_throttled(logger, logging.ERROR, 'conn_hist_worker',
                                  f"MH: Conn-History writer failed: {ex!r}", exc_info=True)
        finally:
            if not self._stop.is_set():
                # the thread ends unasked (SECURITY>CORE-9 S1): the tasker writes again, not silently nobody
                self._mh.conn_hist_in_worker = False
                logger.error("MH: Conn-History writer ended unexpectedly, the core tasker writes again")


def start_conn_hist_worker(mh):
    """ popt_core: the worker or None (no MH / older MH / thread not startable: the tasker writes as before) """
    if mh is None:
        return None
    worker = ConnHistWorker(mh)
    try:
        return worker if worker.start() else None
    except Exception as ex:
        logger.error(f"MH: Conn-History writer not started, the tasker writes: {ex!r}")
        return None
