"""
Window "User DB sync" for one partner (PRIO 92, plan USERDB>KOORDINATION-169), from the QSO window's right-click
menu: link and key state, fetch / full fetch / offer, the preview of a fetch or an offer in a table of PAGE rows
(no scroll bar: paging), rows chosen by click, apply / discard. Logic in gui/UserDB/userdb_sync_model.py (Tk-free);
the core only over the facade udbsync.* (core_query / core_call_result of the main window).

A new key (udbsync.key_new) is shown ONCE in a dialog to be handed to the partner's sysop outside the radio; it is
never logged and not kept after the dialog closes. Making or setting a key when one is there asks first.

    open_sync_window(root_win, call)    opens the window, or brings the open one to this partner
"""
import tkinter as tk
from tkinter import ttk, messagebox

from gui.UserDB.userdb_sync_model import SyncModel, PAGE, COLUMNS, POLL_S
from gui.guiToplevelBase import PoPTToplevel
from gui.guiMain.ui_access import core_query, core_call_result

MANAGER_ATTR = 'userdb_sync_win'
SIZE = (920, 560)               # fits 1280x720 (tests/test_userdb_sync_window)
COL_WIDTH = {'sel': 34, 'call': 100, 'field': 110, 'value': 220, 'old': 200, 'src': 60, 'action': 120}


def facade_port(owner):
    """ the model's port (query, call) over the main window's facade access - a plain pass-through: the udbsync.*
        names are the model's """
    from types import SimpleNamespace
    return SimpleNamespace(query=lambda name, **args: core_query(owner, name, **args),
                           call=lambda name, done, **args: core_call_result(owner, name, done, **args))


