"""Right-click menu for a ttk.Treeview (DEV-GUI RM1). Rules and entry format: gui/gui_classes/row_menu_model.py.

    RowMenu(tree, entries, tr)          tr: str key -> text (e.g. lambda k: get_strTab(k, lang))

Right click (Button-3; on macOS also Button-2 and Ctrl+click) on a row opens the menu for that row without
changing the selection. Copy goes to the clipboard of the tree's application.

PRIO 67 stage 1 (user decisions via KOORDINATION):
- install(root) puts "copy cell" / "copy row(s)" on EVERY Treeview through class bindings, also in the windows
  of other teams, without touching their files. A RowMenu of the owner adds its entries in front of these.
  no_row_menu(tree) switches it off for one table; a table with a right-click binding of its own keeps that.
- Keyboard: the menu key and Shift+F10 open the menu for the focused row. A window that binds Shift+F10
  itself keeps it (main window: F-text 10).
"""
import tkinter as tk

from gui.gui_classes.guiCL_popup import popup_menu
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.row_menu_model import resolve, with_base, call_from_shown

_ATTR = '_popt_row_menu'
_OFF = '_popt_no_row_menu'
_FLAG = '_popt_table_menu'
MENU_KEYS = ('<KeyPress-Menu>', '<KeyPress-App>')       # X11 / Windows name of the menu key
SHIFT_F10 = '<Shift-F10>'


def _tr(key: str) -> str:
    try:
        return get_strTab(key, POPT_CFG.get_guiCFG_language(), warning=False)
    except Exception:                   # no config yet (tests, early start): show the key
        return key


ALL_MENU_BUTTONS = ('<Button-3>', '<Button-2>', '<Control-Button-1>')     # every sequence a menu may sit on


def mouse_buttons(widget) -> tuple:
    """ the mouse sequences of a context menu on this Tk (KOORDINATION>GUI-2-166, Mac M1/M2) - the one place:
        Tk's own <<ContextMenu>> where it has one (Tk >= 8.7 / 9: aqua right button = Button-3, Button-2 is the
        middle one there and opens no menu), on aqua with Ctrl+click; Tk 8.6 (the exe on Python 3.8) has none:
        aqua right button = Button-2 and Ctrl+click, X11 / Windows Button-3 """
    try:
        aqua = widget.tk.call('tk', 'windowingsystem') == 'aqua'
    except tk.TclError:
        aqua = False
    try:
        tk_seqs = [str(s) for s in widget.event_info('<<ContextMenu>>') if 'Button' in str(s)]
    except tk.TclError:
        tk_seqs = []
    if tk_seqs:
        if aqua and '<Control-Button-1>' not in tk_seqs:
            tk_seqs.append('<Control-Button-1>')
        return tuple(tk_seqs)
    return ('<Button-2>', '<Control-Button-1>') if aqua else ('<Button-3>',)


def bind_menu(widget, handler, add='+') -> tuple:
    """ binds handler to every context menu sequence of mouse_buttons (add None: replaces as bind() does) """
    seqs = mouse_buttons(widget)
    for seq in seqs:
        widget.bind(seq, handler, add=add)
    return seqs


