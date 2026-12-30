"""
Glue for popt_core (DEV-Direwolf S3, agreed CORE>DIREWOLF-1): create the
manager at core start, end own programs at PoPT exit. Never raises into the
core start/stop.
"""
from cfg.logger_config import logger
from typing import Optional

from core.ext_process.manager import ExtProcessManager
from core.ext_process.pidfile import PidRegistry
from core.ext_process.port_relink import PortRelinker, ports_of
from core.ext_process.profiles import load_instances


def apply_txlock(txlock_cfg=None) -> list:
    """ R83 N2: the TX lock between Dire Wolf ports (core/ext_process/tx_lock) from the config key 'txlock_cfg'
        (None: read it). No rule switched on (factory): the lock is off, tx_lock.ACTIVE None. Returns the errors;
        a set the check refuses is not taken (the lock stays as it was). Never raises """
    from core.ext_process import tx_lock
    try:
        from cfg.txlock_cfg import rules_of
        if txlock_cfg is None:
            from cfg.popt_config import POPT_CFG
            txlock_cfg = POPT_CFG.get_txlock_cfg()
        rules = rules_of(txlock_cfg)
        errors = tx_lock.install(rules)
    except Exception as ex:     # noqa: BLE001  the start goes on, the lock stays as it was
        logger.error(f"PH: TX lock between Dire Wolf ports not set: {ex!r}", exc_info=True)
        return [repr(ex)]
    if errors:
        logger.warning(f"PH: TX lock between Dire Wolf ports: rules not taken ({'; '.join(errors[:4])})")
    elif tx_lock.ACTIVE is not None:
        on = [r for r in rules if r.get('on', True)]
        logger.info(f"PH: TX lock between Dire Wolf ports on: {len(on)} rule(s), ports "
                    f"{sorted({p for r in on for p in r['ports']})}")
    return errors


def create_ext_process(cfg_list) -> Optional[ExtProcessManager]:
    """ Load the instances, start the supervisor and all autostart instances (not waiting:
        the ports wait for their instance, so the waits run in parallel, not as a sum).
        None if the manager itself cannot be created (all users accept None). R83 N2: the TX lock between the
        Dire Wolf ports first (before the ports start; it holds no process) """
    apply_txlock()
    try:
        manager = ExtProcessManager(pid_registry=PidRegistry())
    except Exception as ex:
        logger.error(f"PH: External programs: no process manager: {ex!r}", exc_info=True)
        return None
    try:
        from core.ext_process import dw_version
        manager.add_log_listener(dw_version.note)     # R82: Dire Wolf's version from its first log line
    except Exception as ex:
        logger.warning(f"PH: External programs: no Dire Wolf version listener: {ex!r}")
    try:
        report = load_instances(manager, cfg_list)
        if report:
            logger.info(f"PH: External programs: {len(manager.get_names())} of {len(report)} loaded")
        if manager.get_names():
            left = manager.load_leftovers()
            if left:
                logger.warning("PH: External programs left over from an earlier PoPT run (used, never ended): "
                               + ', '.join(f'{n} (PID {p})' for n, p in sorted(left.items())))
            manager.start_supervisor()
            started = manager.start_autostart()
            if started:
                logger.info(f"PH: External programs started: {', '.join(started)}")
    except Exception as ex:
        logger.error(f"PH: External programs init failed: {ex!r}", exc_info=True)
    return manager


def start_port_relink(manager, popt_handler, port_cfgs=None) -> Optional[PortRelinker]:
    """ After the core port init: ports follow their instance when it comes back
        (AX25>DIREWOLF-1 a). port_cfgs: callable -> dict of port configs (default POPT_CFG). """
    if manager is None or not manager.get_names():
        return None
    try:
        if port_cfgs is None:
            from cfg.popt_config import POPT_CFG
            port_cfgs = POPT_CFG.get_port_CFGs
        relinker = PortRelinker(
            manager,
            reinit_port=popt_handler.port_manager.reinit_port,
            port_ids_for=lambda name: ports_of(port_cfgs(), name),
            is_running=lambda: bool(getattr(popt_handler, 'is_running', False)),
            get_port=lambda port_id: getattr(popt_handler.port_manager, 'ax25_ports', {}).get(port_id),
        )
        relinker.start()
        return relinker
    except Exception as ex:
        logger.error(f"PH: External programs port relink failed: {ex!r}", exc_info=True)
        return None


