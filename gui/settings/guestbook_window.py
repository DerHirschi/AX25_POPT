"""
Dialog 'Guestbook entries' (KOORDINATION>GUI-2-160 / GUI-2-164, R82 user wish: delete spam, keep, add): Settings >
General > Guestbook > 'Entries ...'. Before, only the CLI had GUEST [n] / GUEST DEL / PIN / UNPIN.

- A list of all stored entries: kept for good (DB-52, at most 50: 'x of 50' in the head) first, then newest first:
  kept, number, date/time, call, text. Several rows can be selected.
- 'Delete' asks first and names the count (and how many of them are kept); 'Delete all of this call' takes every
  shown entry of the call of the selected row (asks with count and call); 'Keep for good' / 'No longer keep'
  (at 50 a clear message); 'Refresh'.
- 'New entry': one of the own calls, a text of at most 140 characters (the SHOUT filter in the core, no flood
  limit for the sysop), 'keep' at once; 'Add entry'.
- Also while the guestbook is off (it says so): the entries stay in the database.
- The text of another station is only shown (guestbook_model.clean: control and bidi characters out, never a
  variable, nothing clickable).
- Over the core's facade (cli/guestbook_ui_port): guestbook.entries in pages, guestbook.delete / .pin / .add with
  result; admin - a remote admin may (N172); a remote login without the query (viewer / operator) gets the reason
  and no question. Every change has its audit line in the core (action, way, by, count, calls).
- busy() while a question is out (PRIO 176 driver, pattern of GUI-300 / PRP-136).
- The window never scrolls as a form; only the list scrolls (user rule 1280x720 / 1536x810).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from gui.guiMain import ui_access
from gui.settings import guestbook_model as gm
from gui.settings.port_settings.common import show_state

COLS = (('pin', 'gbw_col_pin', 56, tk.CENTER), ('nr', 'gbw_col_nr', 56, tk.E), ('time', 'gbw_col_time', 128, tk.W),
        ('call', 'gbw_col_call', 96, tk.W), ('text', 'gbw_col_text', 380, tk.W))
KEPT_MARK = '●'
ROWS = 14
WRAP = 600
PIN_MAX = 50                    # until the first answer (the core sends pin_max)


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

    def pin(self, done, ids, on: bool) -> int:
        """ guestbook.pin with result {'done', 'missing', 'full'} """
        return ui_access.core_call_result(self._owner, 'guestbook.pin', done, ids=list(ids), on=bool(on))

    def add(self, done, call: str, text: str, pinned: bool) -> int:
        """ guestbook.add with result {'nr', 'reason'} """
        return ui_access.core_call_result(self._owner, 'guestbook.add', done, call=str(call), text=str(text),
                                          pinned=bool(pinned))


def default_tr(key: str) -> str:
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


class GuestbookWindow(tk.Toplevel):
    def __init__(self, owner, tr=None, link=None):
        tk.Toplevel.__init__(self, owner)
        self._tr = tr or default_tr
        self._link = link or UiLink(owner)
        self._rows = []                 # (nr, when, call, text, kept) as shown
        self._loading = []              # rows of the pages so far while loading
        self._pending = 0               # questions out
        self._result = None             # the last page's head (on, keep, total, pinned, own_calls, available)
        self._note = None               # (state, text) shown after the next load (a change)
        self._allowed = ui_access.login_offers('guestbook.entries') is not False
        self.title(self._tr('gbw_title'))
        try:
            self.transient(owner.winfo_toplevel())
        except tk.TclError:
            pass
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e=None: self.close())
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
        self.tree.bind('<<TreeviewSelect>>', lambda _e=None: self._update_buttons())
        self.tree.bind('<Delete>', lambda _e=None: self.delete_selected())
        self._msg = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._msg.grid(row=2, column=0, sticky='w', pady=(4, 0))
        # what the selection does
        sel = ttk.Frame(page)
        sel.grid(row=3, column=0, sticky='w', pady=(8, 0))
        self.btn_delete = ttk.Button(sel, text=self._tr('gbw_delete'), command=self.delete_selected)
        self.btn_call = ttk.Button(sel, text=self._tr('gbw_delete_call'), command=self.delete_call)
        self.btn_pin = ttk.Button(sel, text=self._tr('gbw_pin'), command=lambda: self.pin_selected(True))
        self.btn_unpin = ttk.Button(sel, text=self._tr('gbw_unpin'), command=lambda: self.pin_selected(False))
        for col, btn in enumerate((self.btn_delete, self.btn_call, self.btn_pin, self.btn_unpin)):
            btn.grid(row=0, column=col, sticky='w', padx=(0, 6))
        # a new entry of the sysop
        add = ttk.LabelFrame(page, text=self._tr('gbw_add_title'), padding=(6, 2, 6, 6))
        add.grid(row=4, column=0, sticky='we', pady=(8, 0))
        add.columnconfigure(1, weight=1)
        self._call_var = tk.StringVar(self)
        self.call_box = ttk.Combobox(add, textvariable=self._call_var, state='readonly', width=10)
        self.call_box.grid(row=0, column=0, sticky='w', padx=(0, 6))
        self._text_var = tk.StringVar(self)
        self.text_entry = ttk.Entry(add, textvariable=self._text_var, width=40)
        self.text_entry.grid(row=0, column=1, sticky='we', padx=(0, 6))
        self._count = ttk.Label(add, text='', width=7, anchor=tk.E)
        self._count.grid(row=0, column=2, sticky='e', padx=(0, 6))
        self._keep_var = tk.BooleanVar(self, value=False)
        self.keep_box = ttk.Checkbutton(add, text=self._tr('gbw_add_keep'), variable=self._keep_var)
        self.keep_box.grid(row=0, column=3, sticky='w', padx=(0, 6))
        self.btn_add = ttk.Button(add, text=self._tr('gbw_add'), command=self.add_entry)
        self.btn_add.grid(row=0, column=4, sticky='e')
        self._text_var.trace_add('write', lambda *_a: self._text_changed())
        self.text_entry.bind('<Return>', lambda _e=None: self.add_entry())
        # the window
        low = ttk.Frame(page)
        low.grid(row=5, column=0, sticky='we', pady=(8, 0))
        self.btn_refresh = ttk.Button(low, text=self._tr('gbw_refresh'), command=self.refresh)
        self.btn_refresh.grid(row=0, column=0, sticky='w')
        low.columnconfigure(1, weight=1)
        ttk.Button(low, text=self._tr('close'), command=self.close).grid(row=0, column=2, sticky='e')
        page.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(240, e.width - 24))
                                            for lbl in (self._head, self._msg)])
        self._text_changed()

    # ------------------------------------------------------------------ state
    def busy(self) -> bool:
        return self._pending > 0

    def selected_ids(self) -> list:
        return [int(i) for i in self.tree.selection()]

    def _text_max(self) -> int:
        try:
            return int((self._result or {}).get('text_max') or gm.TEXT_MAX)
        except (TypeError, ValueError):
            return gm.TEXT_MAX

    def _pin_max(self) -> int:
        try:
            return int((self._result or {}).get('pin_max') or PIN_MAX)
        except (TypeError, ValueError):
            return PIN_MAX

    def _text_changed(self):
        text = self._text_var.get()
        if len(text) > self._text_max():                    # never more than the core takes (no trace inside)
            text = text[:self._text_max()]
            self._text_var.set(text)
        self._count.configure(text=f'{len(text)}/{self._text_max()}')
        self._update_buttons()

    def _update_buttons(self):
        idle = self._allowed and not self.busy()
        ids = self.selected_ids() if idle else []
        kept = gm.kept_of(self._rows, ids)
        can_add = idle and bool(self._call_var.get()) and bool(self._text_var.get().strip()) and \
            (self._result or {}).get('available') is True
        for btn, on in ((self.btn_delete, bool(ids)), (self.btn_call, bool(ids)), (self.btn_pin, kept < len(ids)),
                        (self.btn_unpin, kept > 0), (self.btn_refresh, idle), (self.btn_add, can_add)):
            try:
                btn.state(['!disabled'] if on else ['disabled'])
            except tk.TclError:
                pass

    def _failed(self, error):
        show_state(self._msg, 'down', self._tr('gbw_error').format(gm.clean(error) or '-'))
        self._update_buttons()

    def _start(self, send):
        """ count a question as out BEFORE sending (a local core may answer at once); a refused one (0) shows the
            reason """
        self._pending += 1
        self._update_buttons()
        if send():
            return True
        self._pending = max(0, self._pending - 1)
        self._failed('no connection to the core')
        return False

    def _came(self) -> bool:
        """ an answer came: False when the window is gone """
        self._pending = max(0, self._pending - 1)
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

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
        if not self._came():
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
        keep_sel = set(self.tree.selection())
        self._rows = list(rows)
        self.tree.delete(*self.tree.get_children())
        for nr, when, call, text, kept in self._rows:
            self.tree.insert('', tk.END, iid=str(nr), values=(KEPT_MARK if kept else '', nr, when, call, text))
        self.tree.selection_set([i for i in keep_sel if self.tree.exists(i)])
        res = self._result or {}
        head = [self._tr('gbw_count').format(int(res.get('total') or 0), int(res.get('keep') or 0)),
                self._tr('gbw_pinned').format(int(res.get('pinned') or 0), self._pin_max())]
        if res.get('on') is not True:
            head.append(self._tr('gbw_off'))
        self._head.configure(text='  '.join(head))
        calls = gm.own_calls(res)
        self.call_box.configure(values=calls)
        if self._call_var.get() not in calls:
            self._call_var.set(calls[0] if calls else '')
        if res.get('available') is False:
            show_state(self._msg, 'off', self._tr('gbw_no_db'))
        elif self._note is not None:
            show_state(self._msg, *self._note)
        elif not calls:
            show_state(self._msg, 'off', self._tr('gbw_no_calls'))
        elif not self._rows:
            show_state(self._msg, 'off', self._tr('gbw_empty'))
        else:
            self._msg.configure(text='')
        self._note = None
        self._text_changed()

    # ------------------------------------------------------------------ delete
    def delete_selected(self):
        ids = self.selected_ids()
        if not ids or not self._allowed or self.busy():
            return
        text = self._tr('gbw_ask_delete').format(len(ids))
        kept = gm.kept_of(self._rows, ids)
        if kept:
            text += '\n' + self._tr('gbw_ask_kept').format(kept)
        if self._ask_yes(text):
            self._delete(ids)

    def delete_call(self):
        sel = self.selected_ids()
        if not sel or not self._allowed or self.busy():
            return
        call = next((r[2] for r in self._rows if r[0] == sel[0]), '')
        ids = gm.ids_of_call(self._rows, call)
        if not ids:
            return
        text = self._tr('gbw_ask_call').format(len(ids), call)
        kept = gm.kept_of(self._rows, ids)
        if kept:
            text += '\n' + self._tr('gbw_ask_kept').format(kept)
        if self._ask_yes(text):
            self._delete(ids)

    def _ask_yes(self, text) -> bool:
        return bool(messagebox.askyesno(self._tr('gbw_title'), text, parent=self))

    def _delete(self, ids):
        self._start(lambda: self._link.delete(self._deleted, ids))

    def _deleted(self, ok, error='', result=None):
        if not self._came():
            return
        if not ok:
            self._failed(error)
            return
        done = (result or {}).get('deleted') or [] if isinstance(result, dict) else []
        self._note = ('up', self._tr('gbw_deleted').format(len(done)))
        self.refresh()

    # ------------------------------------------------------------------ keep for good
    def pin_selected(self, on: bool):
        ids = [r[0] for r in self._rows if r[0] in set(self.selected_ids()) and r[4] != bool(on)]
        if not ids or not self._allowed or self.busy():
            return
        if on and int((self._result or {}).get('pinned') or 0) + len(ids) > self._pin_max():
            self._full()
            return
        self._start(lambda: self._link.pin(lambda ok, error='', result=None: self._pinned(on, ok, error, result),
                                           ids, on))

    def _full(self):
        show_state(self._msg, 'down', self._tr('gbw_pin_full').format(self._pin_max()))
        self._update_buttons()

    def _pinned(self, on, ok, error='', result=None):
        if not self._came():
            return
        if not ok or not isinstance(result, dict):
            self._failed(error)
            return
        if result.get('full'):
            self._note = ('down', self._tr('gbw_pin_full').format(self._pin_max()))
        else:
            key = 'gbw_pinned_done' if on else 'gbw_unpinned_done'
            self._note = ('up', self._tr(key).format(len(result.get('done') or [])))
        self.refresh()

    # ------------------------------------------------------------------ add
    def add_entry(self):
        call, text = self._call_var.get(), self._text_var.get().strip()
        if not self._allowed or self.busy() or not call:
            return
        if not text or len(text) > self._text_max():
            show_state(self._msg, 'down', self._tr('gbw_bad_text').format(self._text_max()))
            return
        keep = bool(self._keep_var.get())
        if keep and int((self._result or {}).get('pinned') or 0) >= self._pin_max():
            self._full()
            return
        self._start(lambda: self._link.add(self._added, call, text, keep))

    def _added(self, ok, error='', result=None):
        if not self._came():
            return
        if not ok or not isinstance(result, dict):
            self._failed(error)
            return
        reason = str(result.get('reason') or '')
        if result.get('nr'):
            self._text_var.set('')
            self._keep_var.set(False)
            self._note = ('up', self._tr('gbw_added').format(int(result['nr'])))
            self.refresh()
        elif reason == 'full':
            self._full()
        elif reason == 'call':
            show_state(self._msg, 'down', self._tr('gbw_bad_call'))
        elif reason == 'text':
            show_state(self._msg, 'down', self._tr('gbw_bad_text').format(self._text_max()))
        else:
            self._failed(reason or error)
        self._update_buttons()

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
