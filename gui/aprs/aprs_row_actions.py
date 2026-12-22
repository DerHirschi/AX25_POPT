"""
PRIO 67 stage 2 (DEV-GUI/berichte/PRIO67_STUFE2_LISTEN.md): row menu entries of the APRS tables.

The menu only opens or shows (user rule N5): 'Message to …' opens the new message window with the
recipient filled in, it never sends; 'Show on the map' opens the APRS monitor at its map tab; 'Open in user
DB' is the shared action of DEV-GUI. Entries format: gui/gui_classes/row_menu_model.py.
"""
from cfg.logger_config import logger
from gui.gui_classes.guiCL_row_menu import open_userdb
from gui.gui_classes.row_menu_model import call_from_shown


def clean_call(value) -> str:
    """ shown cell -> call ('OWN:DEST' -> 'DEST', 'ALIAS:CALL *' -> 'CALL', digipeated '*' cut off) """
    return call_from_shown(str(value or '').strip()).rstrip('*').upper()


def _user_db(gui_root):
    try:
        return gui_root.get_PH_mainGUI().get_userDB()
    except Exception:  # noqa: BLE001 - no core (tests, early start): no position known
        return None


def has_position(gui_root, call: str) -> bool:
    """ the map can show call: the user DB knows a position """
    call = clean_call(call)
    db = _user_db(gui_root)
    if not call or db is None or not hasattr(db, 'get_location'):
        return False
    try:
        lat, lon, _loc = db.get_location(call)
    except Exception:  # noqa: BLE001 - an unknown call is no position
        return False
    return bool(lat or lon)


def show_on_map(gui_root, call: str) -> bool:
    """ APRS monitor, map tab, line to the station (guiAPRSmon._show_call_on_map) """
    call = clean_call(call)
    if not call:
        return False
    manager = gui_root.toplevel_manager
    manager.open_window('aprs_mon')
    mon = manager.aprs_mon_win
    if hasattr(mon, 'lift'):
        mon.lift()
    show = getattr(mon, '_show_call_on_map', None)
    return bool(show(call)) if callable(show) else False


def message_to(gui_root, call: str) -> bool:
    """ APRS message window with a new message to call; nothing is sent """
    call = clean_call(call)
    if not call:
        return False
    manager = gui_root.toplevel_manager
    manager.open_window('aprs_msg')
    win = manager.aprs_pn_msg_win
    new = getattr(win, 'new_message_to', None)
    if not callable(new):
        logger.warning('APRS: message window has no new_message_to')
        return False
    return bool(new(call))


def call_entries(gui_root, column: str) -> list:
    """ the three APRS entries on the call column of a table """
    return [
        ('action', 'aprs_rm_show_map', lambda v: show_on_map(gui_root, v), column,
         lambda values: has_position(gui_root, values.get(column, ''))),
        ('action', 'aprs_rm_message_to', lambda v: message_to(gui_root, v), column),
        ('action', 'rm_open_userdb', lambda v: open_userdb(gui_root, clean_call(v)), column),
    ]
