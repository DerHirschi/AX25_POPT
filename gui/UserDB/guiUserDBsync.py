"""
Window "User DB sync" for one partner (PRIO 92, plan USERDB>KOORDINATION-169), from the QSO window's right-click
menu: link and key state, fetch / full fetch / offer, the preview of a fetch or an offer in a table of PAGE rows
(no scroll bar: paging), rows chosen by click, apply / discard. Logic in gui/UserDB/userdb_sync_model.py (Tk-free);
the core only over the facade udbsync.* (core_query / core_call_result of the main window).

A new key (udbsync.key_new) is shown ONCE in a dialog to be handed to the partner's sysop outside the radio; it is
never logged and not kept after the dialog closes. Making or setting a key when one is there asks first.

    open_sync_window(root_win, call)    opens the window, or brings the open one to this partner
    open_sync_window(root_win)          the partner list (L1-L5): all partners, on/off, rank cap, clear key,
                                        remove, register, open one - also without a QSO
"""
import tkinter as tk
from tkinter import ttk, messagebox

from gui.UserDB.userdb_sync_model import (SyncModel, PAGE, COLUMNS, POLL_S, PartnerListModel, LIST_PAGE,
                                          LIST_COLUMNS, CAPS, key_state)
from gui.guiToplevelBase import PoPTToplevel
from gui.guiMain.ui_access import core_query, core_call_result, core_call_reveal, remote

MANAGER_ATTR = 'userdb_sync_win'
SIZE = (980, 600)               # fits 1280x720 (tests/test_userdb_sync_window); R83-2: +10 % fonts
LIST_WIDTH = {'call': 100, 'on': 50, 'cap': 50, 'key': 120, 'link': 60, 'state': 120, 'fetch': 115,
              'offer': 115, 'reviews': 70}
COL_WIDTH = {'sel': 34, 'call': 100, 'field': 110, 'value': 220, 'old': 200, 'src': 60, 'action': 120}


def facade_port(owner):
    """ the model's port (query, call) over the main window's facade access - a plain pass-through: the udbsync.*
        names are the model's """
    from types import SimpleNamespace
    # R83-1 B8 (KOORDINATION>CORE-353 3): key_new from a remote GUI with reveal (admin fern = lokal, 31.12.) -
    # locally core_call_reveal is the plain call; remote() for the window's warning
    return SimpleNamespace(query=lambda name, **args: core_query(owner, name, **args),
                           call=lambda name, done, **args: core_call_result(owner, name, done, **args),
                           call_reveal=lambda name, done, **args: core_call_reveal(owner, name, done, **args),
                           remote=lambda: remote(owner))


