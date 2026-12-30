"""
Dialog 'Guestbook entries' (KOORDINATION>GUI-2-160, R82 user wish: delete spam): Settings > General > Guestbook >
'Entries ...'. Until now only the CLI had GUEST [n] / GUEST DEL <nr>.

- A list of all stored entries (at most keep), newest first: number, date/time, call, text. Several rows can be
  selected. 'Delete' asks first and names the count; 'Delete all of this call' takes every shown entry of the call
  of the selected row (asks with count and call); 'Refresh'. Also while the guestbook is off (it says so): the
  entries stay in the database.
- The text of another station is only shown (guestbook_model.clean: control and bidi characters out, never a
  variable, nothing clickable).
- Over the core's facade (cli/guestbook_ui_port): guestbook.entries in pages, guestbook.delete with result; admin -
  a remote admin may (N172); a remote login without the query (viewer / operator) gets the reason and no question.
  Every deletion has its audit line in the core (way, by, count, calls).
- busy() while a question is out (PRIO 176 driver, pattern of GUI-300 / PRP-136).
- The window never scrolls as a form; only the list scrolls (user rule 1280x720 / 1536x810).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from gui.guiMain import ui_access
from gui.settings import guestbook_model as gm
from gui.settings.port_settings.common import show_state

COLS = (('nr', 'gbw_col_nr', 56, tk.E), ('time', 'gbw_col_time', 128, tk.W), ('call', 'gbw_col_call', 96, tk.W),
        ('text', 'gbw_col_text', 420, tk.W))
ROWS = 16
WRAP = 600


class UiLink:
    """ the way to the core: ui_access (local or remote client of the window's main window) """

    def __init__(self, owner):
        self._win = owner

    @property
    def _owner(self):
        """ the main window above the dialog (the holder of the client: settings window -> main window) """
        from gui.settings.core_link import owner_of
        return owner_of(self._win)

    def entries(self, done, offset: int, limit: int) -> int:
        """ a page of guestbook.entries (slow: done(ok, error, result) later) """
        return ui_access.core_query_then(self._owner, 'guestbook.entries', done, offset=offset, limit=limit)

    def delete(self, done, ids) -> int:
        """ guestbook.delete with result {'deleted', 'missing'} """
        return ui_access.core_call_result(self._owner, 'guestbook.delete', done, ids=list(ids))


def default_tr(key: str) -> str:
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


class GuestbookWindow(tk.Toplevel):
    def __init__(self, owner, tr=None, link=None):
        tk.Toplevel.__init__(self, owner)
        self._tr = tr or default_tr
        self._link = link or UiLink(owner)
        self._rows = []                 # (nr, when, call, text) as shown
        self._loading = []              # rows of the pages so far while loading
        self._pending = 0               # questions out
        self._result = None             # the last page's head (on, keep, total, available)
        self._note = None               # (state, text) shown after the next load (a deletion)
        self._allowed = ui_access.login_offers('guestbook.entries') is not False
        self.title(self._tr('gbw_title'))
        try:
            self.transient(owner.winfo_toplevel())
        except tk.TclError:
            pass
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        self._build()
        if self._allowed:
            self.refresh()
        else:
            show_state(self._msg, 'off', self._tr('win_need_admin'))
            self._update_buttons()

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        self._head = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._head.grid(row=0, column=0, sticky='w', pady=(0, 4))
        box = ttk.Frame(page)
        box.grid(row=1, column=0, sticky='nsew')
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(box, columns=[c[0] for c in COLS], show='headings', height=ROWS,
                                 selectmode='extended')
        for col, key, width, anchor in COLS:
            self.tree.heading(col, text=self._tr(key), anchor=anchor)
            self.tree.column(col, width=width, minwidth=40, anchor=anchor, stretch=(col == 'text'))
        bar = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        self.tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self.tree.bind('<Delete>', lambda _e: self.delete_selected())
        self._msg = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._msg.grid(row=2, column=0, sticky='w', pady=(4, 0))
        page.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(240, e.width - 24))
                                            for lbl in (self._head, self._msg)])
        btns = ttk.Frame(page)
        btns.grid(row=3, column=0, sticky='we', pady=(8, 0))
        self.btn_delete = ttk.Button(btns, text=self._tr('gbw_delete'), command=self.delete_selected)
        self.btn_delete.grid(row=0, column=0, sticky='w', padx=(0, 6))
        self.btn_call = ttk.Button(btns, text=self._tr('gbw_delete_call'), command=self.delete_call)
        self.btn_call.grid(row=0, column=1, sticky='w', padx=(0, 6))
        self.btn_refresh = ttk.Button(btns, text=self._tr('gbw_refresh'), command=self.refresh)
        self.btn_refresh.grid(row=0, column=2, sticky='w')
        btns.columnconfigure(3, weight=1)
        ttk.Button(btns, text=self._tr('close'), command=self.close).grid(row=0, column=4, sticky='e')

    # ------------------------------------------------------------------ state
    def busy(self) -> bool:
        return self._pending > 0

    def selected_ids(self) -> list:
        return [int(i) for i in self.tree.selection()]

    def _update_buttons(self):
        idle = self._allowed and not self.busy()
        sel = bool(self.tree.selection()) and idle
        for btn, on in ((self.btn_delete, sel), (self.btn_call, sel), (self.btn_refresh, idle)):
            try:
                btn.state(['!disabled'] if on else ['disabled'])
            except tk.TclError:
                pass

    def _failed(self, error):
        show_state(self._msg, 'down', self._tr('gbw_error').format(gm.clean(error) or '-'))
        self._update_buttons()

    # ------------------------------------------------------------------ load
    def refresh(self):
        if not self._allowed or self.busy():
            return
        self._loading = []
        show_state(self._msg, 'wait', self._tr('gbw_loading'))
        self._ask(0)

    def _ask(self, offset: int):
        self._pending += 1
        self._update_buttons()
        job = self._link.entries(self._page_came, offset=offset, limit=gm.PAGE)
        if not job:
            self._pending -= 1
            self._failed('no connection to the core')

    def _page_came(self, ok, error='', result=None):
        self._pending = max(0, self._pending - 1)
        if not self.winfo_exists():
            return
        if not ok or not isinstance(result, dict):
            self._failed(error)
            return
        self._loading += gm.page_rows(result)
        if gm.more(result, len(self._loading)):
            self._ask(len(self._loading))
            return
        self._result = result
        self._show(self._loading)

    def _show(self, rows):
        self._rows = list(rows)
        self.tree.delete(*self.tree.get_children())
        for nr, when, call, text in self._rows:
            self.tree.insert('', tk.END, iid=str(nr), values=(nr, when, call, text))
        res = self._result or {}
        head = [self._tr('gbw_count').format(int(res.get('total') or 0), int(res.get('keep') or 0))]
        if res.get('on') is not True:
            head.append(self._tr('gbw_off'))
        self._head.configure(text='  '.join(head))
        if res.get('available') is False:
            show_state(self._msg, 'off', self._tr('gbw_no_db'))
        elif self._note is not None:
            show_state(self._msg, *self._note)
        elif not self._rows:
            show_state(self._msg, 'off', self._tr('gbw_empty'))
        else:
            self._msg.configure(text='')
        self._note = None
        self._update_buttons()

    # ------------------------------------------------------------------ delete
    def delete_selected(self):
        ids = self.selected_ids()
        if ids and self._allowed and not self.busy() and \
                self._ask_yes(self._tr('gbw_ask_delete').format(len(ids))):
            self._delete(ids)

    def delete_call(self):
        sel = self.selected_ids()
        if not sel or not self._allowed or self.busy():
            return
        call = next((r[2] for r in self._rows if r[0] == sel[0]), '')
        ids = gm.ids_of_call(self._rows, call)
        if ids and self._ask_yes(self._tr('gbw_ask_call').format(len(ids), call)):
            self._delete(ids)

    def _ask_yes(self, text) -> bool:
        return bool(messagebox.askyesno(self._tr('gbw_title'), text, parent=self))

    def _delete(self, ids):
        self._pending += 1
        self._update_buttons()
        job = self._link.delete(self._deleted, ids)
        if not job:
            self._pending -= 1
            self._failed('no connection to the core')

    def _deleted(self, ok, error='', result=None):
        self._pending = max(0, self._pending - 1)
        if not self.winfo_exists():
            return
        if not ok:
            self._failed(error)
            return
        done = (result or {}).get('deleted') or [] if isinstance(result, dict) else []
        self._note = ('up', self._tr('gbw_deleted').format(len(done)))
        self.refresh()

    def close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass


def open_guestbook(owner, tr=None):
    """ the dialog of owner (one at a time: an open one comes to the front) """
    win = getattr(owner, '_guestbook_win', None)
    try:
        if win is not None and win.winfo_exists():
            win.lift()
            return win
    except tk.TclError:
        pass
    win = GuestbookWindow(owner, tr=tr)
    try:
        owner._guestbook_win = win
    except AttributeError:
        pass
    return win
