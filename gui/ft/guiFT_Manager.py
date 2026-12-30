"""
FT manager (DEV-FileTransfer S6, SKIZZE_FT_GUI section 1; style checked by DEV-GUI, GUI>FILETRANSFER-1).

Own window (PoPTToplevel), only ttk and the theme helpers. Tabs:
    Active      running and queued transfers of all channels, details below (progress, send pause, pause/abort,
                the accept bar for an open question, protocol log)
    History     the last transfers with result (ft.history): show file, allow a refused call, clear
    File area   switch state, uploads waiting in the quarantine (delete, open folder)
    PACSAT      reception, heard servers, the own server (gui/ft/ft_pacsat_tab.py; N182)

open_pacsat(gui_root, entry=None) opens the manager on the PACSAT tab and selects entry (a key, a source or a server
call): for the double click on a PACSAT line in the monitor (DEV-GUI). show_tab(name, entry=None) does the same for an
open manager.

Fern-GUI S2 (R58): reads the core only through the facade of the main window (gui/guiMain/ui_access, queries
ft.rows, ft.asks, ft.history, ft.uploads (slow, in the worker), ft.paths) and sends commands (ft.abort, ft.pause,
ft.wait, ft.remember_call, ft.history_clear, ft.upload_discard; ax25/ax25_ft/ft_ui_port.py); the port thread changes
the transfers (F1.6). The tasker of the main window calls tasker(); lists are rebuilt in place (rows keep their id,
so the selection stays), a widget is only set when its value changed.
"""
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

from core.ui_port.plain import thaw
from gui.ft import ft_private_view as priv_view
from gui.ft import ft_view
from gui.ft.ft_pacsat_tab import PacsatTab
from gui.ft.ft_tkfont import text_width
from gui.ft.guiFT_AskBar import AskBar
from gui.guiMain import ui_access
from gui.guiMain.ui_round import RoundQuery
from gui.guiToplevelBase import PoPTToplevel
from gui.settings.port_settings.common import show_state

ACTIVE_COLS = ('dir', 'call', 'file', 'proto', 'progress', 'rest', 'state')
HIST_COLS = ('time', 'dir', 'call', 'file', 'proto', 'size', 'result', 'reason')
SHARE_COLS = ('call', 'file', 'size', 'time')
WAIT_MAX = 3600                 # send pause limit of ft.wait (ax25/ax25_ft/ft_ui_port.WAIT_MAX)
ACTIVE_EVERY_S = 1.0
SLOW_EVERY_S = 5.0


def set_if_changed(widget, cache: dict, name: str, value, setter):
    """ call setter(value) only when value differs from the last one (open lists must not jump) """
    if cache.get(name) != value:
        cache[name] = value
        setter(value)


def sync_tree(tree, rows: dict) -> None:
    """ rows: {iid: values}; update in place, delete vanished rows, insert new ones at the end """
    have = set(tree.get_children())
    for iid in have - set(rows):
        tree.delete(iid)
    for iid, values in rows.items():
        values = tuple(values)
        if iid in have:
            if tuple(tree.item(iid, 'values')) != tuple(str(v) for v in values):
                tree.item(iid, values=values)
        else:
            tree.insert('', tk.END, iid=iid, values=values)


def sync_tree_ordered(tree, rows: dict) -> None:
    """ rows: {iid: values} in display order; update in place, move rows to their place, insert new ones there.
        R47 F3: the history keeps its order (newest first) without a rebuild - the selection stays. """
    have = set(tree.get_children())
    for iid in have - set(rows):
        tree.delete(iid)
    for index, (iid, values) in enumerate(rows.items()):
        values = tuple(values)
        if iid in have:
            if tuple(tree.item(iid, 'values')) != tuple(str(v) for v in values):
                tree.item(iid, values=values)
            if tree.index(iid) != index:
                tree.move(iid, '', index)
        else:
            tree.insert('', index, iid=iid, values=values)


def hist_iids(entries) -> list:
    """ R47 F3: a row id per history entry that stays when newer entries come (before: its position) """
    seen = {}
    ids = []
    for e in entries:
        base = f"{e.get('time', 0)!r}|{e.get('dir', '')}|{e.get('call', '')}|{e.get('name', '')}"
        seen[base] = seen.get(base, 0) + 1
        ids.append(base if seen[base] == 1 else f"{base}|{seen[base]}")
    return ids


