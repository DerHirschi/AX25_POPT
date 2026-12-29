"""
GUI-281 (R80, from GUI-279/SECURITY>GUI-42/43): the factory mark of the remote GUI's config copy per window.

Under load an area the station did not answer is shown with a copy of its factory values (cfg/cfg_remote_copy.py,
stand_in); writing it stays refused until no window built on that copy is open. In the GUI tasker's round (1 s):

- the tainted areas whose station value came are handed to the open windows, once a round and all of them
  together (a settings window builds its pages once, not once per area): a window with cfg_reloaded(areas) -> True
  drew itself again from the station values (it no longer holds factory values);
- the others are the holders: the copy refuses a save of the area until the last of them closed (<Destroy>).
  SECURITY>GUI-44 MUSS: the main window counts too (its side bars, tabs and embedded frames may hold values of the
  build time) - it holds the mark unless it has cfg_reloaded(areas) -> True; it never closes before the session ends,
  so without that the mark stays for the session as in R79 (fail-closed). A window that cannot say it drew again
  (TclError while it still exists) holds it too.
- the mark per window replaces the mark for the session (R79): a window opened after the load, or one opened again,
  saves as any other - also a value set back to its factory value on purpose.

Locally (no remote copy) nothing happens.
"""
import itertools
import logging
import tkinter as tk

from gui.guiMain.ui_events_tk import open_toplevels

logger = logging.getLogger('PoPT')

RELOADED_METHOD = 'cfg_reloaded'        # a window with cfg_reloaded(areas: tuple) -> bool draws itself again
# SECURITY>GUI (GUI-285 KANN): True only when the WHOLE window drew again - the main window is asked twice (its
# object and its Tk window, two views of the same window): either True releases it
TOKEN_ATTR = '_gui281_token'            # SECURITY>GUI-44 KANN 2: a token per window, never an id() used again
_tokens = itertools.count(1)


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
    if root is None:
        return []                       # GUI-44 (rest KANN): no main window to ask - the areas stay tainted
    areas = tuple(areas)
    # GUI-285: the main window's own object (gui_root: QSO / monitor tags) is told too; GUI-44: it holds the mark
    # unless it or its Tk window drew again
    main_drew = _draws_again(gui_root, areas, alive=root) if gui_root is not root else False
    holders = [] if main_drew or _draws_again(root, areas) else [root]
    holders += [win for win in open_toplevels(root) if not _draws_again(win, areas)]
    for win in holders:
        _watch_close(mirror, win)
    tokens = [token_of(win) for win in holders]
    for area in areas:
        mirror.release_factory(area, tokens)
    logger.info(f"Remote config: {', '.join(areas)} came from the station, {len(holders)} window(s) still show "
                f"factory values (saving waits until they closed)")
    return list(areas)


def _draws_again(win, areas: tuple, alive=None) -> bool:
    """ alive: the Tk window that tells whether win is gone (win itself if None) """
    fnc = getattr(win, RELOADED_METHOD, None)
    if not callable(fnc):
        return False
    try:
        return fnc(areas) is True
    except tk.TclError:                 # GUI-44 KANN 1: drew again only if it is gone, else it holds the mark
        try:
            return not (win if alive is None else alive).winfo_exists()
        except tk.TclError:
            return True                 # gone with its interpreter: holds nothing
        except AttributeError:
            return False                # nothing to ask whether it is gone: it holds the mark


def token_of(win) -> int:
    token = getattr(win, TOKEN_ATTR, None)
    if token is None:
        token = next(_tokens)
        try:
            setattr(win, TOKEN_ATTR, token)
        except AttributeError:
            pass                        # a window without attributes: a new token each time (never a release)
    return token


def _watch_close(mirror, win):
    if getattr(win, '_gui281_watched', False):
        return
    token = token_of(win)

    def closed(event):
        if event.widget is win:
            mirror.window_closed(token)
    try:
        win.bind('<Destroy>', closed, add='+')
        win._gui281_watched = True
    except tk.TclError:
        mirror.window_closed(token)     # gone already
