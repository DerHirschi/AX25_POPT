"""
Main window and the global incoming mode of the security center (R43, SKIZZE_R43_EINGANGSMODUS 2.4, DEV-Security).

The menu 'Connections' (allow / ignore / reject all incoming connections), the quick switch in Set > GL and the
icon of the status bar read and write the mode only through the S2 facade of DEV-Security (R62b): the field
'incoming' of the snapshot security.icon and the command security.incoming_set(mode) - stored, audited (old and
new), put on the ports by the port manager's applier. The GUI no
longer sets the ports itself (the old guiMain.set_port_blocking): a mode set there was lost at the next port reinit,
port settings save or restart, and the security center did not know it.
Tk-free.
"""
import logging
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security_modes import MODE_ALLOW, MODE_IGNORE, MODE_REJECT, MODES, norm_mode
from gui.guiMain.ui_access import core_call_result, snapshot

WHO = 'gui'
# menu action id -> mode (menubar_model ids stay as they were)
MENU_MODES = {
    'port_unblock_all':      MODE_ALLOW,
    'port_block_ignore_all': MODE_IGNORE,
    'port_block_reject_all': MODE_REJECT,
}
__all__ = ['WHO', 'MENU_MODES', 'MODES', 'MODE_ALLOW', 'MODE_IGNORE', 'MODE_REJECT', 'MODE_UNKNOWN',
           'current_mode', 'set_mode', 'icon_on', 'icon_unknown', 'tip_key']


MODE_UNKNOWN = 'unknown'        # security.icon could not tell the mode: shown as "not readable", never as a mode


def current_mode(owner) -> str:
    """ the stored global mode (security.icon 'incoming'): 'allow' | 'ignore' | 'reject', or MODE_UNKNOWN when the
        core does not tell it (no answer, no security system, unreadable) - the display never looks safer than the
        station (RECHTE>KOORDINATION-80 SOLL 1) """
    try:
        snap = snapshot(owner, 'security.icon')
        mode = snap.get('incoming') if isinstance(snap, Mapping) else None
        return mode if mode in MODES else MODE_UNKNOWN
    except Exception as ex:
        # the tasker asks every second: throttled (B-0318, review DEV-Security SECURITY>GUI-24)
        log_throttled(logger, logging.WARNING, ('gui_incoming_mode', type(ex).__name__),
                      f"GUI: incoming mode unreadable, shown as '{MODE_UNKNOWN}': {ex!r}")
        return MODE_UNKNOWN


def set_mode(owner, mode: str, done) -> bool:
    """ sends security.incoming_set (the core sets and audits it, who='gui'); done(errors) in the Tk thread when it
        answered: [] or [(field, reason)]. False when it could not be sent (done is not called then) """
    mode = norm_mode(mode, missing=MODE_ALLOW)

    def answered(ok, error, result=None):
        if not ok:
            done([('incoming_mode', str(error or 'refused'))])
            return
        result = result if isinstance(result, dict) else {}
        done([tuple(e[:2]) for e in (result.get('errors') or ()) if isinstance(e, (list, tuple)) and len(e) >= 2]
             or ([] if result.get('ok') else [('incoming_mode', 'no answer')]))
    try:
        return bool(core_call_result(owner, 'security.incoming_set', answered, mode=mode))
    except Exception as ex:
        logger.error(f"GUI: incoming mode {mode} not sent: {ex!r}")
        return False


def icon_on(mode: str, port_state: int = 0) -> bool:
    """ the status bar icon: on while the stored mode is not 'allow' - or while the ports are held closed for a
        moment without a stored mode (start until the release, --start-blocked, closing PoPT). Unknown is not
        'closed' (R62b, KOORDINATION): the icon is on only for a hold of the ports, and it blinks (the alarm frame,
        icon_unknown), its tooltip says 'not readable' """
    if mode == MODE_UNKNOWN:
        return bool(port_state)
    return mode != MODE_ALLOW or bool(port_state)


def icon_unknown(mode: str) -> bool:
    """ the status bar icon blinks: the core does not tell the mode (R62b) """
    return mode == MODE_UNKNOWN


def tip_key(mode: str) -> str:
    """ string key of the sentence for the icon's tooltip (DEV-Security's texts of the security center) """
    return 'sec_incoming_state_' + (mode if mode in MODES else MODE_UNKNOWN)   # ..._unknown: "not readable"
