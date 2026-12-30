"""Cut / Copy / Paste / Select all for every text field and entry line (KOORDINATION>GUI-92 round 1).

install(root) binds the menu and Ctrl+A on the widget classes once (Text, Entry, TEntry, TCombobox, Spinbox,
TSpinbox), so every window has it, also the ones of other teams, without touching their files. A widget with a
right-click binding of its own (gui/gui_classes/guiRightClick_Menu.ContextMenu, tnc terminal ...) keeps its menu:
the class handler sees the widget binding and does nothing.
The entries come from gui/gui_classes/text_menu_model.py (Tk-free); the actions run the virtual events
<<Cut>>/<<Copy>>/<<Paste>> of Tk, so the menu does exactly what the keys do. tk_popup closes itself: no
bindings on the root, the menu bar stays usable.
"""
import tkinter as tk
from gui.gui_classes.guiCL_popup import popup_menu

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes import text_menu_model as tm

TEXT_CLASSES = ('Text',)
ENTRY_CLASSES = ('Entry', 'TEntry', 'TCombobox', 'Spinbox', 'TSpinbox')
_FLAG = '_popt_text_menu'
_MENU_ATTR = '_popt_text_menu_last'


def _tr(key: str) -> str:
    try:
        return get_strTab(key, POPT_CFG.get_guiCFG_language())
    except Exception:
        return key


def is_text(widget) -> bool:
    return widget.winfo_class() in TEXT_CLASSES


def editable(widget) -> bool:
    try:
        state = str(widget.cget('state'))
    except tk.TclError:
        return False
    return state not in ('disabled', 'readonly')


def has_selection(widget) -> bool:
    try:
        if is_text(widget):
            return bool(widget.tag_ranges(tk.SEL))
        return bool(widget.selection_present())
    except (tk.TclError, AttributeError):
        return False


def has_text(widget) -> bool:
    try:
        return bool(widget.get('1.0', 'end-1c') if is_text(widget) else widget.get())
    except (tk.TclError, TypeError):
        return False


def can_paste(widget) -> bool:
    try:
        return bool(widget.clipboard_get())
    except tk.TclError:
        return False


def select_all(widget):
    """ select everything in the field (Text: also when it is disabled) """
    try:
        if is_text(widget):
            widget.tag_add(tk.SEL, '1.0', 'end-1c')
            widget.mark_set(tk.INSERT, '1.0')
            widget.see(tk.INSERT)
        else:
            widget.select_range(0, tk.END)
            widget.icursor(tk.END)
    except (tk.TclError, AttributeError):
        pass


def run(widget, action: str):
    if action == tm.SELECT_ALL:
        select_all(widget)
        return
    if action == tm.COPY and is_text(widget) and not editable(widget):
        # a disabled Text ignores <<Copy>> on some Tk versions: copy by hand
        try:
            text = widget.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            return
        widget.clipboard_clear()
        widget.clipboard_append(text)
        return
    widget.event_generate(tm.VIRTUAL[action])


def build(widget) -> tk.Menu:
    """ the menu for the current state of widget (one per widget: the last one is replaced) """
    aqua = widget.tk.call('tk', 'windowingsystem') == 'aqua'
    old = getattr(widget, _MENU_ATTR, None)
    if old is not None:
        try:
            old.destroy()
        except tk.TclError:
            pass
    menu = tk.Menu(widget, tearoff=0)
    setattr(widget, _MENU_ATTR, menu)
    for ent in tm.entries(editable(widget), has_selection(widget), can_paste(widget), has_text(widget), aqua):
        if ent is None:
            menu.add_separator()
            continue
        action, key, enabled, accel = ent
        menu.add_command(label=_tr(key), accelerator=accel, state='normal' if enabled else 'disabled',
                         command=lambda a=action: run(widget, a))
    return menu


def own_menu(widget) -> bool:
    """ True when the widget has a right-click binding of its own """
    from gui.gui_classes.guiCL_row_menu import ALL_MENU_BUTTONS
    for seq in ALL_MENU_BUTTONS:
        try:
            if widget.bind(seq):
                return True
        except tk.TclError:
            return True
    return False


def _popup(event):
    widget = event.widget
    if not isinstance(widget, tk.Misc) or own_menu(widget):
        return None
    try:
        widget.focus_set()
        menu = build(widget)
    except tk.TclError:
        return None
    popup_menu(menu, event.x_root, event.y_root)
    return None


def _select_all_key(event):
    select_all(event.widget)
    return 'break'                      # not Tk's 'line start' (X11) and not the main window's own Ctrl+A


def install(root):
    """ once per Tk root (all windows share the class bindings) """
    if getattr(root, _FLAG, False):
        return
    from gui.gui_classes.guiCL_row_menu import mouse_buttons
    aqua = root.tk.call('tk', 'windowingsystem') == 'aqua'
    buttons = mouse_buttons(root)       # GUI-2-166 (Mac M1): Tk 9 aqua right button = Button-3
    for cls in TEXT_CLASSES + ENTRY_CLASSES:
        for seq in buttons:
            root.bind_class(cls, seq, _popup, add='+')
        for seq in ('<Control-a>', '<Control-A>') + (('<Command-a>',) if aqua else ()):
            root.bind_class(cls, seq, _select_all_key)
    setattr(root, _FLAG, True)