class UserDBSyncWindow(PoPTToplevel):
    def __init__(self, root_win, call: str, port=None):
        super().__init__(root_win, size=SIZE, manager_attr=MANAGER_ATTR)
        self._model = None
        self._poll_job = None
        self._key_dialog = None
        self._port = port if port is not None else facade_port(root_win)
        tr = self._getTabStr
        self._list = None
        # R83-2 D3: long refusal texts wrap instead of widening the window
        self._status = ttk.Label(self, anchor='w', justify='left', wraplength=SIZE[0] - 30)
        self._status.pack(side='bottom', fill='x', padx=10, pady=(0, 8))
        self._pv = pv = ttk.Frame(self)             # one partner (navigation, no tab bar: Koordination 25.12.)
        self._lv = ttk.Frame(self)                  # the partner list

        top = ttk.Frame(pv)
        top.pack(fill='x', padx=10, pady=(8, 4))
        self._head = ttk.Label(top, anchor='w', justify='left', wraplength=SIZE[0] - 30)
        self._head.pack(fill='x')
        buttons = ttk.Frame(pv)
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

        mid = ttk.Frame(pv)
        mid.pack(fill='x', padx=10, pady=(6, 2))
        ttk.Label(mid, text=tr('sync_win_review')).pack(side='left')
        self._review_var = tk.StringVar(self)
        self._review_box = ttk.Combobox(mid, textvariable=self._review_var, state='readonly', width=24)
        self._review_box.pack(side='left', padx=6)
        self._review_box.bind('<<ComboboxSelected>>', self._on_review)
        self._back = ttk.Button(mid, text=tr('sync_win_back'), command=self.show_list)   # navigation, no tab bar
        self._back.pack(side='right')
        self._summary = ttk.Label(mid, anchor='w', width=1)          # shrinks: never widens the window
        self._summary.pack(side='left', fill='x', expand=True, padx=6)

        cols = ('sel',) + COLUMNS
        self._tree = ttk.Treeview(pv, columns=cols, show='headings', height=PAGE, selectmode='none')
        for col in cols:
            self._tree.heading(col, text=tr(f'sync_win_col_{col}') if col != 'sel' else '✓')
            self._tree.column(col, width=COL_WIDTH[col], stretch=col in ('value', 'old'),
                              anchor='center' if col == 'sel' else 'w')
        self._tree.tag_configure('grey', foreground='gray55')
        self._tree.pack(fill='both', expand=True, padx=10, pady=2)
        self._tree.bind('<Button-1>', self._on_click)

        bottom = ttk.Frame(pv)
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
        self._build_list(self._lv)
        if call:
            self.set_call(call)
        else:
            self.show_list()

    # ------------------------------------------------------------------ partner list (L1-L5)
    def _build_list(self, lv):
        tr = self._getTabStr
        ttk.Label(lv, text=tr('sync_win_partners'), anchor='w').pack(fill='x', padx=10, pady=(8, 2))
        self._keys_note = ttk.Label(lv, text=tr('sync_win_keys_broken'), foreground='red3', anchor='w',
                                    wraplength=SIZE[0] - 30)
        self._ltree = ttk.Treeview(lv, columns=LIST_COLUMNS, show='headings', height=LIST_PAGE, selectmode='browse')
        for col in LIST_COLUMNS:
            self._ltree.heading(col, text=tr(f'sync_win_lcol_{col}'))
            self._ltree.column(col, width=LIST_WIDTH[col], stretch=col == 'state', anchor='w')
        self._ltree.tag_configure('missing', foreground='red3')
        self._ltree.pack(fill='both', expand=True, padx=10, pady=2)
        self._ltree.bind('<<TreeviewSelect>>', self._on_list_select)
        self._ltree.bind('<Double-1>', lambda _e: self._open_chosen())
        nav = ttk.Frame(lv)
        nav.pack(fill='x', padx=10, pady=2)
        self._lprev = ttk.Button(nav, text='◀', width=3, command=lambda: self._ldo(self._list.prev_page))
        self._lprev.pack(side='left')
        self._lpage = ttk.Label(nav, width=22, anchor='center')
        self._lpage.pack(side='left', padx=4)
        self._lnext = ttk.Button(nav, text='▶', width=3, command=lambda: self._ldo(self._list.next_page))
        self._lnext.pack(side='left')
        row = ttk.Frame(lv)
        row.pack(fill='x', padx=10, pady=(4, 2))
        self._lbtn = {}
        for name, key, fnc in (('open', 'sync_win_open', self._open_chosen),
                               ('toggle', 'sync_win_toggle', lambda: self._ldo(self._list.toggle)),
                               ('cap', 'sync_win_cap_set', self._set_cap),
                               ('key_clear', 'sync_win_key_clear', self._ask_key_clear),
                               ('remove', 'sync_win_remove', self._ask_remove)):
            btn = ttk.Button(row, text=tr(key), command=fnc)
            btn.pack(side='left', padx=(0, 6))
            self._lbtn[name] = btn
            if name == 'cap':
                self._cap_var = tk.StringVar(self, value=CAPS[0])
                self._cap_box = ttk.Combobox(row, textvariable=self._cap_var, values=CAPS, state='readonly', width=3)
                self._cap_box.pack(side='left', padx=(0, 10), before=btn)
        self._direct_var = tk.BooleanVar(self, value=False)
        self._direct_box = ttk.Checkbutton(row, text=tr('sync_win_mail_direct'), variable=self._direct_var,
                                           command=self._ask_mail_direct)
        self._direct_box.pack(side='left', padx=(6, 0))
        new = ttk.Frame(lv)
        new.pack(fill='x', padx=10, pady=(4, 2))
        ttk.Label(new, text=tr('sync_win_new_call')).pack(side='left')
        self._new_var = tk.StringVar(self)
        self._new_entry = ttk.Entry(new, textvariable=self._new_var, width=12)
        self._new_entry.pack(side='left', padx=6)
        self._lbtn['new'] = ttk.Button(new, text=tr('sync_win_register'), command=self._ask_new)
        self._lbtn['new'].pack(side='left')
        # PRIO 122 S1: the UDB GET switch (was in the frame "Web" of the BBS settings), only over Telnet / AXIP
        self._udb_get_var = tk.BooleanVar(self, value=False)
        self._udb_get_box = ttk.Checkbutton(lv, text=tr('sync_win_udb_get'), variable=self._udb_get_var,
                                            command=lambda: self._ldo(
                                                lambda: self._list.set_udb_get(self._udb_get_var.get())))
        self._udb_get_box.pack(anchor='w', padx=10, pady=(2, 4))
        # PRIO 122 S2: the own AXIP address for the partners (opt-in, field A); empty + publish = taken back
        self._axip_label = ttk.Label(lv, text=tr('sync_win_axip'), wraplength=SIZE[0] - 40, justify='left')
        self._axip_label.pack(anchor='w', padx=10)          # a line of its own: long in ru/pl/pt (fit, 920 px)
        axip = ttk.Frame(lv)
        axip.pack(fill='x', padx=10, pady=(0, 4))
        self._axip_var = tk.StringVar(self)
        self._axip_entry = ttk.Entry(axip, textvariable=self._axip_var, width=26)
        self._axip_entry.pack(side='left', padx=(0, 6))
        self._axip_btn = ttk.Button(axip, text=tr('sync_win_axip_set'),
                                    command=lambda: self._ldo(lambda: self._list.set_axip(self._axip_var.get())))
        self._axip_btn.pack(side='left')

    def show_list(self):
        """ the partner list (the partner view's model goes: no polling behind the list) """
        self._stop_poll()
        self._model = None
        self._pv.pack_forget()
        self._lv.pack(fill='both', expand=True)
        self.title(self._getTabStr('sync_win_list_title'))
        if self._list is None:
            self._list = PartnerListModel(self._port, self._getTabStr)
            self._list.on_change = self._on_list_answer
        self._ldo(self._list.refresh)

    def _ldo(self, fnc):
        if self._list is None:
            return
        fnc()
        self._show_list()

    def _on_list_answer(self):
        if self._list is not None and self._model is None and self.winfo_exists():
            self._show_list()

    def _show_list(self):
        m = self._list
        if m.keys_broken:
            self._keys_note.pack(fill='x', padx=10, before=self._ltree)
        else:
            self._keys_note.pack_forget()
        self._ltree.delete(*self._ltree.get_children())
        for call, cells in m.page():
            row = next((p for p in m.partners if p['call'] == call), {})
            self._ltree.insert('', 'end', iid=call, values=cells,
                               tags=('missing',) if key_state(row) == 'missing' else ())
        if m.chosen and self._ltree.exists(m.chosen):
            self._ltree.selection_set(m.chosen)
        acts = m.actions()
        for name, btn in self._lbtn.items():
            btn.configure(state='normal' if acts[name] else 'disabled')
        self._cap_box.configure(state='readonly' if acts['cap'] else 'disabled')
        if m.row():
            self._cap_var.set(str(m.row().get('cap') or CAPS[0]))
        self._direct_var.set(m.mail_direct())
        self._direct_box.configure(state='normal' if acts['mail_direct'] else 'disabled')
        self._lpage.configure(text=m.page_text())
        self._udb_get_var.set(bool(m.udb_get))
        if self.focus_get() is not self._axip_entry:
            self._axip_var.set(m.axip)
        self._axip_btn.configure(state='normal' if m.own_call and not m._jobs else 'disabled')
        self._udb_get_box.configure(state='normal' if m.udb_get is not None and not m._jobs else 'disabled')
        self._lprev.configure(state='normal' if m.can_prev() else 'disabled')
        self._lnext.configure(state='normal' if m.can_next() else 'disabled')
        self._status.configure(text=m.message, foreground='' if m.message_ok else 'red3')

    def _on_list_select(self, _event=None):
        sel = self._ltree.selection()
        if self._list is not None and sel and sel[0] != self._list.chosen:
            self._ldo(lambda: self._list.choose(sel[0]))

    def _open_chosen(self):
        if self._list is not None and self._list.row():
            self.set_call(self._list.chosen)

    def _set_cap(self):
        cap = self._cap_var.get()
        self._ldo(lambda: self._list.set_cap(cap))

    def _unsigned_q(self, call: str) -> str:
        return self._getTabStr('sync_win_unsigned_q').format(call)

    def _ask_key_clear(self):
        call = self._list.chosen
        if messagebox.askyesno(self._getTabStr('sync_win_key_clear'), self._unsigned_q(call), default='no',
                               parent=self):
            self._ldo(self._list.key_clear)

    def _ask_mail_direct(self):
        """ PRIO 122 S4: switching on is asked first; off at once """
        on = bool(self._direct_var.get())
        if on and not messagebox.askyesno(self._getTabStr('sync_win_mail_direct'),
                                          self._getTabStr('sync_win_mail_direct_q').format(self._list.chosen),
                                          default='no', parent=self):
            self._direct_var.set(False)
            return
        self._ldo(lambda: self._list.set_mail_direct(on))

    def _ask_remove(self):
        call = self._list.chosen
        text = self._getTabStr('sync_win_remove_q').format(call)      # B3: refused afterwards, no unsigned data
        if messagebox.askyesno(self._getTabStr('sync_win_remove'), text, default='no', parent=self):
            self._ldo(self._list.remove)

    def _ask_new(self):
        call = self._new_var.get().strip().upper()
        if not call:
            return
        text = self._getTabStr('sync_win_register_q').format(call) + '\n\n' + self._unsigned_q(call)
        if messagebox.askyesno(self._getTabStr('sync_win_register'), text, default='no', parent=self):
            self._new_var.set('')
            self._ldo(lambda: self._list.register(call))

    # ------------------------------------------------------------------ model <-> widgets
    def set_call(self, call: str):
        self._stop_poll()
        self._lv.pack_forget()
        self._pv.pack(fill='both', expand=True)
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

    def _stop_poll(self):
        if self._poll_job is not None:
            try:
                self.after_cancel(self._poll_job)
            except tk.TclError:
                pass                # the window is gone: nothing left to cancel
            self._poll_job = None

    def _poll(self):
        self._poll_job = None
        self._do(self._model.refresh)

    # ------------------------------------------------------------------ actions with a question first
    def _ask_register(self):
        call = self._model.call
        text = self._getTabStr('sync_win_register_q').format(call) + '\n\n' + self._unsigned_q(call)
        if messagebox.askyesno(self._getTabStr('sync_win_register'), text, default='no', parent=self):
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

    def _remote_ok(self) -> bool:
        """ R83-1 B8: a remote GUI - the new key comes over the network once; the user is warned first (the core
            audits the reveal, without the key) """
        is_remote = getattr(self._port, 'remote', None)
        if not callable(is_remote) or not is_remote():
            return True
        return messagebox.askyesno(self._getTabStr('sync_win_key_new'), self._getTabStr('sync_win_key_remote_q'),
                                   icon='warning', parent=self)

    def _key_new(self):
        if self._replace_ok() and self._remote_ok():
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
        # exportselection off (R65 GUI-2, bug hunt 155): a selected key does not go into the X selection (middle-click
        # paste); only an explicit copy (Ctrl+C, menu) puts it on the clipboard
        entry = ttk.Entry(dlg, textvariable=var, width=70, exportselection=False)
        entry.pack(padx=12, pady=4)
        row = ttk.Frame(dlg)
        row.pack(pady=(6, 10))
        dlg.protocol('WM_DELETE_WINDOW', lambda: (var.set(''), self._close_key_dialog()))
        dlg.bind('<Escape>', lambda _e: (var.set(''), self._close_key_dialog()))   # bug hunt 155: Esc closes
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
        dlg.bind('<Return>', lambda _e: close())          # bug hunt 155: Enter closes the shown key
        dlg.bind('<KP_Enter>', lambda _e: close())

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
        self._stop_poll()
        self._close_key_dialog()
        self._model = None
        self._list = None
        super().destroy_win()


def open_sync_window(root_win, call=None, port=None):
    """ the sync window for this partner, or its partner list without a call (menu Tools): the open one is
        brought to it, else a new one. The window """
    manager = getattr(root_win, 'toplevel_manager', None)
    win = getattr(manager, MANAGER_ATTR, None) if manager is not None else None
    if win is not None:
        try:
            if win.winfo_exists():
                if call:
                    win.set_call(call)
                else:
                    win.show_list()
                win.lift()
                return win
        except tk.TclError:
            pass                        # destroyed meanwhile: a new window
    return UserDBSyncWindow(root_win, call, port=port)
