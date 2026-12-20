"""
Link between a KISSTCP port and a managed instance ("Direwolf-Port").

The port config only names the instance (parm_ext_instance). Before the
port opens its TCP connection, port_manager calls ensure_ready(): the
instance is started if it does not run yet (a foreign program on the port
is used as it is) and the call waits until the KISS port accepts connections.
The port code itself stays unchanged (PLAN_PROTOKOLL §3.5, variant C).

No Tk dependency, stdlib only (Python >= 3.8).
"""
import threading
from contextlib import contextmanager
from typing import Optional

from cfg.logger_config import logger
from core.ext_process.manager import (STATE_CRASHED, STATE_FOREIGN, STATE_RUNNING, STATE_STARTING,
                                      STATE_STOPPING)


_init_lock  = threading.Lock()
_init_names = {}        # instance name -> number of port inits waiting for it (port_relink)


def port_init_running(name: str) -> bool:
    """ True while a port init waits for instance <name>: no extra reinit needed then """
    with _init_lock:
        return _init_names.get(name, 0) > 0


@contextmanager
def _port_init(name: str):
    """ Marks a port init waiting for <name> (counts, may nest) """
    with _init_lock:
        _init_names[name] = _init_names.get(name, 0) + 1
    try:
        yield
    finally:
        with _init_lock:
            left = _init_names.get(name, 0) - 1
            if left > 0:
                _init_names[name] = left
            else:
                _init_names.pop(name, None)


def _restart_pending(inst) -> bool:
    """ Crashed, automatic restart already planned by the supervisor """
    try:
        snap = inst.snapshot()
    except Exception:
        return False
    return snap.get('state') == STATE_CRASHED and snap.get('next_restart_in') is not None


def port_mismatch(port_cfg: dict, inst) -> Optional[str]:
    """ Text if the TCP port of the KISSTCP port differs from the instance's KISS port """
    try:
        tcp_port = int((port_cfg.get('parm_PortParm') or ('', 0))[1])
    except (TypeError, ValueError, IndexError):
        return None
    want = inst.spec.ready_port
    if want and tcp_port and tcp_port != want:
        return f"port connects to TCP {tcp_port}, instance '{inst.name}' listens on {want}"
    return None


def ensure_ready(manager, port_id: int, port_cfg: dict, timeout: Optional[float] = None) -> bool:
    """ Start (if needed) and wait for the instance of a KISSTCP port. True = port may connect. """
    name = port_cfg.get('parm_ext_instance', '') if isinstance(port_cfg, dict) else ''
    if not name:
        return True
    if manager is None:
        logger.error(f"Port {port_id}: managed instance '{name}', but no process manager")
        return False
    inst = manager.get_instance(name)
    if inst is None:
        logger.error(f"Port {port_id}: managed instance '{name}' not configured or invalid")
        return False
    warn = port_mismatch(port_cfg, inst)
    if warn:
        # AX25>DIREWOLF-1 c: a warning is enough, ports only on DEBUG
        logger.warning(f"Port {port_id}: TCP port differs from the KISS port of instance '{name}'")
        logger.debug(f"Port {port_id}: {warn}")
    with _port_init(name):
        if inst.state == STATE_STOPPING:
            inst.stop()
        if inst.state not in (STATE_STARTING, STATE_RUNNING, STATE_FOREIGN) and not _restart_pending(inst):
            if not inst.spec.autostart:
                # D-S1 (R18): only autostart or a local 'Start' runs the program; a port (from an
                # import, say) must not start it. After a local start port_relink opens the port.
                logger.error(f"Port {port_id}: instance '{name}' is not running and has no autostart - "
                             f"start it in the port settings, the port follows")
                return False
            inst.start()
        ok = inst.wait_ready(inst.spec.ready_timeout if timeout is None else timeout)
    if not ok:
        logger.error(f"Port {port_id}: instance '{name}' not ready ({inst.state})")
    return ok


def sync_instance(manager, name: str, cfg_list) -> bool:
    """ Take over a changed instance config (GUI save -> port reinit). True if replaced/added. """
    from core.ext_process.profiles import check_cfg, PROFILES
    for cfg in cfg_list or []:
        if isinstance(cfg, dict) and cfg.get('name') == name:
            errors, warnings, info = check_cfg(cfg)
            if errors:
                for err in errors:
                    logger.error(f"ExtProc {name}: {err} - config not taken over")
                return False
            for warn in warnings:
                logger.warning(f"ExtProc {name}: {warn}")
            return manager.replace_instance(PROFILES[cfg['profile']].build_spec(cfg, info))
    return False


def ensure_ready_safe(popt_handler, port_id: int, port_cfg: dict, cfg_list=None) -> bool:
    """ Hook for port_manager.init_port: never raises. The port is opened in any case;
        if the instance is not ready, the KISSTCP port fails as before and is logged.
        A changed instance config (from the GUI) is taken over first. """
    try:
        get = getattr(popt_handler, 'get_ext_process', None)
        manager = get() if callable(get) else None
        name = port_cfg.get('parm_ext_instance', '') if isinstance(port_cfg, dict) else ''
        if not name:
            return ensure_ready(manager, port_id, port_cfg)
        with _port_init(name):              # a (re)start from here needs no relink (port_relink)
            if manager is not None:
                if cfg_list is None:
                    from cfg.popt_config import POPT_CFG
                    cfg_list = POPT_CFG.get_ext_process_cfg()
                sync_instance(manager, name, cfg_list)
            return ensure_ready(manager, port_id, port_cfg)
    except Exception as ex:
        logger.error(f"Port {port_id}: managed instance check failed: {ex!r}", exc_info=True)
        return False
