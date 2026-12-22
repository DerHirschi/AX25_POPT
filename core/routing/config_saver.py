"""
Writes the PoPT main config for routing changes that are made in the routing worker.

CLI sessions over NET/ROM run in the routing worker thread. Writing the main config there
took about 0.5 s (pickle of the whole config), and the worker stood still (BERICHT_DEBUG_
LOGGING.md). RoutingAdmin changes the config in memory at once, as before; only the file
write is handed to this thread. Several requests in a row are written once.

A failed write cannot be reported to the CLI user anymore: it is logged (routing.log and
main log) and retried with the next change. The GUI runner thread and other callers keep
saving synchronously and get the error as before.
"""
import threading

from core.routing.debug_log import get as get_debug_log

LOG = get_debug_log('cfg')



def _notice_not_written(ex):
    """System notice in the monitor (cfg_notices, 11 languages, throttled 10 min); the log line is written.
    Trees without cfg_notices (before feature/config 5f65a537) only log."""
    try:
        from cfg import cfg_notices
    except ImportError:
        return
    cfg_notices.add('cfg_note_not_written', 'popt_cfg.popt (routing)', type(ex).__name__, throttle=('write', 'routing'))


class ConfigSaver:
    def __init__(self, name: str = 'RoutingCfgSaver'):
        self._name = name
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._pending = None            # popt_cfg object to save
        self._thread = None
        self.saved = 0
        self.failed = 0

    def request(self, popt_cfg):
        """Any thread: write popt_cfg soon (never blocks)."""
        with self._lock:
            self._pending = popt_cfg
            self._idle.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
                self._thread.start()
        self._wake.set()

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until nothing is pending (engine stop). True if done in time."""
        return self._idle.wait(timeout)

    def _run(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            with self._lock:
                popt_cfg, self._pending = self._pending, None
                if popt_cfg is None:
                    self._idle.set()
                    continue
            try:
                popt_cfg.save_MAIN_CFG_to_file()
                self.saved += 1
            except Exception as ex:
                self.failed += 1
                LOG.error(f'config not saved: {ex}', exc_info=True)
                _notice_not_written(ex)
            with self._lock:
                if self._pending is None:
                    self._idle.set()
                else:
                    self._wake.set()
