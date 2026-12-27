"""
PRIO 86 E7 (user wish, KOORDINATION>GUI-147): the address book of the message center.
No second data store: the entries are User-DB entries with the marks of DEV-UserDB, reached through the facade
addressbook.* (UserDB/addressbook_ui_port.py, R62b USERDB-80): list and 'mail to' are queries, save / remove are
commands whose job_done refreshes the list (refused: the text, the input stays). List with search and
'favourites only', below it the editor (call, name, @-route, note, favourite); new / apply / remove from the book
(the User-DB entry stays) / mail to.
Groups and distribution lists come in stage 2. No window scroll: the list scrolls in itself.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from UserDB.addressbook_fields import NOTE_MAX, base_call
from gui.bbs_gui.bbs_async_snap import ask_soon
from gui.guiMain import ui_access
from gui.guiToplevelBase import PoPTToplevel

WIN_SIZE = (780, 520)
STAR = '★'
COLUMNS = (('fav', '', 28, 'center'), ('call', 'mc_ab_call', 110, 'w'), ('name', 'mc_ab_name', 150, 'w'),
           ('route', 'mc_ab_route', 220, 'w'), ('note', 'mc_ab_note', 220, 'w'))


def book_values(row: dict) -> tuple:
    return (STAR if row.get('fav') else '', row.get('call', ''), row.get('name', ''), row.get('route', ''),
            row.get('note', ''))


class AddressBookWin(PoPTToplevel):
    def __init__(self, root_win, on_mail_to=None):
        super().__init__(root_win, size=WIN_SIZE, offset=(60, 60), manager_attr='addressbook_win')
        self.title(self._getTabStr('mc_ab_title'))
        self.minsize(640, 420)
        self._on_mail_to = on_mail_to       # callback(address 'CALL@ROUTE'): the center opens the compose window
        self._rows = []
        self._asks = 0                      # PRIO 98 (R71): only the answer of the last list ask is shown
        self._build()
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=(6, 4))
        page.pack(fill=tk.BOTH, expand=True)
        find = ttk.Frame(page)
        find.pack(fill=tk.X)
        ttk.Label(find, text=self._getTabStr('mc_search')).pack(side=tk.LEFT)
        self._query = tk.StringVar(self)
        ent = ttk.Entry(find, textvariable=self._query, width=24)
        ent.pack(side=tk.LEFT, padx=(4, 8))
        self._query.trace_add('write', lambda *_a: self.refresh())
        self._fav_only = tk.BooleanVar(self, False)
        ttk.Checkbutton(find, text=self._getTabStr('mc_ab_fav_only'), variable=self._fav_only,
                        command=self.refresh).pack(side=tk.LEFT)

        form = ttk.Frame(page)
        form.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        self._vars = {k: tk.StringVar(self) for k in ('call', 'name', 'route', 'note')}
        self._fav = tk.BooleanVar(self, False)
        # R49 fit: smaller fixed widths that grow with the window (11/15/22 cut the row at the minimum size)
        for col, (key, label, width) in enumerate((('call', 'mc_ab_call', 8), ('name', 'mc_ab_name', 10),
                                                  ('route', 'mc_ab_route', 14))):
            ttk.Label(form, text=self._getTabStr(label)).grid(row=0, column=col * 2, sticky='w', padx=(0, 4))
            ttk.Entry(form, textvariable=self._vars[key], width=width).grid(row=0, column=col * 2 + 1, sticky='we',
                                                                            padx=(0, 8))
        ttk.Label(form, text=self._getTabStr('mc_ab_note')).grid(row=1, column=0, sticky='w', pady=(4, 0))
        ttk.Entry(form, textvariable=self._vars['note']).grid(row=1, column=1, columnspan=3, sticky='we',
                                                              padx=(0, 8), pady=(4, 0))
        ttk.Checkbutton(form, text=self._getTabStr('mc_ab_fav'), variable=self._fav).grid(row=1, column=4,
                                                                                         columnspan=2, sticky='w',
                                                                                         pady=(4, 0))
        for column, weight in ((1, 2), (3, 3), (5, 4)):
            form.columnconfigure(column, weight=weight)
        btns = ttk.Frame(form)
        btns.grid(row=2, column=0, columnspan=6, sticky='we', pady=(6, 0))
        self._btn = {}
        for key, cmd in (('mc_ab_new', self._new), ('mc_ab_save', self._save), ('mc_ab_remove', self._remove),
                         ('mc_ab_mail_to', self._mail_to)):
            self._btn[key] = ttk.Button(btns, text=self._getTabStr(key), command=cmd)
            self._btn[key].pack(side=tk.LEFT, padx=(0, 4))
        self._state = ttk.Label(btns, anchor='e')
        self._state.pack(side=tk.RIGHT, fill=tk.X, expand=True)

        box = ttk.Frame(page)
        box.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._tree = ttk.Treeview(box, columns=[c[0] for c in COLUMNS], show='headings', selectmode='browse',
                                  height=8)
        for col, key, width, anchor in COLUMNS:
            self._tree.heading(col, text=self._getTabStr(key) if key else STAR)
            self._tree.column(col, width=width, anchor=anchor, stretch=col in ('route', 'note'), minwidth=20)
        sb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind('<<TreeviewSelect>>', self._selected)
        self._tree.bind('<Double-1>', lambda _e: self._mail_to())
        self._update_buttons()

    # ------------------------------------------------------------------ data
    def _alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def refresh(self, keep: str = ''):
        """ PRIO 98 (R71): the list over query_async (ask_soon), filled when it came; a newer ask (typing in the
            search) makes an older answer stale. A refusal keeps the table as it is """
        self._asks += 1
        n = self._asks

        def came(ok, _error, rows=None):
            if n == self._asks and ok and self._alive():
                self._fill(rows or [], keep or self.selected_call())
        ask_soon(self._root_win, 'addressbook.list', came, query=self._query.get().strip()[:12],
                 fav_only=bool(self._fav_only.get()), limit=500)

    def _fill(self, rows, keep: str):
        self._rows = rows
        self._tree.delete(*self._tree.get_children())
        for row in rows:
            if row.get('call') and not self._tree.exists(row['call']):
                self._tree.insert('', 'end', iid=row['call'], values=book_values(row))
        if keep and self._tree.exists(keep):
            self._tree.selection_set(keep)
            self._tree.see(keep)
        self._update_buttons()

    def selected_call(self) -> str:
        sel = self._tree.selection() if hasattr(self, '_tree') else ()
        return sel[0] if sel else ''

    def _selected(self, _event=None):
        call = self.selected_call()
        row = next((r for r in self._rows if r.get('call') == call), None)
        if row is not None:
            for key in self._vars:
                self._vars[key].set(row.get(key, '') or '')
            self._fav.set(bool(row.get('fav')))
        self._update_buttons()

    def _update_buttons(self):
        has = bool(self.selected_call())
        for key in ('mc_ab_remove', 'mc_ab_mail_to'):
            self._btn[key].state(['!disabled'] if has else ['disabled'])
        self._btn['mc_ab_mail_to'].state(['!disabled'] if has and self._on_mail_to else ['disabled'])

    # ------------------------------------------------------------------ actions
    def _new(self):
        self._tree.selection_set(())
        for var in self._vars.values():
            var.set('')
        self._fav.set(False)
        self._state.configure(text='')
        self._update_buttons()

    def _save(self):
        call = self._vars['call'].get().strip().upper()
        note = self._vars['note'].get().strip()[:NOTE_MAX]
        if not call:
            self._state.configure(text=self._getTabStr('mc_ab_bad_call'))
            return

        def done(ok, error):
            if not self.winfo_exists():
                return
            if not ok:                      # refused by the core: its text, the input stays
                self._state.configure(text=self._getTabStr('mc_ab_bad_call' if error in ('', 'ab_err_call', None)
                                                           else str(error)))
                return
            self._state.configure(text=self._getTabStr('mc_ab_added').format(call))
            self.refresh(keep=base_call(call))
        ui_access.core_call_then(self._root_win, 'addressbook.save', done, call=call,
                                 name=self._vars['name'].get().strip(), route=self._vars['route'].get().strip(),
                                 note=note, fav=bool(self._fav.get()))

    def _remove(self):
        call = self.selected_call()
        if not call or not messagebox.askyesno(self._getTabStr('mc_ab_title'),
                                               self._getTabStr('mc_ab_remove_ask').format(call), parent=self):
            return

        def done(ok, _error):
            if self.winfo_exists():
                self._new()
                self.refresh()
        ui_access.core_call_then(self._root_win, 'addressbook.remove', done, call=call)

    def _mail_to(self):
        call = self.selected_call()
        if not call or self._on_mail_to is None:
            return

        def came(ok, _error, address=None):
            if self._alive():
                self._on_mail_to(str((address if ok else '') or call).replace(' ', ''))
        ask_soon(self._root_win, 'addressbook.address_of', came, call=call)