class FileTransferManager(PoPTToplevel):
    def __init__(self, root_win):
        PoPTToplevel.__init__(self, root_win, size=(1120, 640), manager_attr='settings_win')
        self.title(self._getTabStr('ft_mgr_title'))
        self._owner = root_win          # its facade client carries every query and command (S2)
        self._paths = {}                # ft.paths: folders of this computer for 'open folder'
        # PRIO 98 (200 ms bar, R67): read every round - the open waits once, later rounds show the last answer
        # and ask again over query_async (gui/guiMain/ui_round.py); a round's answer is drawn when it came
        self._rows_round, self._paths_round = self._round_queries()
        self._upl_job = 0               # ft.uploads asked, its answer not here yet
        self._rows = {}                 # iid -> active row (ft_view.active_rows)
        self._hist = {}                 # iid -> history row
        self._shown = {}                # set_if_changed cache
        self._next_active = 0.0
        self._next_slow = 0.0
        self._hist_sig = None
        self._wait_key = None           # R47 F4: the transfer whose send pause the box shows

        main = ttk.Frame(self, padding=(10, 8))
        main.pack(fill=tk.BOTH, expand=True)
        top = ttk.Frame(main)
        top.pack(fill=tk.X)
        ttk.Button(top, text=self._getTabStr('ft_btn_send'), command=self._open_send).pack(side=tk.LEFT)
        ttk.Button(top, text=self._getTabStr('ft_btn_settings'), command=self._open_settings).pack(side=tk.LEFT,
                                                                                                  padx=(6, 0))
        ttk.Button(top, text=self._getTabStr('ft_btn_dl_dir'),
                   command=lambda: self._open_path('download_dir')).pack(side=tk.LEFT, padx=(6, 0))

        self._tabs = ttk.Notebook(main)
        self._tabs.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self._build_active(self._tabs)
        self._build_history(self._tabs)
        self._build_share(self._tabs)
        self._pacsat = PacsatTab(self._tabs, self)
        self._page_pacsat = self._pacsat.page
        self._tabs.bind('<<NotebookTabChanged>>', lambda e: self._refresh(force=True))
        self._refresh(force=True)

    # ================================================================ build
    def _tree(self, parent, cols, heads, widths, samples=None):
        """ samples: {col: texts the column shows}; a column is never narrower than its widest text """
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=cols, show='headings', selectmode='browse', height=8)
        samples = samples or {}
        for col, head, width in zip(cols, heads, widths):
            head_text = self._getTabStr(head)
            tree.heading(col, text=head_text)
            stretch = col in ('file', 'reason')
            if not stretch:
                width = text_width(self, (head_text,) + tuple(samples.get(col, ())), width)
            tree.column(col, width=width, stretch=stretch)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        return frame, tree

    def _samples(self, *names) -> dict:
        """ texts the columns can show (for their width) """
        get = self._getTabStr
        known = dict(
            dir=[get('ft_dir_TX'), get('ft_dir_RX')],
            proto=[ft_view.PROTO_AUTOBIN, ft_view.PROTO_YAPP, ft_view.PROTO_DIDADIT],
            progress=[ft_view.progress_bar(100)],
            rest=['0:00:00'],
            state=[get(k) for k in ft_view.STATE_KIND],
            result=[get('ft_st_' + r) for r in ('DONE', 'REFUSED', 'ABORT', 'ERROR')],
            size=[ft_view.fmt_size(1023 * 1023, get), ft_view.fmt_size(1023 * 1024 * 1024, get)],
            time=['00.00. 00:00'],
        )
        return {n: known[n] for n in names}

    def _build_active(self, nb):
        page = ttk.Frame(nb, padding=6)
        nb.add(page, text=self._getTabStr('ft_tab_active').format(0))
        self._page_active = page
        bar = ttk.Frame(page)
        bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(bar, text=self._getTabStr('ft_ftpc_open'), command=self._open_ftp).pack(side=tk.LEFT)
        frame, self._tree_act = self._tree(
            page, ACTIVE_COLS,
            ('ft_col_dir', 'ft_col_call', 'ft_col_file', 'ft_col_proto', 'ft_col_progress', 'ft_col_rest',
             'ft_col_state'),
            (110, 110, 220, 80, 170, 70, 190), self._samples('dir', 'proto', 'progress', 'rest', 'state'))
        frame.pack(fill=tk.BOTH, expand=True)
        self._tree_act.bind('<<TreeviewSelect>>', lambda e: self._show_details())

        det = ttk.LabelFrame(page, text=self._getTabStr('ft_det_none'), padding=(10, 6))
        det.pack(fill=tk.X, pady=(8, 0))
        self._det = det
        self._det_peer = ttk.Label(det)
        self._det_peer.pack(anchor='w')
        self._det_bytes = ttk.Label(det)
        self._det_bytes.pack(anchor='w')
        self._det_state = ttk.Label(det)
        self._det_state.pack(anchor='w')
        self._ask_bar = AskBar(det, owner=self._owner, on_answer=lambda ask, choice: self._refresh(force=True))
        self._ask_bar.pack(fill=tk.X, pady=(4, 0))
        self._ask_bar.hide()
        ctl = ttk.Frame(det)
        ctl.pack(fill=tk.X, pady=(6, 0))
        # send pause: only for a send - hidden while a receive is selected (GUI KANN-1)
        self._wait_box = ttk.Frame(ctl)
        self._wait_box.pack(side=tk.LEFT)
        ttk.Label(self._wait_box, text=self._getTabStr('ft_det_wait')).pack(side=tk.LEFT)
        self._tx_wait_var = tk.StringVar(self)
        self._spin = ttk.Spinbox(self._wait_box, textvariable=self._tx_wait_var, width=4, from_=0, to=360,
                                 increment=5, state='disabled', command=self._tx_wait_combox_cmd)
        self._spin.pack(side=tk.LEFT, padx=(4, 2))
        for seq in ('<Return>', '<KP_Enter>', '<FocusOut>'):
            self._spin.bind(seq, self._tx_wait_combox_cmd)
        ttk.Label(self._wait_box, text='s').pack(side=tk.LEFT, padx=(0, 12))
        self._pause_btn = ttk.Button(ctl, text=self._getTabStr('ft_btn_pause'), command=self._pause_btn_cmd,
                                     state='disabled')
        self._pause_btn.pack(side=tk.LEFT)
        self._abort_btn = ttk.Button(ctl, text=self._getTabStr('ft_btn_abort'), command=self._abort_btn_cmd,
                                     state='disabled')
        self._abort_btn.pack(side=tk.LEFT, padx=(6, 0))
        self._log_label = ttk.Label(ctl)
        self._log_label.pack(side=tk.RIGHT)

    def _build_history(self, nb):
        page = ttk.Frame(nb, padding=6)
        nb.add(page, text=self._getTabStr('ft_tab_history'))
        self._page_hist = page
        frame, self._tree_hist = self._tree(
            page, HIST_COLS,
            ('ft_col_time', 'ft_col_dir', 'ft_col_call', 'ft_col_file', 'ft_col_proto', 'ft_col_size',
             'ft_col_result', 'ft_col_reason'),
            (100, 100, 100, 160, 70, 95, 110, 250), self._samples('time', 'dir', 'proto', 'size', 'result'))
        frame.pack(fill=tk.BOTH, expand=True)
        self._tree_hist.bind('<<TreeviewSelect>>', lambda e: self._hist_buttons())
        btns = ttk.Frame(page)
        btns.pack(fill=tk.X, pady=(6, 0))
        self._show_btn = ttk.Button(btns, text=self._getTabStr('ft_btn_show'), command=self._show_file,
                                    state='disabled')
        self._show_btn.pack(side=tk.LEFT)
        self._allow_btn = ttk.Button(btns, text=self._getTabStr('ft_btn_allow_call'), command=self._allow_call,
                                     state='disabled')
        self._allow_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(btns, text=self._getTabStr('ft_btn_clear_hist'), command=self._clear_history).pack(side=tk.RIGHT)
        self._hist_msg = ttk.Label(page)
        self._hist_msg.pack(anchor='w', pady=(4, 0))

    def _build_share(self, nb):
        page = ttk.Frame(nb, padding=6)
        nb.add(page, text=self._getTabStr('ft_tab_share'))
        self._page_share = page
        self._share_state = ttk.Label(page)
        self._share_state.pack(anchor='w')
        self._upl_state = ttk.Label(page)
        self._upl_state.pack(anchor='w', pady=(2, 6))
        # R73 L1: one list, the switch quarantine / private over it (no second tree: the height at 1120x640)
        views = ttk.Frame(page)
        views.pack(anchor='w', fill=tk.X)
        ttk.Label(views, text=self._getTabStr('ft_share_quar') + ':').pack(side=tk.LEFT, padx=(0, 6))
        self._share_view = tk.StringVar(self, value='quar')
        self._private_enabled = False
        for view, key in zip(priv_view.VIEWS, ('ft_priv_view_quar', 'ft_priv_view_priv')):
            ttk.Radiobutton(views, text=self._getTabStr(key), value=view, variable=self._share_view,
                            command=self._share_view_changed).pack(side=tk.LEFT, padx=(0, 8))
        frame, self._tree_share = self._tree(page, SHARE_COLS,
                                             ('ft_col_call', 'ft_col_file', 'ft_col_size', 'ft_col_time'),
                                             (120, 320, 90, 130), self._samples('size', 'time'))
        frame.pack(fill=tk.BOTH, expand=True)
        self._tree_share.bind('<<TreeviewSelect>>', lambda _e: self._share_buttons(), add='+')
        btns = ttk.Frame(page)
        btns.pack(fill=tk.X, pady=(6, 0))
        self._del_btn = ttk.Button(btns, text=self._getTabStr('ft_btn_upl_del'), command=self._delete_upload)
        self._del_btn.pack(side=tk.LEFT)
        self._rel_btn = ttk.Button(btns, text=self._getTabStr('ft_btn_priv_rel'), command=self._release_private)
        self._rel_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(btns, text=self._getTabStr('ft_btn_open_quar'),
                   command=lambda: self._open_path('upload_root')).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(btns, text=self._getTabStr('ft_btn_open_share'),
                   command=lambda: self._open_path('share_root')).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Label(page, text=self._getTabStr('ft_share_hint'), wraplength=900).pack(anchor='w', pady=(6, 0))
        self._share_buttons()

    # ================================================================ refresh
    def tasker(self):
        self._refresh()

    def _refresh(self, force=False):
        now = time.monotonic()
        try:
            if force or now >= self._next_active:
                self._next_active = now + ACTIVE_EVERY_S
                self._refresh_active()
            if force or now >= self._next_slow:
                self._next_slow = now + SLOW_EVERY_S
                self._paths = self._paths_round.get() or {}
                current = self._tabs.select()
                if current == str(self._page_hist):
                    self._refresh_history()
                elif current == str(self._page_share):
                    self._refresh_share()
            if self._tabs.select() == str(self._page_pacsat):
                self._pacsat.refresh(force=force)
        except tk.TclError:
            pass            # window closing

    # ================================================================ core (facade)
    def _query(self, query: str, /, **args):
        """ a copy of the core's answer (plain dicts and lists), None without a core or an answer """
        got = ui_access.core_query(self._owner, query, **args)
        return thaw(got) if got is not None else None

    def _call(self, command: str, done=None, /, **args) -> int:
        """ a command (args may be called 'name': ft.upload_discard), done(ok, error) when the core answered """
        if done is None:
            return ui_access.core_call(self._owner, command, **args)
        return ui_access.core_call_then(self._owner, command, done, **args)

    def _open_path(self, what: str):
        if not self._paths:
            self._paths = self._query('ft.paths') or {}
        if ui_access.remote(self._owner):     # R73 R4: the folder is the core's, not one of this computer
            self._say_remote_folder(self._paths.get(what, ''))
            return
        ft_view.open_folder(self._paths.get(what, ''))

    def _say_remote_folder(self, path: str):
        try:
            messagebox.showinfo(self._getTabStr('ft_tab_share'),
                                self._getTabStr('ft_pb_open_remote').format(path or '?'), parent=self)
        except tk.TclError:
            pass                # the window was closed meanwhile

    def _round_queries(self) -> tuple:
        # A15 (N165, R83): no waiting first read - on_answer draws the table when the answer came
        return (RoundQuery(self._owner, 'ft.rows', on_answer=self._rows_answer, ask=lambda: self._query('ft.rows'),
                           first_async=True),
                RoundQuery(self._owner, 'ft.paths', on_answer=self._paths_answer, ask=lambda: self._query('ft.paths'),
                           first_async=True))

    def _rows_answer(self, rows):
        try:
            if self.winfo_exists():
                self._show_active(rows)
        except tk.TclError:
            pass            # window closing

    def _paths_answer(self, paths):
        self._paths = paths or {}

    def _refresh_active(self):
        self._show_active(self._rows_round.get())

    def _show_active(self, rows):
        rows = rows or []
        self._rows = {str(r['key']): r for r in rows}
        sync_tree(self._tree_act, {iid: (self._getTabStr('ft_dir_' + r['dir']) if r['dir'] in ('TX', 'RX')
                                         else r['dir'], r['call'], r['name'], r['proto'], r['bar'], r['rest'],
                                         self._getTabStr(r['state']))
                                   for iid, r in self._rows.items()})
        set_if_changed(self._page_active, self._shown, 'tab_active', len(rows),
                       lambda n: self._tabs.tab(self._page_active, text=self._getTabStr('ft_tab_active').format(n)))
        self._show_details()

    def _selected_row(self):
        sel = self._tree_act.selection()
        return self._rows.get(sel[0]) if sel else None

    def _show_details(self):
        row = self._selected_row()
        log = self._paths.get('log_file', '')
        set_if_changed(self._log_label, self._shown, 'log', log,
                       lambda v: self._log_label.configure(
                           text=self._getTabStr('ft_log_on').format(os.path.basename(v)) if v
                           else self._getTabStr('ft_log_off')))
        if row is None:
            set_if_changed(self._det, self._shown, 'det', None, lambda v: self._clear_details())
            return
        det = (row['key'], row['state'], row['done'], row['size'], int(row['spent']), row['rest'], row['wait'],
               row['can_pause'], row['can_abort'], (row['ask'] or {}).get('remaining'), row['target'])
        set_if_changed(self._det, self._shown, 'det', det, lambda v: self._fill_details(row))

    def _clear_details(self):
        self._det.configure(text=self._getTabStr('ft_det_none'))
        for label in (self._det_peer, self._det_bytes, self._det_state):
            label.configure(text='')
        self._ask_bar.hide()
        self._set_controls(None)

    def _fill_details(self, row):
        self._det.configure(text=self._getTabStr('ft_det_title').format(row['name']))
        where = self._getTabStr(ft_view.det_key(row))
        self._det_peer.configure(text=self._getTabStr('ft_det_peer').format(
            row['call'], where, f"{row['port_id']} {row['port_name']}".strip(), row['ch'], row['proto']))
        text = self._getTabStr('ft_det_bytes').format(
            row['done'], row['size'], int(row['baud']), ft_view.fmt_secs(row['spent']), row['rest'] or '--:--')
        if row['dir'] == 'RX' and row['target']:
            text += '\n' + self._getTabStr('ft_det_target').format(row['target'])
        self._det_bytes.configure(text=text)
        # show_state puts its own symbol in front: drop the one of the state word
        show_state(self._det_state, ft_view.STATE_KIND.get(row['state'], 'off'),
                   self._getTabStr(row['state']).lstrip('?‖✓✕ '))
        if row['ask'] is not None:
            self._ask_bar.show(row['ask'])
        else:
            self._ask_bar.hide()
        self._set_controls(row)

    def _set_controls(self, row):
        active = bool(row and row['can_abort'])
        self._abort_btn.configure(state='normal' if active else 'disabled')
        self._pause_btn.configure(state='normal' if active and row['can_pause'] else 'disabled',
                                  text=self._getTabStr('ft_btn_resume' if row and row['state'] == 'ft_st_pause'
                                                       else 'ft_btn_pause'))
        self._spin.configure(state='normal' if active and row['dir'] == 'TX' else 'disabled')
        receive = bool(row) and row['dir'] == 'RX'
        if receive and self._wait_box.winfo_manager():
            self._wait_box.pack_forget()
        elif not receive and not self._wait_box.winfo_manager():
            self._wait_box.pack(side=tk.LEFT, before=self._pause_btn)
        # R47 F4: value and transfer change together, never while the box is being typed into - a typed pause
        # goes to the transfer it was typed for, even if another row is clicked before it is applied
        if row is not None and str(self.focus_get()) != str(self._spin):
            self._tx_wait_var.set(str(row['wait']))
            self._wait_key = row.get('key') if row['dir'] == 'TX' else None

    # ---------------------------------------------------------------- history / share
    def _refresh_history(self):
        answer = self._query('ft.history') or {}
        entries = answer.get('entries') or []
        sig = (len(entries), entries[0].get('time') if entries else None)
        if sig == self._hist_sig:
            return
        self._hist_sig = sig
        rows = ft_view.history_rows(entries)
        self._hist = dict(zip(hist_iids(entries), rows))
        sync_tree_ordered(self._tree_hist, {iid: (r['time'], self._getTabStr('ft_dir_' + r['dir']) if r['dir'] in
                                          ('TX', 'RX') else r['dir'], r['call'], r['name'], r['proto'],
                                          ft_view.fmt_size(r['size'], self._getTabStr),
                                          self._getTabStr(r['result']),
                                          ft_view.reason_text(r['reason'], self._getTabStr))
                                    for iid, r in self._hist.items()})
        self._hist_msg.configure(text='' if rows else self._getTabStr('ft_hist_empty'))
        self._hist_buttons()

    def _hist_row(self):
        sel = self._tree_hist.selection()
        return self._hist.get(sel[0]) if sel else None

    def _hist_buttons(self):
        row = self._hist_row()
        self._show_btn.configure(state='normal' if ft_view.can_show(row) else 'disabled')
        self._allow_btn.configure(state='normal' if ft_view.can_allow(row) else 'disabled')

    def _show_file(self):
        row = self._hist_row()
        if ft_view.can_show(row):
            ft_view.open_folder(row['path'])

    def _allow_call(self):
        row = self._hist_row()
        if not ft_view.can_allow(row):
            self._hist_msg.configure(text=self._getTabStr('ft_allow_unchecked'))
            return
        call = row['call']

        def done(ok, error=''):
            if ok:
                show_state(self._hist_msg, 'up', self._getTabStr('ft_allow_done').format(call))
            else:
                show_state(self._hist_msg, 'down', ft_view.reason_text(error, self._getTabStr))
        self._call('ft.remember_call', done, call=call, allow=True)

    def _clear_history(self):
        try:
            if not messagebox.askyesno(self._getTabStr('ft_tab_history'), self._getTabStr('ft_hist_clear_q'),
                                       default='no', parent=self):
                return
        except tk.TclError:
            return
        def done(ok, error=''):
            self._hist_sig = None
            try:
                self._refresh_history()
            except tk.TclError:
                pass                # the window was closed meanwhile
        self._call('ft.history_clear', done)

    def _refresh_share(self, keep_msg: bool = False):
        """ the uploads are listed on the disk by the core: asked in its worker (ft.uploads is slow), shown when the
            answer comes (one question at a time). R73 L1: in the view 'private' ft.private instead, and
            ft.private once in the view 'quarantine' too (only whether private files are on, for the button) """
        if self._upl_job:
            return
        if self._share_view.get() == 'priv':
            self._ask_share(lambda: ui_access.core_query_then(
                self._owner, 'ft.private', lambda ok, error, answer: self._show_private(ok, answer, keep_msg, error)))
            return
        self._ask_share(lambda: ui_access.core_query_then(
            self._owner, 'ft.uploads', lambda ok, error, answer: self._show_share(ok, answer, keep_msg, error)))
        ui_access.core_query_then(self._owner, 'ft.private', lambda ok, error, answer: self._private_on(ok, answer))

    def _ask_share(self, ask):
        """ one question at a time: ask() starts it (core_query_then: the slow names stay in the async call, R73
            test_gui_slow_query_async); an answer that came at once (no core, a test facade) has set _upl_job back
            to 0 already, and the job number must not block the next question then """
        self._upl_job = -1
        job = ask()
        if self._upl_job == -1:
            self._upl_job = job

    def _show_share(self, ok: bool, answer, keep_msg: bool = False, error=''):
        self._upl_job = 0
        answer = thaw(answer) if ok and answer is not None else {}
        try:
            if not ok:
                # R73 R3: a refusal (a remote GUI below admin) is no 'file area off'
                why = ft_view.net_refusal_text(error, self._getTabStr) or ft_view.reason_text(error, self._getTabStr)
                show_state(self._share_state, 'down', self._getTabStr('ft_share_refused').format(why))
                sync_tree(self._tree_share, {})
                return
            if answer.get('share_enabled'):
                show_state(self._share_state, 'up', self._getTabStr('ft_share_on').format(
                    self._paths.get('share_root', '')))
            else:
                show_state(self._share_state, 'off', self._getTabStr('ft_share_off'))
            upl = bool(answer.get('upload_enabled'))
            if not keep_msg:
                show_state(self._upl_state, 'up' if upl else 'off',
                           self._getTabStr('ft_share_upl_on' if upl else 'ft_share_upl_off'))
            if self._share_view.get() != 'quar':
                return              # switched to 'private' meanwhile: its own answer fills the list
            sync_tree(self._tree_share, priv_view.rows_of(answer.get('uploads'), self._getTabStr))
            self._share_buttons()
        except tk.TclError:
            pass                    # the window was closed meanwhile

    # ---------------------------------------------------------------- private files (R73 L1)
    def _private_on(self, ok: bool, answer):
        self._private_enabled = bool(ok and answer is not None and thaw(answer).get('private_enabled'))
        try:
            self._share_buttons()
        except tk.TclError:
            pass

    def _show_private(self, ok: bool, answer, keep_msg: bool = False, error=''):
        self._upl_job = 0
        answer = thaw(answer) if ok and answer is not None else {}
        self._private_enabled = bool(answer.get('private_enabled'))
        try:
            if not ok:              # refused (role, net, timeout): the reason, never "off"
                show_state(self._upl_state, 'down', ft_view.net_refusal_text(error, self._getTabStr)
                           or ft_view.reason_text(error, self._getTabStr))
            elif not keep_msg:
                show_state(self._upl_state, 'up' if self._private_enabled else 'off',
                           self._getTabStr('ft_priv_on' if self._private_enabled else 'ft_priv_off'))
            if self._share_view.get() != 'priv':
                return
            # switched off: the list stays empty (SKIZZE_L1 §3), the files are only kept on the disk
            files = answer.get('files') if self._private_enabled else ()
            sync_tree(self._tree_share, priv_view.rows_of(files, self._getTabStr))
            self._share_buttons()
        except tk.TclError:
            pass

    def _share_view_changed(self):
        priv = self._share_view.get() == 'priv'
        self._del_btn.configure(text=self._getTabStr('ft_btn_priv_del' if priv else 'ft_btn_upl_del'))
        sync_tree(self._tree_share, {})
        self._share_buttons()
        self._upl_job = 0           # an answer of the other view still on its way only fills nothing
        self._refresh_share()

    def _share_buttons(self):
        on = priv_view.buttons(self._share_view.get(), bool(self._tree_share.selection()), self._private_enabled)
        for btn, key in ((self._rel_btn, 'release'), (self._del_btn, 'delete')):
            btn.state(['!disabled'] if on[key] else ['disabled'])

    def _release_private(self):
        sel = self._tree_share.selection()
        if not sel or self._share_view.get() != 'quar':
            return
        call, name = priv_view.split_iid(sel[0])
        ReleaseDialog(self, call, name)

    def release_to(self, call: str, name: str, target: str) -> int:
        """ ReleaseDialog: ft.private_release; the core cuts an SSID off the target """
        return self._call('ft.private_release', lambda ok, error='': self._released(name, target, ok, error),
                          call=call, name=name, target=target)

    def _released(self, name: str, target: str, ok: bool, reason=''):
        try:
            if ok:
                show_state(self._upl_state, 'up', self._getTabStr('ft_priv_done').format(
                    name, str(target).strip().upper().split('-')[0]))
            else:
                show_state(self._upl_state, 'down', self._getTabStr('ft_priv_fail').format(
                    name, priv_view.reason(reason, self._getTabStr)))
            self._tree_share.selection_set(())
            self._refresh_share(keep_msg=True)
        except tk.TclError:
            pass

    def _delete_private(self, target: str, name: str):
        try:
            if not messagebox.askyesno(self._getTabStr('ft_tab_share'),
                                       self._getTabStr('ft_priv_del_q').format(name, target), default='no',
                                       parent=self):
                return
        except tk.TclError:
            return
        self._call('ft.private_discard', lambda ok, error='': self._private_discarded(name, ok, error),
                   target=target, name=name)

    def _private_discarded(self, name: str, ok: bool, reason=''):
        try:
            if not ok:
                show_state(self._upl_state, 'down', self._getTabStr('ft_priv_del_fail').format(
                    name, priv_view.reason(reason, self._getTabStr)))
            self._tree_share.selection_set(())
            self._refresh_share(keep_msg=not ok)
        except tk.TclError:
            pass

    def _delete_upload(self):
        sel = self._tree_share.selection()
        if not sel:
            return
        call, name = sel[0].split('/', 1)
        if self._share_view.get() == 'priv':        # R73 L1: the same button deletes a private file there
            self._delete_private(call, name)
            return
        try:
            if not messagebox.askyesno(self._getTabStr('ft_tab_share'),
                                       self._getTabStr('ft_upl_del_q').format(name, call), default='no', parent=self):
                return
        except tk.TclError:
            return
        self._call('ft.upload_discard', lambda ok, error='': self._discarded(name, ok, error), call=call, name=name)

    def _discarded(self, name: str, ok: bool, reason=''):
        try:
            if not ok:
                # CLEANUP>FILETRANSFER-3 NIT: say why it stays (it is gone already, was swapped, cannot be deleted)
                show_state(self._upl_state, 'down', self._getTabStr('ft_upl_del_fail').format(
                    name, ft_view.reason_text(reason, self._getTabStr)))
                self._tree_share.selection_set(())
                self._refresh_share(keep_msg=True)
                return
            self._refresh_share()
        except tk.TclError:
            pass                    # the window was closed meanwhile

    # ================================================================ commands (port thread applies them)
    def _selected_key(self):
        """ the transfer of the selected row: its key, the core looks it up when the command runs (R22c NIT-1) """
        row = self._selected_row()
        return int(row['key']) if row is not None else None

    def _abort_btn_cmd(self, event=None):
        key = self._selected_key()
        if key is not None:
            self._call('ft.abort', key=key)

    def _pause_btn_cmd(self, event=None):
        key = self._selected_key()
        if key is not None:
            self._call('ft.pause', key=key)

    def _tx_wait_combox_cmd(self, event=None):
        """ R47 F4: applies to the transfer the box was filled for (_wait_key), not to the row selected now:
            FocusOut comes after the click on another row has changed the selection """
        key = self._wait_key
        row = self._rows.get(str(key)) if key is not None else None
        if row is None:
            return
        try:
            seconds = max(0, int(self._tx_wait_var.get()))
        except ValueError:                  # PRIO 28: the box can be typed into
            self._tx_wait_var.set(str(row['wait']))
            return
        self._call('ft.wait', key=int(key), seconds=min(seconds, WAIT_MAX))

    def show_tab(self, name: str, entry=None):
        """ name: 'active', 'history', 'share' or 'pacsat'; entry (pacsat only): a key or a call to select """
        page = {'active': self._page_active, 'history': self._page_hist, 'share': self._page_share,
                'pacsat': self._page_pacsat}.get(str(name))
        if page is None:
            return
        try:
            self._tabs.select(page)
            if page is self._page_pacsat and entry:
                self._pacsat.focus_entry(entry)
        except tk.TclError:
            pass                    # the window was closed meanwhile

    def _open_send(self):
        self._root_win.toplevel_manager.open_window('ft_send')

    def _open_settings(self):
        manager = self._root_win.toplevel_manager
        manager.open_settings_window('all_sett')
        try:                        # show the file transfer page (built on first show, settings_nav R41)
            for win in manager.get_settings_windows():
                if hasattr(win, 'show_tab'):
                    win.show_tab('ft_settings')
        except (AttributeError, tk.TclError):
            pass

    def _open_ftp(self):
        """ F10 (PRIO 148): the FTP client window, one at a time """
        win = getattr(self, '_ftp_win', None)
        try:
            if win is not None and win.winfo_exists():
                win.lift()
                return
        except tk.TclError:
            pass            # closed meanwhile: a new one
        from gui.ft.ftp_client_win import FtpClientWin
        self._ftp_win = FtpClientWin(self._root_win, owner=self._owner)

    def destroy_win(self):
        win = getattr(self, '_ftp_win', None)
        if win is not None:
            try:
                win.destroy_win()
            except tk.TclError:
                pass        # already closed
        self._rows_round.close()        # no round answer after the close
        self._paths_round.close()
        try:
            self._ask_bar.destroy()
        except tk.TclError:
            pass
        PoPTToplevel.destroy_win(self)



