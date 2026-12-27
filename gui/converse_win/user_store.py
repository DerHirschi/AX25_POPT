"""
R73 (user): the stored converse user data - nick and personal text per local login name, and what the host network
told per name@host (converse/pers_store, KOORDINATION>CORE-152) - in a window of its own for the sysop: Local / Net,
search, a list (name, host, nick, text, time) by pages, below it nick and text with Save and Delete.

Facade only (fit for the remote GUI), every call without waiting in the Tk thread:
    query    converse.user_store(kind, offset, limit, match)   core_query_async: a read without answer is asked
                                                                again (gui/guiMain/ask_again), the reason shown
    command  converse.user_store_set(name, host, nick, pers)   None = kept, '' = cleared: only changed fields go
    command  converse.user_store_del(name, host)               one entry; all_net=True (name, host '') every
                                                                entry learned from the net - asked first
None of the query: no running converse - said so. {ok False, text} of a command: its text shown.
Opened by ToplevelManager.open_converse_store_win (button "User data ..." in the converse window and on the
settings page Services > Converse, gui/settings/open_from_page).
"""
import re
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import messagebox, ttk

from gui.guiMain.ask_again import AskAgain, after_again
from gui.guiMain.ui_access import core_call_result_try, core_query_async
from gui.guiToplevelBase import PoPTToplevel

PAGE = 100                          # rows per page (the facade takes 1..200)
KINDS = ('local', 'net')
COLS = (('name', 'cus_col_name', 110), ('host', 'cus_col_host', 100), ('nick', 'cus_col_nick', 90),
        ('pers', 'cus_col_pers', 330), ('t', 'cus_col_t', 130))
NICK_MAX = 9                        # what the converse keeps and shows (converse.commands.NAME_MAX)
PERS_MAX = 256                      # converse_ui_port.STORE_TEXT_MAX
SIZE = (860, 520)
MATCH_MAX = 31
PASSING = ('cus_asking', 'cus_no_conv', 'cus_bad_search')     # status texts a good read ends
_MATCH = re.compile(r'^[A-Za-z0-9._@-]*\Z')        # the facade's check of match (letters, digits, . _ - and @)


# ------------------------------------------------------------------ Tk-free
def match_ok(text: str) -> bool:
    text = str(text or '').strip()
    return len(text) <= MATCH_MAX and bool(_MATCH.match(text))


