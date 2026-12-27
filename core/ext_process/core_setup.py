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


def create_ext_process(cfg_list) -> Optional[ExtProcessManager]:
    """ Load the instances, start the supervisor and all autostart instances (not waiting:
        the ports wait for their instance, so the waits run in parallel, not as a sum).
        None if the manager itself cannot be created (all users accept None). """
    try:
        manager = ExtProcessManager(pid_registry=PidRegistry())
    except Exception as ex:
        logger.error(f"PH: External programs: no process manager: {ex!r}", exc_info=True)
        return None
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


def start_rx_quality(manager, port_cfgs=None):
    """ After create_ext_process: receive quality per station from the level lines of the managed instances
        (spec DW_EMPFANGSGUETE). port_cfgs: callable -> dict of port configs (default POPT_CFG). None if there
        are no instances. Never raises into the core start. """
    global _rx_quality
    if manager is None or not manager.get_names():
        return None
    try:
        from core.ext_process.rx_quality import RxQualityService
        if port_cfgs is None:
            from cfg.popt_config import POPT_CFG
            port_cfgs = POPT_CFG.get_port_CFGs
        svc = RxQualityService(manager, port_cfgs)
        svc.start()
        _rx_quality = svc
        return svc
    except Exception as ex:
        logger.error(f"PH: Receive quality start failed: {ex!r}", exc_info=True)
        return None


def get_rx_quality():
    """ the running RxQualityService or None (display, peer_params writer) """
    return _rx_quality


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


def dw_gpio_pins(ext_cfgs) -> set:
    """ P99 B: GPIO pins the managed Dire Wolf instances drive (PTT GPIO, DCD GPIO of their conf, and of 'gen'
        in conf_mode 'popt'): never an edge input of PoPT (poptGPIO/edge_service.py). An int is the SoC chip,
        'GPIOD chip n' gives 'chip/n' (edge_service.line_key compares the chips). Unreadable conf: skipped """
    pins = set()
    for cfg in list(ext_cfgs or ()):
        if not isinstance(cfg, dict) or cfg.get('profile', 'direwolf') != 'direwolf':
            continue
        gen = cfg.get('gen') if isinstance(cfg.get('gen'), dict) else {}
        if gen.get('ptt_type') == 'gpio' and isinstance(gen.get('ptt_gpio'), int):
            pins.add(gen['ptt_gpio'])
        if isinstance(gen.get('dcd_gpio'), int) and gen['dcd_gpio'] >= 0:
            pins.add(gen['dcd_gpio'])
        conf = cfg.get('conf')
        if not conf:
            continue
        try:
            from core.ext_process.direwolf import read_conf
            info, _err = read_conf(conf)
        except Exception as ex:
            logger.debug(f"PH: Dire Wolf GPIO pins of {cfg.get('name')!r}: {ex!r}")
            continue
        if info is not None:
            chips = getattr(info, 'gpiod_chips', {})
            for _c, p, lnr in list(info.gpio_pins) + list(getattr(info, 'dcd_gpio_pins', ())):
                pins.add(f'{chips[lnr]}/{p}' if lnr in chips else p)     # GPIOD: 'chip/offset' (edge_service)
    return pins