class UserDBSyncWindow(PoPTToplevel):
    def __init__(self, root_win, call: str, port=None):
        super().__init__(root_win, size=SIZE, manager_attr=MANAGER_ATTR)
        self._model = None
        self._poll_job = None
        self._key_dialog = None
        self._port = port if port is not None else facade_port(root_win)
        tr = self._getTabStr

        top = ttk.Frame(self)
        top.pack(fill='x', padx=10, pady=(8, 4))
        self._head = ttk.Label(top, anchor='w', justify='left', wraplength=SIZE[0] - 30)
        self._head.pack(fill='x')
        buttons = ttk.Frame(self)
        buttons.pack(fill='x', padx=10, pady=2)
        self._btn = {}
        for name, key, fnc in (('register', 'sync_win_register', self._ask_register),
                               ('fetch', 'sync_win_fetch', lambda: self._model.fetch()),
                               ('full', 'sync_win_fetch_full', lambda: self._model.fetch(full=True)),
                               ('offer', 'sync_win_offer', lambda: self._model.offer()),
                               ('offer_full', 'sync_win_offer_full', lambda: self._model.offer(full=True)),
                               ('key_new', 'sync_win_key_new', self._key_new),
                               ('key_set', 'sync_win_key_set', self._key_set)):
            btn = ttk.Button(buttons, text=tr(key), command=lambda f=fnc: self._do(f))
            btn.pack(side='left', padx=(0, 6))
            self._btn[name] = btn

        mid = ttk.Frame(self)
        mid.pack(fill='x', padx=10, pady=(6, 2))
        ttk.Label(mid, text=tr('sync_win_review')).pack(side='left')
        self._review_var = tk.StringVar(self)
        self._review_box = ttk.Combobox(mid, textvariable=self._review_var, state='readonly', width=24)
        self._review_box.pack(side='left', padx=6)
        self._review_box.bind('<<ComboboxSelected>>', self._on_review)
        self._summary = ttk.Label(mid, anchor='w')
        self._summary.pack(side='left', fill='x', expand=True, padx=6)

        cols = ('sel',) + COLUMNS
        self._tree = ttk.Treeview(self, columns=cols, show='headings', height=PAGE, selectmode='none')
        for col in cols:
            self._tree.heading(col, text=tr(f'sync_win_col_{col}') if col != 'sel' else '✓')
            self._tree.column(col, width=COL_WIDTH[col], stretch=col in ('value', 'old'),
                              anchor='center' if col == 'sel' else 'w')
        self._tree.tag_configure('grey', foreground='gray55')
        self._tree.pack(fill='both', expand=True, padx=10, pady=2)
        self._tree.bind('<Button-1>', self._on_click)

        bottom = ttk.Frame(self)
        bottom.pack(fill='x', padx=10, pady=(2, 4))
        self._prev = ttk.Button(bottom, text='◀', width=3, command=lambda: self._do(self._model.prev_page))
        self._prev.pack(side='left')
        self._page = ttk.Label(bottom, width=22, anchor='center')
        self._page.pack(side='left', padx=4)
        self._next = ttk.Button(bottom, text='▶', width=3, command=lambda: self._do(self._model.next_page))
        self._next.pack(side='left')
        ttk.Button(bottom, text=tr('sync_win_all'),
                   command=lambda: self._do(lambda: self._model.select_page(True))).pack(side='left', padx=(12, 4))
        ttk.Button(bottom, text=tr('sync_win_none'),
                   command=lambda: self._do(lambda: self._model.select_page(False))).pack(side='left')
        self._btn['discard'] = ttk.Button(bottom, text=tr('sync_win_discard'),
                                          command=lambda: self._do(self._discard))
        self._btn['discard'].pack(side='right')
        self._btn['apply'] = ttk.Button(bottom, text=tr('sync_win_apply'), command=lambda: self._do(self._apply))
        self._btn['apply'].pack(side='right', padx=6)
        self._status = ttk.Label(self, anchor='w')
        self._status.pack(fill='x', padx=10, pady=(0, 8))
        self.set_call(call)

    # ------------------------------------------------------------------ model <-> widgets
    def set_call(self, call: str):
        self._model = SyncModel(self._port, call, self._getTabStr)
        self._model.on_change = self._on_answer
        self.title(self._getTabStr('sync_win_title').format(self._model.call))
        self._do(self._model.refresh)

    def _do(self, fnc):
        if self._model is None:
            return
        fnc()
        self._show()
        self._plan_poll()

    def _on_answer(self):
        """ a command answered (Tk thread, job_done): draw again, poll if a fetch runs now """
        if self._model is not None and self.winfo_exists():
            self._show()
            self._plan_poll()

    def _show(self):
        m = self._model
        self._head.configure(text=m.header())
        acts = m.actions()
        for name, btn in self._btn.items():
            act = {'full': 'fetch', 'offer_full': 'offer'}.get(name, name)
            btn.configure(state='normal' if acts[act] else 'disabled')
        if acts['register']:
            self._btn['register'].pack(side='left', padx=(0, 6), before=self._btn['fetch'])
        else:
            self._btn['register'].pack_forget()
        labels = [self._review_label(r) for r in m.reviews]
        self._review_box.configure(values=labels, state='readonly' if labels else 'disabled')
        current = next((self._review_label(r) for r in m.reviews if r.get('id') == m.review_id), '')
        self._review_var.set(current)
        self._summary.configure(text=m.summary_text())
        self._tree.delete(*self._tree.get_children())
        for index, cells, selectable in m.rows:
            mark = ('☑' if index in m.selected else '☐') if selectable else ''
            self._tree.insert('', 'end', iid=str(index), values=[mark] + cells,
                              tags=() if selectable else ('grey',))
        self._page.configure(text=m.page_text())
        self._prev.configure(state='normal' if m.can_prev() else 'disabled')
        self._next.configure(state='normal' if m.can_next() else 'disabled')
        self._status.configure(text=m.message, foreground='' if m.message_ok else 'red3')

    def _review_label(self, rev: dict) -> str:
        kind = self._getTabStr('sync_win_kind_' + str(rev.get('kind') or 'fetch'))
        return f"#{int(rev.get('id') or 0)} {kind} ({int(rev.get('n') or 0)})"

    def _on_review(self, _event=None):
        text = self._review_var.get()
        rev = next((r for r in self._model.reviews if self._review_label(r) == text), None)
        if rev is not None:
            self._do(lambda: self._model.show_review(rev['id']))

    def _on_click(self, event):
        iid = self._tree.identify_row(event.y)
        if iid:
            self._do(lambda: self._model.toggle(int(iid)))
        return 'break'

    # ------------------------------------------------------------------ polling while a fetch runs
    def _plan_poll(self):
        if self._poll_job is not None or self._model is None or not self._model.should_poll():
            return
        self._poll_job = self.after(int(POLL_S * 1000), self._poll)

    def _poll(self):
        self._poll_job = None
        self._do(self._model.refresh)

    # ------------------------------------------------------------------ actions with a question first
    def _ask_register(self):
        if messagebox.askyesno(self._getTabStr('sync_win_register'),
                               self._getTabStr('sync_win_register_q').format(self._model.call), parent=self):
            self._model.register()

    def _apply(self):
        n = len(self._model.selected)
        if messagebox.askyesno(self._getTabStr('sync_win_apply'),
                               self._getTabStr('sync_win_apply_q').format(n, self._model.call), parent=self):
            self._model.apply()

    def _discard(self):
        if messagebox.askyesno(self._getTabStr('sync_win_discard'), self._getTabStr('sync_win_discard_q'),
                               parent=self):
            self._model.discard()

    def _replace_ok(self) -> bool:
        if not self._model.needs_key_confirm():
            return True
        return messagebox.askyesno(self._getTabStr('sync_win_key_new'), self._getTabStr('sync_win_key_replace_q'),
                                   parent=self)

    def _key_new(self):
        if self._replace_ok():
            self._model.key_new(self._show_key)

    def _key_set(self):
        if self._replace_ok():
            self._key_entry_dialog()

    def _close_key_dialog(self):
        dlg, self._key_dialog = self._key_dialog, None
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass                    # already gone with its parent

    def _key_box(self, title_key: str, text_key: str):
        self._close_key_dialog()
        dlg = tk.Toplevel(self)
        dlg.title(self._getTabStr(title_key))
        dlg.transient(self)
        dlg.resizable(False, False)
        ttk.Label(dlg, text=self._getTabStr(text_key), wraplength=520, justify='left').pack(padx=12, pady=(10, 6),
                                                                                           anchor='w')
        var = tk.StringVar(dlg)
        entry = ttk.Entry(dlg, textvariable=var, width=70)
        entry.pack(padx=12, pady=4)
        row = ttk.Frame(dlg)
        row.pack(pady=(6, 10))
        dlg.protocol('WM_DELETE_WINDOW', lambda: (var.set(''), self._close_key_dialog()))
        self._key_dialog = dlg
        return dlg, var, entry, row

    def _show_key(self, key: str):
        """ the new key, once: selectable to copy, gone when the dialog closes """
        if not self.winfo_exists():
            return
        dlg, var, entry, row = self._key_box('sync_win_key_new', 'sync_win_key_show')
        var.set(key)
        entry.configure(state='readonly')
        entry.focus_set()
        entry.selection_range(0, 'end')

        def close():
            var.set('')
            self._close_key_dialog()
        ttk.Button(row, text=self._getTabStr('OK'), command=close).pack()

    def _key_entry_dialog(self):
        dlg, var, entry, row = self._key_box('sync_win_key_set', 'sync_win_key_enter')
        entry.configure(show='*')       # typed key not readable over the shoulder (SECURITY>KOORDINATION-345 KANN)
        entry.focus_set()

        def store():
            key = var.get()
            var.set('')
            self._close_key_dialog()
            if key.strip():
                self._do(lambda: self._model.key_set(key))

        def cancel():
            var.set('')
            self._close_key_dialog()
        ttk.Button(row, text=self._getTabStr('sync_win_key_set'), command=store).pack(side='left', padx=4)
        ttk.Button(row, text=self._getTabStr('cancel'), command=cancel).pack(side='left', padx=4)
        entry.bind('<Return>', lambda _e: store())

    # ------------------------------------------------------------------ close
    def destroy_win(self):
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except tk.TclError:
                pass                # the window is gone: nothing left to cancel
            self._poll_job = None
        self._close_key_dialog()
        self._model = None
        super().destroy_win()


def open_sync_window(root_win, call: str, port=None):
    """ the sync window for this partner: the open one is brought to it, else a new one. The window """
    manager = getattr(root_win, 'toplevel_manager', None)
    win = getattr(manager, MANAGER_ATTR, None) if manager is not None else None
    if win is not None:
        try:
            if win.winfo_exists():
                win.set_call(call)
                win.lift()
                return win
        except tk.TclError:
            pass                        # destroyed meanwhile: a new window
    return UserDBSyncWindow(root_win, call, port=port)