def shutdown_ext_process(manager, timeout: Optional[float] = None, relinker=None):
    """ After the ports are closed: end only programs PoPT started (P-15) """
    if relinker is not None:
        try:
            relinker.stop()
        except Exception as ex:
            logger.error(f"PH: External programs port relink stop failed: {ex!r}", exc_info=True)
    if manager is None:
        return
    try:
        if manager.get_names():
            logger.info("PH: Closing external programs")
        manager.shutdown(timeout=timeout)
    except Exception as ex:
        logger.error(f"PH: Closing external programs failed: {ex!r}", exc_info=True)


_rx_quality = None      # the running RxQualityService (DW_EMPFANGSGUETE), for the display and peer_params


def start_rx_quality(manager, port_cfgs=None, mh=None):
    """ After create_ext_process: receive quality per station from the level lines of the managed instances
        (spec DW_EMPFANGSGUETE). port_cfgs: callable -> dict of port configs (default POPT_CFG). mh: the MH list;
        its put_rxq takes the day values (PRIO 162, spec 5.1). None if there are no instances. Never raises into
        the core start. """
    global _rx_quality
    if manager is None or not manager.get_names():
        return None
    try:
        from core.ext_process.rx_quality import RxQualityService
        if port_cfgs is None:
            from cfg.popt_config import POPT_CFG
            port_cfgs = POPT_CFG.get_port_CFGs
        put = getattr(mh, 'put_rxq', None)
        svc = RxQualityService(manager, port_cfgs, put_days=put if callable(put) else None)
        svc.start()
        _rx_quality = svc
        return svc
    except Exception as ex:
        logger.error(f"PH: Receive quality start failed: {ex!r}", exc_info=True)
        return None


def get_rx_quality():
    """ the running RxQualityService or None (display, peer_params writer) """
    return _rx_quality


def push_rx_days() -> int:
    """ PRIO 162: before the MH autosave - the day values of the running service to the MH. 0 without one.
        Never raises """
    svc = _rx_quality
    if svc is None:
        return 0
    try:
        return svc.push_days()
    except Exception as ex:
        logger.error(f"PH: receive quality day values not handed to the MH: {ex!r}")
        return 0


def stop_rx_quality(svc=None):
    """ At PoPT exit, before the manager ends its programs """
    global _rx_quality
    svc = svc if svc is not None else _rx_quality
    if svc is None:
        return
    try:
        svc.stop()
    except Exception as ex:
        logger.error(f"PH: Receive quality stop failed: {ex!r}", exc_info=True)
    if svc is _rx_quality:
        _rx_quality = None


_timing_auto = None     # the running TimingAuto (P99 (2) step 2), for ext.timing_auto_log / _undo


def start_timing_auto(popt_handler, cfg=None):
    """ After the core port init: the automatic timing proposals (core/ext_process/timing_auto.py). It runs for
        every port with parm_timing_auto on (factory off) and does nothing for the others. Never raises into the
        core start """
    global _timing_auto
    try:
        import time as _time
        from core.ext_process import timing_advice as ta
        from core.ext_process.timing_auto import TimingAuto
        if cfg is None:
            from cfg.popt_config import POPT_CFG as cfg

        def collect(port_id):
            live = getattr(getattr(popt_handler, 'port_manager', None), 'ax25_ports', {}).get(port_id)
            return ta.collect(cfg.get_port_CFG_fm_id(port_id), live, _time.monotonic())['rows']
        auto = TimingAuto(cfg, collect)
        auto.start()
        _timing_auto = auto
        return auto
    except Exception as ex:
        logger.error(f"PH: Timing automatic start failed: {ex!r}", exc_info=True)
        return None


