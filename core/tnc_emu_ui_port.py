"""
R58 (KOORDINATION>CONFIG-87, plan C 4): facade area port, what the TNC2 emulator settings need to know of the
core's computer (before, the GUI asked its own computer).

    port.tnc_env   query: {'pty_available': a pseudo terminal can be opened there (the transport 'pty' is offered),
                   'whitelist_active': the security system checks a whitelist for 'tnc_emu' (a TCP bind outside
                   the local addresses needs it)}

admin (the port settings are), local only, no argument. A failing check gives False (fail-closed: no pty offered,
no whitelist assumed). Owner: DEV-Config (DEV-TNC owns ax25_ports/tnc_emu). Tk-free (Python >= 3.8).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.queries import query


def tnc_env() -> dict:
    from ax25.ax25_ports.tnc_emu.transport import pty_available, whitelist_active
    env = {}
    for key, check in (('pty_available', pty_available), ('whitelist_active', whitelist_active)):
        try:
            env[key] = bool(check())
        except Exception as ex:    # noqa: a check that fails offers nothing (fail-closed), the settings open
            env[key] = False
            log_throttled(logger, logging.WARNING, ('tnc_env', key, type(ex).__name__),
                          f"TNC emulator: check {key} failed, not offered: {type(ex).__name__}: {ex}")
    return env


@query('port.tnc_env', role='admin', local_only=True, args={})
def _tnc_env(core):
    """ {'pty_available': bool, 'whitelist_active': bool} of the core's computer """
    return tnc_env()