class RowMenu:
    def __init__(self, tree, entries, tr, columns=None, base=True, bind=True):
        self._tree = tree
        self._entries = with_base(entries) if base else list(entries)
        self._tr = tr
        self._columns = columns            # columns for "copy rows"; default: the shown columns
        self._menu = tk.Menu(tree, tearoff=0)
        self.last_iid = ''
        self.bound = bind                   # False: opened by the class bindings of install()
        setattr(tree, _ATTR, self)
        if bind:
            for seq in mouse_buttons(tree):
                tree.bind(seq, self._popup, add='+')

    # ------------------------------------------------------------------ data
    def _copy_columns(self):
        if self._columns:
            return list(self._columns)
        shown = self._tree.cget('displaycolumns')
        if not shown or shown in ('#all', ('#all',)):
            return list(self._tree.cget('columns'))
        return list(shown) if not isinstance(shown, str) else shown.split()

    def _row_values(self, iid):
        cols = self._copy_columns()
        return [self._tree.set(iid, c) for c in cols]

    def column_at(self, x: int) -> str:
        """key of the column at x ('' for the tree column or nothing)"""
        col = self._tree.identify_column(x)
        try:
            index = int(str(col).lstrip('#')) - 1
        except ValueError:
            return ''
        shown = self._shown_columns()          # identify_column counts the shown columns
        return shown[index] if 0 <= index < len(shown) else ''

    def _shown_columns(self):
        shown = self._tree.cget('displaycolumns')
        if not shown or shown in ('#all', ('#all',)):
            return list(self._tree.cget('columns'))
        return list(shown) if not isinstance(shown, str) else shown.split()

    def lines(self, iid, column: str = ''):
        """resolve() result for a row (also used by tests). column: the column under the mouse."""
        values = dict(self._tree.set(iid))
        values['#iid'] = iid
        values['#col'] = column or (self._shown_columns() or [''])[0]
        selection = self._tree.selection()
        rows_iids = [i for i in selection] if iid in selection else [iid]
        rows_iids.sort(key=self._tree.index)
        return resolve(self._entries, values, self._tr, [self._row_values(i) for i in rows_iids])

    # ------------------------------------------------------------------ menu
    def copy(self, text: str):
        self._tree.clipboard_clear()
        self._tree.clipboard_append(text)

    def _run(self, kind, payload):
        if kind == 'copy':
            self.copy(payload)
        elif kind == 'action':
            callback, value = payload
            callback(value)

    def build(self, iid, column: str = ''):
        menu = self._menu
        end = menu.index(tk.END)
        for index in range(end + 1 if end is not None else 0):
            if menu.type(index) == 'cascade':           # PRIO 165: the submenus of the last opening
                menu.nametowidget(menu.entrycget(index, 'menu')).destroy()
        menu.delete(0, tk.END)
        self._fill(menu, self.lines(iid, column))
        return menu

    def _fill(self, menu, lines):
        for kind, label, enabled, payload in lines:
            if kind == 'sep':
                menu.add_separator()
                continue
            state = tk.NORMAL if enabled else tk.DISABLED
            if kind == 'cascade':
                sub = tk.Menu(menu, tearoff=0)
                self._fill(sub, payload)
                menu.add_cascade(label=label, menu=sub, state=state)
                continue
            menu.add_command(label=label, state=state, command=lambda k=kind, p=payload: self._run(k, p))

    def _post(self, iid, column, x_root, y_root):
        self.last_iid = iid
        self._shown_at = (iid, column)
        menu = self.build(iid, column)
        # P149: a line greyed until the core answered (userdb_known) comes alive in the open menu
        from gui.UserDB import userdb_known
        userdb_known.on_answer(self._answer_came)
        popup_menu(menu, x_root, y_root)

    def _answer_came(self):
        """ P149: an answer changed what a line may do - the menu drawn again while it is open, else nothing """
        try:
            open_now = bool(self._menu.winfo_ismapped())
        except tk.TclError:
            open_now = False
        if not open_now:
            from gui.UserDB import userdb_known
            userdb_known.off_answer(self._answer_came)
            return
        iid, column = getattr(self, '_shown_at', ('', ''))
        if iid and self._tree.exists(iid):
            self.build(iid, column)

    def _popup(self, event):
        iid = self._tree.identify_row(event.y)
        if not iid:
            return None
        self._post(iid, self.column_at(event.x), event.x_root, event.y_root)
        return 'break'

    def key_row(self) -> str:
        """row for the keyboard: the focused row, else the first selected, else the first row"""
        tree = self._tree
        iid = tree.focus()
        if not iid or not tree.exists(iid):
            sel = tree.selection()
            iid = sel[0] if sel else ''
        if not iid:
            children = tree.get_children('')
            iid = children[0] if children else ''
        return iid

    def popup_key(self):
        iid = self.key_row()
        if not iid:
            return None
        tree = self._tree
        tree.see(iid)
        tree.update_idletasks()
        box = tree.bbox(iid) or (0, 0, 0, 0)
        self._post(iid, '', tree.winfo_rootx() + box[0] + 20, tree.winfo_rooty() + box[1] + box[3])
        return 'break'


# ------------------------------------------------------------------ every table (class bindings)
def no_row_menu(tree):
    """no base menu on this table (it has a menu of its own that is not a widget binding)"""
    setattr(tree, _OFF, True)


def own_binding(tree) -> bool:
    for seq in ALL_MENU_BUTTONS:
        try:
            if tree.bind(seq):
                return True
        except tk.TclError:
            return True
    return False