def get_timing_auto():
    return _timing_auto


def stop_timing_auto(auto=None):
    """ At PoPT exit, before the ports close """
    global _timing_auto
    auto = auto if auto is not None else _timing_auto
    if auto is None:
        return
    try:
        auto.stop()
    except Exception as ex:
        logger.error(f"PH: Timing automatic stop failed: {ex!r}", exc_info=True)
    if auto is _timing_auto:
        _timing_auto = None


def dw_gpio_pins(ext_cfgs) -> set:
    """ P99 B: GPIO pins the managed Dire Wolf instances drive (PTT GPIO, DCD GPIO of their conf, and of 'gen'
        in conf_mode 'popt'): never an edge input of PoPT (poptGPIO/edge_service.py). An int is the SoC chip,
        'GPIOD chip n' gives 'chip/n' (edge_service.line_key compares the chips). Unreadable conf: skipped """
    return set(dw_gpio_report(ext_cfgs)['pins'])


_conf_pins_cache = {}       # conf path -> ((mtime_ns, size), [pin]) : a conf is read again only when it changed


def _conf_pins(path):
    """ [pin] of the PTT/DCD/TXINH GPIO lines of one direwolf.conf, cached by target, mtime and size; None: not
        readable, or no regular file (a FIFO or device would block the reading thread, SECURITY>DIREWOLF-7) """
    import os
    import stat
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    stamp = (real, st.st_mtime_ns, st.st_size)          # a changed link counts as a change
    hit = _conf_pins_cache.get(path)
    if hit is not None and hit[0] == stamp:
        return list(hit[1])
    from core.ext_process.direwolf import read_conf
    info, _err = read_conf(path)
    if info is None:
        return None
    chips = getattr(info, 'gpiod_chips', {})
    pins = [f'{chips[lnr]}/{p}' if lnr in chips else p           # GPIOD: 'chip/offset' (edge_service)
            for _c, p, lnr in list(info.gpio_pins) + list(getattr(info, 'dcd_gpio_pins', ()))
            + list(getattr(info, 'txinh_pins', ()))]           # P182: TXINH, a line Dire Wolf holds as input
    if len(_conf_pins_cache) > 64:
        _conf_pins_cache.clear()
    _conf_pins_cache[path] = (stamp, pins)
    return list(pins)


def dw_gpio_report(ext_cfgs) -> dict:
    """ the pins of dw_gpio_pins with their instances, for the core start and the port settings (ext.dw_gpio_pins):
        {'pins': [pin], 'by': {str(pin): [instance name]}, 'unread': [instance name]} - 'unread': an own conf that
        could not be read, so its pins are not known (never reported as free) """
    from collections.abc import Mapping
    by, unread = {}, []
    for cfg in list(ext_cfgs or ()):
        if not isinstance(cfg, Mapping) or cfg.get('profile', 'direwolf') != 'direwolf':
            continue
        name = str(cfg.get('name') or '')
        pins = []
        gen = cfg.get('gen') if isinstance(cfg.get('gen'), Mapping) else {}
        if gen.get('ptt_type') == 'gpio' and isinstance(gen.get('ptt_gpio'), int):
            pins.append(gen['ptt_gpio'])
        if isinstance(gen.get('dcd_gpio'), int) and gen['dcd_gpio'] >= 0:
            pins.append(gen['dcd_gpio'])
        conf = cfg.get('conf')
        if conf:
            try:
                got = _conf_pins(str(conf))
            except Exception as ex:
                logger.debug(f"PH: Dire Wolf GPIO pins of {name!r}: {ex!r}")
                got = None
            if got is None:
                unread.append(name)
            else:
                pins += got
        for pin in pins:
            by.setdefault(pin, [])
            if name not in by[pin]:
                by[pin].append(name)
    return {'pins': list(by), 'by': {str(p): names for p, names in by.items()}, 'unread': unread}
