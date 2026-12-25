"""
PRIO 87 R7 (user decision N146, KOORDINATION R66): the way from a route audit suggestion into the BBS settings.
The route audit window (DEV-GUI-2, button 'Take over...') calls, in the Tk thread:

    ok, reason = open_bbs_settings_draft(root_win, apply)

root_win: the main window (toplevel_manager, the config mirror). apply: Suggestion.apply of core/route_audit/rules.py
(owner 'bbs', action 'pause_partner' | 'route_rule', args). The settings window opens (or comes to the front with its
unsaved input kept) on the tab of the draft, the partner chosen, the form filled in, a note in its message line.
Nothing is saved: the sysop checks and saves with OK / Save, Cancel drops it. ok False: nothing opened or changed,
reason a string key of cfg/string_tab_bbs (draft_model.REASONS, 'bbs_draft_other_window' while another settings
window is open); show it with get_strTab(reason, lang). can_take(root_win, apply) checks without opening (for
greying the button).
"""
from gui.bbs_gui.bbs_settings import draft_model as dm
from gui.guiMain import ui_access

WIN_KEY = 'pms_all_sett'            # gui/guiMain/guiMain_ToplevelManager.SETTINGS_WINDOWS
OTHER_WINDOW = 'bbs_draft_other_window'


def _cfg(root_win) -> dict:
    try:
        return ui_access.mirror_of(root_win).get_BBS_cfg() or {}
    except (AttributeError, TypeError, KeyError):
        return {}


def can_take(root_win, apply) -> tuple:
    """ (ok, reason key) against the saved BBS config, Tk-free, opens nothing """
    draft, reason = dm.check(apply, _cfg(root_win))
    return draft is not None, reason


def open_bbs_settings_draft(root_win, apply) -> tuple:
    """ Tk thread: the settings window with the draft in its form (see module text) -> (ok, reason key) """
    from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
    ok, reason = can_take(root_win, apply)
    if not ok:
        return False, reason
    manager = getattr(root_win, 'toplevel_manager', None)
    if manager is None:
        return False, OTHER_WINDOW
    current = getattr(manager, 'settings_win', None)
    if current is not None and not isinstance(current, BBSSettingsMain):
        try:
            alive = bool(current.winfo_exists())
        except Exception:           # noqa: BLE001  TclError: gone - the slot is free
            alive = False
        if alive:
            return False, OTHER_WINDOW
    if not isinstance(current, BBSSettingsMain):
        manager.open_settings_window(WIN_KEY)
        current = getattr(manager, 'settings_win', None)
    if not isinstance(current, BBSSettingsMain):
        return False, OTHER_WINDOW
    try:
        current.lift()
    except Exception:               # noqa: BLE001  TclError: a window that cannot come up still takes the draft
        pass
    return current.take_draft(apply)