def menu_of(tree, create: bool = True):
    """The RowMenu of a table: the owner's, else a base menu (made on first use); None: no menu here."""
    if getattr(tree, _OFF, False):
        return None
    menu = getattr(tree, _ATTR, None)
    if menu is None and create and not own_binding(tree):
        menu = RowMenu(tree, [], _tr, bind=False)
    return menu


def _class_popup(event):
    tree = event.widget
    if not isinstance(tree, tk.Misc):
        return None
    menu = menu_of(tree)
    if menu is None or menu.bound:      # the owner's own binding already ran
        return None
    return menu._popup(event)


def _class_key(event):
    tree = event.widget
    if not isinstance(tree, tk.Misc):
        return None
    if event.keysym == 'F10':
        try:
            if tree.winfo_toplevel().bind(SHIFT_F10):
                return None             # the window's own Shift+F10 (main window: F-text 10)
        except tk.TclError:
            return None
    menu = menu_of(tree)
    if menu is None:
        return None
    return menu.popup_key()


def install(root):
    """once per Tk root: all Treeviews of all windows share the class bindings"""
    if getattr(root, _FLAG, False):
        return
    for seq in mouse_buttons(root):
        root.bind_class('Treeview', seq, _class_popup, add='+')
    for seq in (SHIFT_F10,) + MENU_KEYS:
        try:
            root.bind_class('Treeview', seq, _class_key, add='+')
        except tk.TclError:
            pass                        # key name not known on this platform
    setattr(root, _FLAG, True)


def open_userdb(gui_root, call: str):
    """Shared action: user database window at this call (the window falls back to the call without SSID)."""
    call = str(call or '').strip().rstrip('*').upper()
    if call:
        gui_root.toplevel_manager.open_user_db_win(ent_key=call)


def userdb_known(gui_root, call) -> bool:
    """ P149 (user): the call (or its base call) has a User-DB entry - from the main window's cache, never waiting;
        unknown or not answered yet: False (gui/UserDB/userdb_known.py) """
    from gui.UserDB import userdb_known as _known
    return _known.known(gui_root, call)


def userdb_entry(gui_root, column: str) -> tuple:
    """ P149: the row menu entry 'In User-DB anzeigen' on a call column - greyed when the call has no entry """
    return ('action', 'rm_open_userdb', lambda call: open_userdb(gui_root, call), column,
            lambda values: userdb_known(gui_root, values.get(column)))


def open_station_monitor(gui_root, call: str):
    """Shared action (PRIO 65 D4): station monitor window of this call ('ALIAS:CALL' and '*' are cut off)."""
    call = call_from_shown(str(call or '').strip().rstrip('*')).upper()
    if call:
        gui_root.toplevel_manager.open_station_monitor(call)


def remote_gpio_peer(gui_root, call) -> str:
    """ R72 PRIO 106: the peer with a key of PRP over UI for a call of a table ('' = none, no menu line): not in a
    remote GUI (remote GPIO only at the core's computer) and not with the module Automation hidden """
    from gui import gui_modules
    from gui.automation.remote_gpio_view import keyed_peer, pairs_of
    from gui.guiMain.module_hint import modules_cfg
    from gui.settings import core_link
    try:
        if not gui_modules.is_on('window', 'remote_gpio', modules_cfg()) or core_link.remote(gui_root):
            return ''
    except Exception:                   # no config yet (early start, tests): no line
        return ''
    if not call:
        return ''
    return keyed_peer(pairs_of(core_link.query(gui_root, 'prp.ui_keys')), call)


def open_remote_gpio(gui_root, call: str):
    """Shared action (R72 PRIO 106): the window "Fern-GPIO" with the keyed peer of this call chosen."""
    peer = remote_gpio_peer(gui_root, call)
    if peer:
        gui_root.toplevel_manager.open_remote_gpio(peer)


def remote_gpio_entry(gui_root, column: str) -> tuple:
    """Row menu entry 'Fern-GPIO ...' on the call column (MH, UserDB): only for a station with a key (N194 c)."""
    return ('action', 'rg_menu', lambda call: open_remote_gpio(gui_root, call), column, None,
            lambda values: bool(remote_gpio_peer(gui_root, values.get(column))))


def station_monitor_entry(gui_root, column: str) -> tuple:
    """Row menu entry 'Station monitor' on the call column (monitor table, MH, side frame, history)."""
    return 'action', 'sm_menu', lambda call: open_station_monitor(gui_root, call), column
