"""
GUI-281 (R80, from GUI-279/SECURITY>GUI-42/43): the factory mark of the remote GUI's config copy per window.

Under load an area the station did not answer is shown with a copy of its factory values (cfg/cfg_remote_copy.py,
stand_in); writing it stays refused until no window built on that copy is open. In the GUI tasker's round (1 s):

- every tainted area whose station value came is handed to the open windows: a window with
  cfg_reloaded(area) -> True drew itself again from the station value (it no longer holds factory values);
- the others are the holders: the copy refuses a save of the area until the last of them closed (<Destroy>).
- the mark per window replaces the mark for the session (R79): a window opened after the load, or one opened again,
  saves as any other - also a value set back to its factory value on purpose.

Locally (no remote copy) nothing happens.
"""
import logging
import tkinter as tk

from gui.guiMain.ui_events_tk import open_toplevels

logger = logging.getLogger('PoPT')

RELOADED_METHOD = 'cfg_reloaded'        # a window with cfg_reloaded(area) -> bool draws itself again


def tasker(gui_root) -> list:
    """ hand the areas that came to the open windows; -> the areas handled (for tests) """
    mirror = getattr(gui_root, 'cfg_mirror', None)
    take = getattr(mirror, 'factory_reloaded', None)
    if not callable(take):
        return []
    areas = take()
    if not areas:
        return []
    root = getattr(gui_root, 'main_win', None)
    wins = open_toplevels(root) if root is not None else []
    for area in areas:
        holders = []
        for win in wins:
            if not _draws_again(win, area):
                holders.append(win)
        for win in holders:
            _watch_close(mirror, win)
        mirror.release_factory(area, [id(win) for win in holders])
        logger.info(f"Remote config: '{area}' came from the station, {len(holders)} window(s) still show factory "
                    f"values (saving the area waits until they closed)")
    return areas


def _draws_again(win, area) -> bool:
    fnc = getattr(win, RELOADED_METHOD, None)
    if not callable(fnc):
        return False
    try:
        return fnc(area) is True
    except tk.TclError:
        return True                     # closed while the event was on its way: holds nothing


def _watch_close(mirror, win):
    if getattr(win, '_gui281_watched', False):
        return
    token = id(win)

    def closed(event):
        if event.widget is win:
            mirror.window_closed(token)
    try:
        win.bind('<Destroy>', closed, add='+')
        win._gui281_watched = True
    except tk.TclError:
        mirror.window_closed(token)     # gone already
