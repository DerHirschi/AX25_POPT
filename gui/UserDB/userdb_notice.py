"""L5 (Lücken-Audit R42 T2): a user DB file that could not be read at start (PoPT runs with an empty database and
does not save until the next start) is shown to the sysop: once at start in the monitor and as a message, and in
the user DB window as a hint (Save/OK say it again). Before, only the log knew."""
from cfg.constant import CFG_user_db_json
from cfg.logger_config import logger
from fnc.str_fnc import get_strTab


def save_blocked(user_db) -> bool:
    return getattr(user_db, 'save_blocked', False) is True


def load_failed_text(lang: int) -> str:
    return get_strTab('userdb_load_failed', lang).format(CFG_user_db_json)


def show_startup_notice(gui, user_db, lang: int, delay_ms: int = 1500) -> bool:
    """ main window, once after start: monitor line and a warning box. Returns True if shown. """
    if not save_blocked(user_db):
        return False
    text = load_failed_text(lang)
    try:
        gui.sysMsg_to_monitor(text)
    except Exception as ex:                     # the box below still tells it
        logger.error(f"User-DB: start notice not in the monitor: {ex!r}")

    def box():
        from gui.guiMsgBoxes import WarningMsg
        WarningMsg(get_strTab('user_db', lang), text)
    try:
        gui.main_win.after(delay_ms, box)
    except Exception as ex:
        logger.error(f"User-DB: start notice box not shown: {ex!r}")
    return True
