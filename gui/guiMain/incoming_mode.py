"""
Main window and the global incoming mode of the security center (R43, SKIZZE_R43_EINGANGSMODUS 2.4, DEV-Security).

The menu 'Connections' (allow / ignore / reject all incoming connections), the quick switch in Set > GL and the
icon of the status bar read and write the mode only through the security API: sec.incoming_mode() and
sec.set_incoming_mode(mode, who='gui') - stored, audited, put on the ports by the port manager's applier. The GUI no
longer sets the ports itself (the old guiMain.set_port_blocking): a mode set there was lost at the next port reinit,
port settings save or restart, and the security center did not know it.
Tk-free.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security import get_security
from core.security.incoming import FAIL_MODE, MODE_ALLOW, MODE_IGNORE, MODE_REJECT, MODES, norm_mode

WHO = 'gui'
# menu action id -> mode (menubar_model ids stay as they were)
MENU_MODES = {
    'port_unblock_all':      MODE_ALLOW,
    'port_block_ignore_all': MODE_IGNORE,
    'port_block_reject_all': MODE_REJECT,
}
__all__ = ['WHO', 'MENU_MODES', 'MODES', 'MODE_ALLOW', 'MODE_IGNORE', 'MODE_REJECT',
           'current_mode', 'set_mode', 'icon_on', 'tip_key']


def current_mode() -> str:
    """ the stored global mode; unreadable -> FAIL_MODE (the security rule: an error never shows 'open') """
    try:
        return norm_mode(get_security().incoming_mode())
    except Exception as ex:
        # the tasker asks every second: throttled (B-0318, review DEV-Security SECURITY>GUI-24)
        log_throttled(logger, logging.WARNING, ('gui_incoming_mode', type(ex).__name__),
                      f"GUI: incoming mode unreadable, shown as '{FAIL_MODE}': {ex!r}")
        return FAIL_MODE


def set_mode(mode: str) -> list:
    """ -> [] or the errors of the security API [(field, reason)] """
    mode = norm_mode(mode, missing=MODE_ALLOW)
    try:
        return list(get_security().set_incoming_mode(mode, who=WHO) or [])
    except Exception as ex:
        logger.error(f"GUI: incoming mode {mode} not set: {ex!r}")
        return [('incoming_mode', type(ex).__name__)]


def icon_on(mode: str, port_state: int = 0) -> bool:
    """ the status bar icon: on while the stored mode is not 'allow' - or while the ports are held closed for a
        moment without a stored mode (start until the release, --start-blocked, closing PoPT) """
    return norm_mode(mode) != MODE_ALLOW or bool(port_state)


def tip_key(mode: str) -> str:
    """ string key of the sentence for the icon's tooltip (DEV-Security's texts of the security center) """
    return 'sec_incoming_state_' + norm_mode(mode)
