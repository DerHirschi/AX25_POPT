"""Right-click menu for text fields and entry lines (KOORDINATION>GUI-92 round 1) - Tk-free part.

Every tk.Text / ScrolledText / Entry / ttk.Entry / Combobox / Spinbox gets Cut, Copy, Paste and Select all, unless
the widget has a menu of its own. Decisions (coordination 21.12., user questions F10/F11): the menu shows the
keyboard shortcuts; Ctrl+A selects everything in the field that has the focus.

entries(state) -> [(action, label_key, enabled, accelerator) or None for a separator]
"""
from typing import List, Optional, Tuple

CUT, COPY, PASTE, SELECT_ALL = 'cut', 'copy', 'paste', 'select_all'
# string keys in cfg/string_tab.py (the old main window menu uses the same ones)
LABEL_KEYS = {CUT: 'cut', COPY: 'copy', PASTE: 'past', SELECT_ALL: 'select_all'}
# Tk virtual events: the class bindings of Text/Entry do the work, as with the keys
VIRTUAL = {CUT: '<<Cut>>', COPY: '<<Copy>>', PASTE: '<<Paste>>'}
_KEYS = {CUT: 'X', COPY: 'C', PASTE: 'V', SELECT_ALL: 'A'}


def accelerator(action: str, aqua: bool = False) -> str:
    return ('Cmd+' if aqua else 'Ctrl+') + _KEYS[action]


def entries(editable: bool, has_selection: bool, can_paste: bool, has_text: bool = True,
            aqua: bool = False) -> List[Optional[Tuple[str, str, bool, str]]]:
    """ Menu entries for the state of a field. A read-only field (monitor, QSO output) offers only Copy and
    Select all. """
    ret = []
    if editable:
        ret.append((CUT, LABEL_KEYS[CUT], has_selection, accelerator(CUT, aqua)))
    ret.append((COPY, LABEL_KEYS[COPY], has_selection, accelerator(COPY, aqua)))
    if editable:
        ret.append((PASTE, LABEL_KEYS[PASTE], can_paste, accelerator(PASTE, aqua)))
    ret.append(None)
    ret.append((SELECT_ALL, LABEL_KEYS[SELECT_ALL], has_text, accelerator(SELECT_ALL, aqua)))
    return ret
