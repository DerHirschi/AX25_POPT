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

RECHECK_MS, RECHECK_TRIES = 2000, 60     # not read yet: looked again every 2 s, two minutes long
MARK_ATTR = '_gcv20_marked'           # (areas, whole, gui_root) of a marked window; () looked at
NOTE_NAME = 'gcv20_unread_note'         # the note label's Tk name (one a window; P176 compares widget paths)
OWN_NOTE_ATTR = '_built_unread'         # a window that marks its pages itself (the settings window)
NOTE_WRAP_MIN = 320                     # px: the note wraps at the window width, at least this
INPUT_CLASSES = ('TEntry', 'TSpinbox', 'TCombobox', 'TCheckbutton', 'TRadiobutton', 'TScale',
                 'Entry', 'Spinbox', 'Checkbutton', 'Radiobutton', 'Scale', 'Text')
# a window that is not a settings window (MH, routing, signatures ...): its search / filter fields and texts stay -
# the settings in it are switches and numbers
SETTING_CLASSES = ('TSpinbox', 'TCheckbutton', 'TRadiobutton', 'TScale', 'Spinbox', 'Checkbutton', 'Radiobutton',
                   'Scale')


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


def mark(win, areas, gui_root, whole: bool = True) -> bool:
    """ the note in win (a Toplevel, or a window object with .window) and its inputs locked when an area it read is
    missing; whole: a settings window, every input read only - else only its switches and numbers (the settings of
    a window like MH) and a note that says 'parts'; -> True if marked """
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
        if whole:
            key = 'cfg_page_admin_only' if refused else 'cfg_win_unread_note'
        else:
            key = 'cfg_win_part_refused' if refused else 'cfg_win_part_unread'
        text = get_strTab(key, POPT_CFG.get_guiCFG_language()).format(areas=', '.join(gone))
        _note(top, text)
        lock_inputs(top, INPUT_CLASSES if whole else SETTING_CLASSES)
    except tk.TclError as ex:
        logger.debug(f'Unread note: window went meanwhile ({ex!r})')
        return False
    setattr(top, MARK_ATTR, (tuple(gone), whole, gui_root))
    _inherit_on(top)
    if not refused:
        _recheck_later(top, tuple(gone), gui_root, RECHECK_TRIES)
    logger.info(f"Remote GUI: window {top.winfo_name()} built without the core's {', '.join(gone)} "
                f"({'refused for the role' if refused else 'not read yet'}) - note shown, inputs locked")
    return True


def _recheck_later(top, areas, gui_root, tries: int):
    try:
        top.after(RECHECK_MS, lambda: _recheck(top, areas, gui_root, tries - 1))
    except tk.TclError:
        pass                    # the window went meanwhile


def _recheck(top, areas, gui_root, tries: int):
    """ not read yet: once the core's values came the note says so - the window drew on the factory copy, its
    save stays refused until it is opened again (GUI-281), its settings stay locked """
    try:
        note = top.children.get(NOTE_NAME) if top.winfo_exists() else None
    except tk.TclError:
        return
    if note is None:
        return
    gone, _refused = missing(gui_root, areas)
    if gone and tries > 0:
        _recheck_later(top, areas, gui_root, tries)
        return
    if gone:
        return
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    try:
        note.configure(text=get_strTab('cfg_win_values_came', POPT_CFG.get_guiCFG_language()).format(
            areas=', '.join(areas)))
    except tk.TclError:
        pass                    # the window went meanwhile


def _inherit_on(top):
    """ once per Tk: a dialog of a marked window (opened over one of its buttons) shows the window's values -
    it gets the note too, when it is mapped (one class binding for every dialog, no code in the dialogs) """
    root = top._root()
    if getattr(root, '_gcv20_inherit', False):
        return
    root._gcv20_inherit = True
    root.bind_class('Toplevel', '<Map>', _inherited, add='+')


def _inherited(event):
    win = event.widget
    if not isinstance(win, tk.Toplevel) or getattr(win, MARK_ATTR, None) is not None:
        return
    setattr(win, MARK_ATTR, ())         # looked at once (a <Map> comes again on every deiconify)
    try:
        parent = win.master.winfo_toplevel() if win.master is not None else None
    except tk.TclError:
        return
    got = getattr(parent, MARK_ATTR, None) if parent is not win else None
    if got:
        areas, whole, gui_root = got
        mark(win, areas, gui_root, whole=whole)


def _note(top, text: str):
    """ -> the note label: above the content (pack) or below it (grid: no row above row 0) """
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
        return note
    rows = [int(w.grid_info().get('row', 0)) for w in top.grid_slaves()]
    note.grid(row=max(rows) + 1, column=0, columnspan=99, sticky='we', padx=8, pady=(2, 4))
    return note


def lock_inputs(widget, classes=INPUT_CLASSES):
    """ the input fields of classes below widget read only (buttons stay: closing, other tabs) """
    for child in widget.winfo_children():
        cls = child.winfo_class()
        if cls in classes:
            try:
                if isinstance(child, ttk.Widget):
                    child.state(['disabled'])
                else:
                    child.configure(state='disabled')
            except (tk.TclError, AttributeError):
                pass            # a widget without a state: it stays as it is
        lock_inputs(child, classes)
