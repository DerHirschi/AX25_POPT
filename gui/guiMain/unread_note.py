"""
GCV-20 (Testwache, KOORDINATION>GUI-325): a window of the remote GUI built while the core's areas it read were not
in the config copy - not loaded yet (x10) or refused for this login's role (cfg.get 'needs role admin') - showed the
factory values as if they were the station's. One place for every window (the toplevel manager opens them):

    with watch(gui_root) as seen:       # the areas the GUI thread reads while the window is built
        build the window
    mark(window, seen, gui_root)        # a note in the window and its input fields locked, if one is missing

The note says which areas and why; the inputs are read only (a save of an area not read is refused anyway, the
copy's NotRead / SECURITY>GUI-40). Locally nothing happens (the copy reads nothing). The settings window covers its
pages one by one (guiSettingsMain: _take_unread) and is left alone here (OWN_NOTE_ATTR).
"""
import contextlib
import logging
import tkinter as tk
from tkinter import ttk

logger = logging.getLogger('PoPT')

NOTE_NAME = 'gcv20_unread_note'         # the note label's Tk name (one a window; P176 compares widget paths)
OWN_NOTE_ATTR = '_built_unread'         # a window that marks its pages itself (the settings window)
NOTE_WRAP_MIN = 320                     # px: the note wraps at the window width, at least this
INPUT_CLASSES = ('TEntry', 'TSpinbox', 'TCombobox', 'TCheckbutton', 'TRadiobutton', 'TScale',
                 'Entry', 'Spinbox', 'Checkbutton', 'Radiobutton', 'Scale', 'Text')


def _mirror(gui_root):
    try:
        from gui.guiMain.ui_access import mirror_of
        return mirror_of(gui_root)
    except Exception as ex:     # noqa: BLE001 - no mirror (tests, start): no note
        logger.debug(f'Unread note: no mirror ({ex!r})')
        return None


@contextlib.contextmanager
def watch(gui_root):
    """ the set of the core's areas read by the GUI thread while the block runs (empty locally) """
    reads = getattr(_mirror(gui_root), 'reads', None)
    if not callable(reads):
        yield set()
        return
    with reads() as seen:
        yield seen


def missing(gui_root, areas) -> tuple:
    """ (unread areas, refused for the role: bool) """
    mirror = _mirror(gui_root)
    unread = getattr(mirror, 'unread', None)
    if not callable(unread) or not areas:
        return [], False
    gone = unread(sorted(areas))
    refused = getattr(mirror, 'refused', None)
    return gone, bool(gone and callable(refused) and refused(gone))


def mark(win, areas, gui_root) -> bool:
    """ the note in win (a Toplevel, or a window object with .window) and its inputs locked when an area it read is
    missing; -> True if marked """
    top = getattr(win, 'window', win)
    if not isinstance(top, tk.Misc) or getattr(win, OWN_NOTE_ATTR, None) is not None:
        return False
    gone, refused = missing(gui_root, areas)
    if not gone:
        return False
    try:
        if not top.winfo_exists():
            return False
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        key = 'cfg_page_admin_only' if refused else 'cfg_win_unread_note'
        text = get_strTab(key, POPT_CFG.get_guiCFG_language()).format(areas=', '.join(gone))
        _note(top, text)
        lock_inputs(top)
    except tk.TclError as ex:
        logger.debug(f'Unread note: window went meanwhile ({ex!r})')
        return False
    logger.info(f"Remote GUI: window {top.winfo_name()} built without the core's {', '.join(gone)} "
                f"({'refused for the role' if refused else 'not read yet'}) - note shown, inputs locked")
    return True


def _note(top, text: str):
    """ the note above the content (pack) or below it (grid: no row above row 0) """
    old = top.children.get(NOTE_NAME)
    if old is not None:
        old.destroy()
    note = ttk.Label(top, text=text, foreground='red', justify=tk.LEFT, name=NOTE_NAME,
                     wraplength=max(NOTE_WRAP_MIN, top.winfo_width() - 16))
    note.bind('<Configure>', lambda e: note.configure(wraplength=max(NOTE_WRAP_MIN, e.width - 8)), add='+')
    packed = [w for w in top.pack_slaves() if w is not note]
    if packed or not top.grid_slaves():
        if packed:
            note.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(4, 2), before=packed[0])
        else:
            note.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(4, 2))
        return
    rows = [int(w.grid_info().get('row', 0)) for w in top.grid_slaves()]
    note.grid(row=max(rows) + 1, column=0, columnspan=99, sticky='we', padx=8, pady=(2, 4))


def lock_inputs(widget):
    """ every input field below widget read only (buttons stay: closing, other tabs) """
    for child in widget.winfo_children():
        cls = child.winfo_class()
        if cls in INPUT_CLASSES:
            try:
                if isinstance(child, ttk.Widget):
                    child.state(['disabled'])
                else:
                    child.configure(state='disabled')
            except (tk.TclError, AttributeError):
                pass            # a widget without a state: it stays as it is
        lock_inputs(child)
