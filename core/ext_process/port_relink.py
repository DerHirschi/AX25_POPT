"""
Port reinit after an instance came back (AX25>DIREWOLF-1 a).

A KISSTCP port does not notice that Dire Wolf ended: recv() gives b'' and the
socket stays "open". When an instance reaches RUNNING again (automatic restart
after a crash, or started/restarted by hand), the ports bound to it
(parm_ext_instance) get port_manager.reinit_port(). That path is tested by
DEV-AX25 and rebuilds a port group as well.

PRIO 39 D2 (with DEV-TNC): a driver that reconnects by itself (G1, port.reconnect_now())
is not reinitialised; it only gets reconnect_now() (skip the backoff). Without that method,
or when it returns False, reinit_port() as before. Only one place reconnects.

Not reinitialised:
- before start() (core port init still running: init_port waits for the instance itself),
- while a port init waits for this instance (port_link.ensure_ready): that port connects anyway,
- once PoPT is closing (is_running() False).

The state listener runs in a manager thread, possibly under the instance lock
(manager R2): it only queues the name. A worker thread does the reinit.
"""
import queue
import threading
from typing import Callable, Iterable, Optional

from cfg.logger_config import logger
from core.ext_process.manager import STATE_RUNNING
from core.ext_process import port_link

RELINK_DELAY = 1.0      # s after RUNNING before the reinit (Dire Wolf accepts KISS clients)


def ports_of(port_cfgs: dict, name: str) -> list:
    """ Port ids whose config is bound to instance <name>, sorted. A Multi-CH slave whose
        master is in the list is left out: the master reinit rebuilds its slaves
        (port_manager._reinit_port, same rule as port_manager.multi_ch_slave_ids). """
    ret = []
    for port_id, cfg in (port_cfgs or {}).items():
        if isinstance(cfg, dict) and name and cfg.get('parm_ext_instance', '') == name:
            ret.append(port_id)
    out = []
    for port_id in ret:
        cfg = port_cfgs[port_id]
        master = cfg.get('parm_kiss_multi_master', -1)
        if cfg.get('parm_kiss_multi_ch', False) and master != port_id and master in ret:
            continue
        out.append(port_id)
    return sorted(out)


class PortRelinker:
    def __init__(self, manager,
                 reinit_port: Callable[[int], None],
                 port_ids_for: Callable[[str], Iterable[int]],
                 is_running: Callable[[], bool] = lambda: True,
                 delay: float = RELINK_DELAY,
                 wait: Optional[Callable[[float], bool]] = None,
                 get_port: Optional[Callable[[int], object]] = None):
        self._manager      = manager
        self._reinit_port  = reinit_port
        self._get_port     = get_port       # PRIO 39 D2: port object for reconnect_now()
        self._port_ids_for = port_ids_for
        self._is_running   = is_running
        self._delay        = max(0.0, float(delay))
        self._queue        = queue.Queue()
        self._pending      = set()          # names queued, not yet handled (a crash loop queues once)
        self._pending_lock = threading.Lock()
        self._stop_evt     = threading.Event()
        self._wait         = wait if wait is not None else self._stop_evt.wait
        self._thread       = None

    # == Listener (no blocking, no Tk)
    def on_state(self, name: str, state: str):
        if state != STATE_RUNNING or self._stop_evt.is_set():
            return
        if port_link.port_init_running(name):
            return
        with self._pending_lock:
            if name in self._pending:
                return
            self._pending.add(name)
        self._queue.put(name)

    # == Worker
    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name='ext_process-relink', daemon=True)
        self._thread.start()
        self._manager.add_state_listener(self.on_state)

    def stop(self, timeout: float = 2.0):
        try:
            self._manager.remove_state_listener(self.on_state)
        except Exception as ex:
            logger.error(f"ExtProc relink: remove listener: {ex!r}")
        self._stop_evt.set()
        self._queue.put(None)
        th, self._thread = self._thread, None
        if th is not None and th is not threading.current_thread():
            th.join(timeout)

    def _run(self):
        while True:
            name = self._queue.get()
            if name is None or self._stop_evt.is_set():
                return
            with self._pending_lock:
                self._pending.discard(name)
            self.relink(name)

    def _reconnect_now(self, port_id: int) -> bool:
        """ PRIO 39 D2 (with DEV-TNC): only one place reconnects. A driver with its own reconnect
            (G1) gets reconnect_now() (skip the backoff, non-blocking); False/missing -> reinit_port. """
        if self._get_port is None:
            return False
        port = self._get_port(port_id)
        func = getattr(port, 'reconnect_now', None)
        return bool(func()) if callable(func) else False

    def relink(self, name: str) -> list:
        """ Reinit the ports bound to <name>. Returns the port ids handed to reinit_port. """
        if self._delay and self._wait(self._delay):
            return []                           # stopped while waiting
        done = []
        try:
            port_ids = list(self._port_ids_for(name))
        except Exception as ex:
            logger.error(f"ExtProc relink {name}: port list: {ex!r}")
            return done
        for port_id in port_ids:
            if self._stop_evt.is_set() or not self._is_running():
                break
            try:
                if self._reconnect_now(port_id):
                    logger.info(f"ExtProc {name}: back again, port {port_id} reconnects now")
                    done.append(port_id)
                    continue
                logger.info(f"ExtProc {name}: back again, reinit port {port_id}")
                self._reinit_port(port_id)
                done.append(port_id)
            except Exception as ex:
                logger.error(f"ExtProc relink {name}: reinit port {port_id}: {ex!r}", exc_info=True)
        return done
