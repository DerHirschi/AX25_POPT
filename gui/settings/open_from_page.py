"""
R73 (user, 2.127.91): "Open user DB" on the remote GUI page did nothing - it looked for open_user_db_win on the main
window, which has it on its toplevel_manager, and kept silent. The "open" buttons of the settings pages go through
here now:

    manager_of(page)            the main window's ToplevelManager over the page's usual references (settings window,
                                main window ...), None without
    open_window(page, method, *args, front='', **kw) -> bool
                                manager.<method>(*args, **kw); front: the manager's attribute of the window opened,
                                lifted and focused (it opens in front of the settings window). Not possible: the
                                reason in the log and in a message box - never silent
"""
import tkinter as tk
from tkinter import messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

UP = ('_settings_win', '_root_win_ref', '_root_win', '_tab', 'setting_win_root', 'root_win', '_main_win')


def manager_of(page, depth: int = 5):
    level, seen = [page], set()
    for _ in range(depth):
        nxt = []
        for obj in level:
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            manager = getattr(obj, 'toplevel_manager', None)
            if manager is not None:
                return manager
            for name in UP:
                try:
                    up = vars(obj).get(name)
                except TypeError:
                    up = None
                if up is not None:
                    nxt.append(up)
        level = nxt
    return None


def _say(page, what: str, reason: str):
    lang = POPT_CFG.get_guiCFG_language()
    logger.warning(f"Settings: {what} not opened: {reason}")
    try:
        messagebox.showwarning(what, get_strTab('sett_open_failed', lang).format(what, reason),
                               parent=page.winfo_toplevel())
    except (tk.TclError, AttributeError):
        pass


def open_window(page, method: str, *args, front: str = '', what: str = '', **kw) -> bool:
    what = what or method
    manager = manager_of(page)
    fnc = getattr(manager, method, None)
    if not callable(fnc):
        _say(page, what, 'no main window' if manager is None else f'{method} missing')
        return False
    try:
        fnc(*args, **kw)
    except Exception as ex:             # noqa: the window says why instead of a silent button
        _say(page, what, f'{type(ex).__name__}: {ex}')
        return False
    win = getattr(manager, front, None) if front else None
    if win is not None:
        try:
            win.deiconify()
            tk.Toplevel.lift(win)       # in front of the settings window (UserDB.lift takes an entry key)
            win.focus_force()
        except (tk.TclError, AttributeError, TypeError):
            pass
    return True
