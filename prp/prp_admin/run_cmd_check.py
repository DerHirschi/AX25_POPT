"""
PRIO 104 K7 (spec prp.md D.11): the setup check of RUN_COMMAND for the security center - a WARN while it is on
with entries in the whitelist that in fact allow any command ('*', shells, interpreters, tools that run commands,
run_cmd_const.risky_entries). Registered once at the start (register(sec), core/popt_core.py); runs in the
security worker thread, quick, reads only the config.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_admin.prp_admin_modules.run_cmd_const import risky_entries

CHECK = 'prp_run_cmd_risky'
NAME = 'prp_run_cmd'
ENTRIES_SHOWN = 8


def setup_hints(cfg_getter=None) -> list:
    """ [hint] while RUN_COMMAND is on and its whitelist has risky entries; [] otherwise """
    if cfg_getter is None:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_CFG_by_key('prp_cfg') or {}
    else:
        cfg = cfg_getter() or {}
    if cfg.get('admin_run_cmd') is not True:
        return []
    risky = risky_entries([str(w) for w in cfg.get('admin_run_cmd_whitelist') or []])
    if not risky:
        return []
    from core.security import setup_check
    shown = ', '.join(risky[:ENTRIES_SHOWN]) + (' …' if len(risky) > ENTRIES_SHOWN else '')
    return [setup_check.hint(CHECK, 'prp_cfg',
                             f"PRP RUN_COMMAND is on and its whitelist allows any command ({shown}): whoever has "
                             f"PRP admin runs programs on this computer.", entries=shown)]


def register(sec) -> bool:
    """ once at the start; never raises (no check is no reason to stop PoPT, but it is logged) """
    try:
        sec.register_check(NAME, setup_hints)
        return True
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_run_cmd_check', type(ex).__name__),
                      f"PRP: RUN_COMMAND setup check not registered ({type(ex).__name__})")
        return False