def when(t) -> str:
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(float(t)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def row_key(row) -> tuple:
    return str(row.get('name', '')), str(row.get('host', '') or '')


def row_values(row) -> tuple:
    return (str(row.get('name', '')), str(row.get('host', '') or ''), str(row.get('nick', '') or ''),
            str(row.get('pers', '') or ''), when(row.get('t')))


def changed(old_nick, old_pers, nick, pers) -> dict:
    """ the arguments of converse.user_store_set: a field the sysop left as it was is None (kept) """
    out = {}
    if str(nick) != str(old_nick or ''):
        out['nick'] = str(nick)
    if str(pers) != str(old_pers or ''):
        out['pers'] = str(pers)
    return out


def page_text(offset: int, shown: int, total: int, tr) -> str:
    if not total:
        return tr('cus_none')
    return tr('cus_page').format(offset + 1, offset + shown, total)


# ------------------------------------------------------------------ the window
class ConverseUserStoreWin(PoPTToplevel):

    def __init__(self, root_win, kind: str = 'local'):
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        lang = POPT_CFG.get_guiCFG_language()
        self._tr = lambda key: get_strTab(key, lang)
        super().__init__(root_win, title=self._tr('cus_title'), size=SIZE, manager_attr='converse_store_win')
        self.minsize(640, 400)
        self._kind = tk.StringVar(self, kind if kind in KINDS else 'local')
        self._match = tk.StringVar(self, '')
        self._nick = tk.StringVar(self, '')
        self._pers = tk.StringVar(self, '')
        self._offset = 0
        self._total = 0
        self._rows = {}                 # iid -> row of the page shown
        self._chosen = None             # (name, host) of the entry in the fields
        self._ticket = 0                # the read on its way
        self._asked_again = False       # a read wanted while one is on its way
        self._again = AskAgain()
        self._state_key = ''
        self._closed = False
        self._build()
        self.read()

    def _build(self):
        tr = self._tr
        top = ttk.Frame(self, padding=(8, 6, 8, 2))
        top.pack(side='top', fill='x')
        for kind in KINDS:
            ttk.Radiobutton(top, text=tr('cus_' + kind), value=kind, variable=self._kind,
                            command=self._kind_changed).pack(side='left', padx=(0, 10))
        ttk.Label(top, text=tr('cus_search')).pack(side='left', padx=(16, 4))
        self._search = ttk.Entry(top, textvariable=self._match, width=20)
        self._search.pack(side='left')
        self._search.bind('<Return>', lambda _e: self._search_now())
        ttk.Button(top, text=tr('cus_find'), command=self._search_now).pack(side='left', padx=(4, 0))
        self._next = ttk.Button(top, text='▶', width=3, command=lambda: self._page(+1))
        self._next.pack(side='right')
        self._prev = ttk.Button(top, text='◀', width=3, command=lambda: self._page(-1))
        self._prev.pack(side='right', padx=(0, 4))
        self._page_lbl = ttk.Label(top, anchor='e')
        self._page_lbl.pack(side='right', padx=(0, 8))

        # the status line and the fields first: a short window shrinks the list, never them
        self._state = ttk.Label(self, anchor='w', padding=(8, 0, 8, 4))
        self._state.pack(side='bottom', fill='x')
        edit = ttk.Frame(self, padding=(8, 2, 8, 2))
        edit.pack(side='bottom', fill='x')
        edit.columnconfigure(3, weight=1)
        self._who = ttk.Label(edit, anchor='w')
        self._who.grid(row=0, column=0, columnspan=6, sticky='w', pady=(0, 2))
        ttk.Label(edit, text=tr('cus_nick')).grid(row=1, column=0, sticky='w')
        self._nick_e = ttk.Entry(edit, textvariable=self._nick, width=12)
        self._nick_e.grid(row=1, column=1, sticky='w', padx=(4, 12))
        ttk.Label(edit, text=tr('cus_pers')).grid(row=1, column=2, sticky='w')
        self._pers_e = ttk.Entry(edit, textvariable=self._pers)
        self._pers_e.grid(row=1, column=3, sticky='we', padx=(4, 12))
        self._save = ttk.Button(edit, text=tr('cus_save'), command=self._save_entry)
        self._save.grid(row=1, column=4, sticky='e')
        self._del = ttk.Button(edit, text=tr('cus_del'), command=self._delete_entry)
        self._del.grid(row=1, column=5, sticky='e', padx=(6, 0))
        # Net only: every entry the host network told, at once (converse.user_store_del all_net)
        self._clear = ttk.Button(edit, text=tr('cus_clear_net'), command=self._clear_net)
        self._clear.grid(row=0, column=4, columnspan=2, sticky='e', pady=(0, 2))

        body = ttk.Frame(self, padding=(8, 2, 8, 2))
        body.pack(side='top', fill='both', expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self._tree = ttk.Treeview(body, columns=[c for c, _k, _w in COLS], show='headings', selectmode='browse',
                                  height=10)
        for col, key, width in COLS:
            self._tree.heading(col, text=tr(key))
            self._tree.column(col, width=width, stretch=col == 'pers', anchor='w')
        bar = ttk.Scrollbar(body, orient='vertical', command=self._tree.yview)      # the list only (fit rule)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        self._tree.bind('<<TreeviewSelect>>', self._on_select)
        self._show_cols()
        self._fill_fields(None)

    # ------------------------------------------------------------------ read
    def read(self):
        """ the page shown, again; one read on its way at a time, one asked meanwhile follows it """
        if self._closed:
            return
        if self._ticket:
            self._asked_again = True
            return
        if not match_ok(self._match.get()):
            self._say('cus_bad_search')
            return
        args = dict(kind=self._kind.get(), offset=self._offset, limit=PAGE, match=self._match.get().strip())
        self._ticket = core_query_async(self, 'converse.user_store', self._read_done, **args)
        if not self._ticket:
            self._say('cus_asking', self._tr('cus_no_core'))
            after_again(self, self._again, self.read)

    def _read_done(self, ok, error, value):
        self._ticket = 0
        if self._closed:
            return
        if self._asked_again:
            self._asked_again = False
            self.read()
            return
        if not ok:                      # timeout, refusal, connection lost: unknown - asked again, reason shown
            self._say('cus_asking', str(error or '?'))
            after_again(self, self._again, self.read)
            return
        self._again.answered()
        if value is None:
            self._show([], 0)
            self._say('cus_no_conv')
            return
        if not isinstance(value, Mapping):
            self._say('cus_failed', type(value).__name__)
            return
        rows = [r for r in (value.get('rows') or ()) if isinstance(r, Mapping)]
        total = int(value.get('total') or 0)
        if not rows and total and self._offset:         # the last page went (deleted): one page back
            self._offset = max(0, self._offset - PAGE)
            self.read()
            return
        self._show(rows, total)

    def _show(self, rows, total):
        self._total = total
        keep = self._chosen
        self._tree.delete(*self._tree.get_children())
        self._rows = {}
        again = None
        for row in rows:
            iid = self._tree.insert('', 'end', values=row_values(row))
            self._rows[iid] = row
            if row_key(row) == keep:
                again = iid
        self._page_lbl.configure(text=page_text(self._offset, len(rows), total, self._tr))
        self._prev.state(['!disabled' if self._offset > 0 else 'disabled'])
        self._clear.state(['!disabled' if total else 'disabled'])
        self._next.state(['!disabled' if self._offset + len(rows) < total else 'disabled'])
        if again is not None:
            self._tree.selection_set(again)
            self._tree.see(again)
            self._fill_fields(self._rows[again])
        else:
            self._fill_fields(None)
        if self._state_key in PASSING:          # a read answered: "asking again" is over
            self._say('')

    def _show_cols(self):
        net = self._kind.get() == 'net'
        cols = [c for c, _k, _w in COLS if c != 'host' or net]
        self._tree.configure(displaycolumns=cols)
        if net:
            self._clear.grid()
        else:
            self._clear.grid_remove()

    def _kind_changed(self):
        self._offset, self._chosen = 0, None
        self._show_cols()
        self.read()

    def _search_now(self):
        self._offset = 0
        self.read()

    def _page(self, step: int):
        offset = self._offset + step * PAGE
        if offset < 0 or offset >= max(self._total, 1):
            return
        self._offset = offset
        self.read()

    # ------------------------------------------------------------------ choose, save, delete
    def _on_select(self, _event=None):
        sel = self._tree.selection()
        row = self._rows.get(sel[0]) if sel else None
        self._fill_fields(row)

    def _fill_fields(self, row):
        self._chosen = row_key(row) if row else None
        self._nick.set(str(row.get('nick', '') or '') if row else '')
        self._pers.set(str(row.get('pers', '') or '') if row else '')
        if row:
            name, host = self._chosen
            self._who.configure(text=f'{name}@{host}' if host else name)
        else:
            self._who.configure(text=self._tr('cus_pick'))
        state = ['!disabled'] if row else ['disabled']
        for widget in (self._nick_e, self._pers_e, self._save, self._del):
            widget.state(state)

    def _chosen_row(self):
        for row in self._rows.values():
            if row_key(row) == self._chosen:
                return row
        return None

    def _save_entry(self):
        row = self._chosen_row()
        if row is None:
            self._say('cus_pick')
            return
        nick, pers = self._nick.get().strip(), self._pers.get().strip()
        if len(nick) > NICK_MAX or len(pers) > PERS_MAX:
            self._say('cus_too_long', NICK_MAX, PERS_MAX)
            return
        args = changed(row.get('nick'), row.get('pers'), nick, pers)
        if not args:
            self._say('cus_unchanged')
            return
        name, host = self._chosen
        self._command('converse.user_store_set', 'cus_saved', name=name, host=host, **args)

    def _delete_entry(self):
        if self._chosen_row() is None:
            self._say('cus_pick')
            return
        name, host = self._chosen
        shown = f'{name}@{host}' if host else name
        if not messagebox.askyesno(self._tr('cus_del'), self._tr('cus_del_ask').format(shown), parent=self):
            return
        self._command('converse.user_store_del', 'cus_deleted', name=name, host=host)

    def _clear_net(self):
        if self._kind.get() != 'net':
            return
        if not messagebox.askyesno(self._tr('cus_clear_net'), self._tr('cus_clear_ask').format(self._total),
                                   icon='warning', parent=self):
            return
        self._chosen = None
        self._command('converse.user_store_del', 'cus_cleared', all_net=True)

    def _command(self, command: str, ok_key: str, **args):
        shown = f"{args['name']}@{args['host']}" if args.get('host') else args.get('name', '')

        def done(ok, error, result=None):
            if self._closed:
                return
            if ok and isinstance(result, Mapping):
                ok, error = bool(result.get('ok')), str(result.get('text', '') or '')
            if not ok:
                self._say('cus_failed', str(error or '?'))
                return
            what = shown
            if args.get('all_net'):             # the core's text: 'N deleted'
                first = str(error or '').split(' ')[0]
                what = first if first.isdigit() else '?'
            self._say(ok_key, what)
            self.read()
        job, why = core_call_result_try(self, command, done, **args)
        if not job:
            self._say('cus_failed', why or self._tr('cus_no_core'))

    # ------------------------------------------------------------------
    def _say(self, key, *args):
        self._state_key = key
        text = self._tr(key) if key else ''
        try:
            self._state.configure(text=text.format(*args) if args else text)
        except tk.TclError:
            pass

    def destroy_win(self):
        self._closed = True
        super().destroy_win()