class ReleaseDialog(tk.Toplevel):
    """ R73 L1: "Release as private": an upload of the quarantine into PRIVAT of a target call. The target is the
        uploader's call at first (mostly he gets his own file back); an SSID is taken, the core cuts it off """

    def __init__(self, win, call: str, name: str):
        super().__init__(win)
        self._win, self._call, self._name = win, call, name
        get = win._getTabStr
        self.title(get('ft_priv_title'))
        self.transient(win)
        self.resizable(False, False)
        body = ttk.Frame(self, padding=12)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=get('ft_priv_upload').format(call, name)).grid(row=0, column=0, columnspan=2,
                                                                           sticky='w')
        ttk.Label(body, text=get('ft_priv_target') + ':').grid(row=1, column=0, sticky='w', pady=(8, 0))
        self.target = tk.StringVar(self, value=call)
        entry = ttk.Entry(body, textvariable=self.target, width=12)
        entry.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(8, 0))
        ttk.Label(body, text=get('ft_priv_hint'), wraplength=420, justify=tk.LEFT).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self._ssid = ttk.Label(body, wraplength=420, justify=tk.LEFT)
        self._ssid.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        btns = ttk.Frame(body)
        btns.grid(row=4, column=0, columnspan=2, sticky='e', pady=(10, 0))
        self.ok_btn = ttk.Button(btns, text=get('ft_priv_ok'), command=self.ok)
        self.ok_btn.pack(side=tk.LEFT)
        ttk.Button(btns, text=get('cancel'),
                   command=self.destroy).pack(side=tk.LEFT, padx=(6, 0))
        self.target.trace_add('write', lambda *_a: self._update())
        self.bind('<Return>', lambda _e: self.ok())
        self.bind('<Escape>', lambda _e: self.destroy())
        self._update()
        entry.focus_set()
        try:
            self.grab_set()
        except tk.TclError:         # not viewable yet (tests, slow window managers): modal enough without
            pass

    def _update(self):
        base = priv_view.ssid_base(self.target.get())
        self._ssid.configure(text=self._win._getTabStr('ft_priv_ssid').format(base) if base else '')
        self.ok_btn.state(['!disabled'] if self.target.get().strip() else ['disabled'])

    def ok(self):
        target = self.target.get().strip()
        if not target:
            return
        self._win.release_to(self._call, self._name, target)
        self.destroy()


def open_pacsat(gui_root, entry=None):
    """ the FT manager on its PACSAT tab (opened or lifted), entry selected (a key, a source or a server call);
        -> the window, None if it did not open. For the double click on a PACSAT line in the monitor (DEV-GUI) """
    try:
        win = gui_root.toplevel_manager.open_settings_window('ft_manager')
    except (AttributeError, tk.TclError):
        return None
    if win is not None and hasattr(win, 'show_tab'):
        win.show_tab('pacsat', entry)
    return win
