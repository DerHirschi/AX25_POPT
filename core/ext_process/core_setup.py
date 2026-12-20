"""
Glue for popt_core (DEV-Direwolf S3, agreed CORE>DIREWOLF-1): create the
manager at core start, end own programs at PoPT exit. Never raises into the
core start/stop.
"""
from cfg.logger_config import logger
from typing import Optional

from core.ext_process.manager import ExtProcessManager
from core.ext_process.profiles import load_instances


def create_ext_process(cfg_list) -> ExtProcessManager:
    """ Load the instances, start the supervisor and all autostart instances (not waiting:
        the ports wait for their instance, so the waits run in parallel, not as a sum). """
    manager = ExtProcessManager()
    try:
        report = load_instances(manager, cfg_list)
        if report:
            logger.info(f"PH: External programs: {len(manager.get_names())} of {len(report)} loaded")
        if manager.get_names():
            manager.start_supervisor()
            started = manager.start_autostart()
            if started:
                logger.info(f"PH: External programs started: {', '.join(started)}")
    except Exception as ex:
        logger.error(f"PH: External programs init failed: {ex!r}", exc_info=True)
    return manager


def shutdown_ext_process(manager, timeout: Optional[float] = None):
    """ After the ports are closed: end only programs PoPT started (P-15) """
    if manager is None:
        return
    try:
        if manager.get_names():
            logger.info("PH: Closing external programs")
        manager.shutdown(timeout=timeout)
    except Exception as ex:
        logger.error(f"PH: Closing external programs failed: {ex!r}", exc_info=True)
