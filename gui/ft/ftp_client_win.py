"""
The PoPT FTP client window (PRIO 148, F10: its own window, opened from the "Active" tab of the FT manager; no tab,
no settings page; fits 1280x720 without scrolling). Reads and sends only through the facade of the main window
(ax25/ax25_ft/ftp/ftp_client_ui_port.py): ft.ftp_state once a second while open.

- Peers: chosen from the client's key ring; "Peers ..." edits it (PeersDialog). Setting a peer or its secret is core
  only (RECHTE>FILETRANSFER-3): in the remote GUI those buttons are off, with the reason.
- Password field: only for a peer on the home network without a secret (F9); never on a radio way (the core
  refuses it too).
- Upload: in the core's own window any file of this computer (ft.ftp_put_path); in the remote GUI only a file of
  the core's FT send folder (F11, ft.ftp_put).
- Remote names are shown cleaned (the core's display); sizes and times as the server gave them (UTC).
"""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.ui_port.plain import thaw
from gui.guiMain import ui_access
from gui.guiToplevelBase import PoPTToplevel

EVERY_MS = 1000
COLS = ('name', 'size', 'time')


def fmt_size(size) -> str:
    try:
        size = int(size)
    except (TypeError, ValueError):
        return ''
    if size < 0:
        return ''
    for unit in ('B', 'KB', 'MB'):
        if size < 1024 or unit == 'MB':
            return f'{size} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1024.0
    return ''


def fmt_mtime(text) -> str:
    """ MLSD modify=YYYYMMDDHHMMSS -> 'YYYY-MM-DD HH:MM' (UTC); anything else as it is """
    text = str(text or '')
    if len(text) >= 12 and text[:12].isdigit():
        return f'{text[0:4]}-{text[4:6]}-{text[6:8]} {text[8:10]}:{text[10:12]}'
    return text


def parent_path(cwd: str) -> str:
    cwd = str(cwd or '/').rstrip('/')
    return cwd.rsplit('/', 1)[0] or '/'


class FtpClientWin(PoPTToplevel):
    def __init__(self, root_win, owner=None):
        PoPTToplevel.__init__(self, root_win, size=(900, 560))
        get = self._getTabStr
        self.title(get('ft_ftpc_title'))
        self._owner = owner or root_win
        self._remote = ui_access.remote(self._owner)
        self._peers = {}
        self._state = {}
        self._after = None
        self._shown_result = None

        main = ttk.Frame(self, padding=(10, 8))
        main.pack(fill=tk.BOTH, expand=True)
        row = ttk.Frame(main)
        row.pack(fill=tk.X)
        ttk.Label(row, text=get('ft_ftpc_peer')).pack(side=tk.LEFT)
        self._peer_var = tk.StringVar(self)
        self._peer_box = ttk.Combobox(row, textvariable=self._peer_var, state='readonly', width=34)
        self._peer_box.pack(side=tk.LEFT, padx=(6, 6))
        self._peer_box.bind('<<ComboboxSelected>>', lambda e: self._show_peer())
        self._btn_connect = ttk.Button(row, text=get('ft_ftpc_connect'), command=self._connect)
        self._btn_connect.pack(side=tk.LEFT)
        self._btn_close = ttk.Button(row, text=get('ft_ftpc_close'), command=lambda: self._call('ft.ftp_close'))
        self._btn_close.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(row, text=get('ft_ftpc_peers'), command=self._open_peers).pack(side=tk.RIGHT)
        self._phase_label = ttk.Label(row)
        self._phase_label.pack(side=tk.RIGHT, padx=(0, 12))

        row = ttk.Frame(main)
        row.pack(fill=tk.X, pady=(6, 0))
        self._login_label = ttk.Label(row)
        self._login_label.pack(side=tk.LEFT)
        self._pw_var = tk.StringVar(self)
        self._pw_entry = ttk.Entry(row, textvariable=self._pw_var, show='*', width=20)
        self._pw_entry.pack(side=tk.RIGHT)
        self._pw_label = ttk.Label(row, text=get('ft_ftpc_password'))
        self._pw_label.pack(side=tk.RIGHT, padx=(0, 6))

        row = ttk.Frame(main)
        row.pack(fill=tk.X, pady=(6, 0))
        self._cwd_label = ttk.Label(row)
        self._cwd_label.pack(side=tk.LEFT)
        self._btn_up = ttk.Button(row, text=get('ft_ftpc_up'), command=self._up)
        self._btn_up.pack(side=tk.RIGHT)

        frame = ttk.Frame(main)
        frame.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        self._tree = ttk.Treeview(frame, columns=COLS, show='headings', selectmode='browse', height=12)
        for col, head, width, stretch in (('name', 'ft_ftpc_col_name', 420, True),
                                          ('size', 'ft_ftpc_col_size', 100, False),
                                          ('time', 'ft_ftpc_col_time', 160, False)):
            self._tree.heading(col, text=get(head))
            self._tree.column(col, width=width, stretch=stretch)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self._tree.bind('<Double-1>', lambda e: self._open_entry())
        self._tree.bind('<<TreeviewSelect>>', lambda e: self._buttons())

        row = ttk.Frame(main)
        row.pack(fill=tk.X, pady=(6, 0))
        self._btn_get = ttk.Button(row, text=get('ft_ftpc_get'), command=lambda: self._get(False))
        self._btn_get.pack(side=tk.LEFT)
        self._btn_resume = ttk.Button(row, text=get('ft_ftpc_resume'), command=lambda: self._get(True))
        self._btn_resume.pack(side=tk.LEFT, padx=(6, 0))
        self._btn_put = ttk.Button(row, text=get('ft_ftpc_put'), command=self._put)
        self._btn_put.pack(side=tk.LEFT, padx=(6, 0))
        self._btn_del = ttk.Button(row, text=get('ft_ftpc_delete'), command=self._delete)
        self._btn_del.pack(side=tk.LEFT, padx=(6, 0))
        self._btn_abort = ttk.Button(row, text=get('ft_ftpc_abort'), command=lambda: self._call('ft.ftp_abort'))
        self._btn_abort.pack(side=tk.RIGHT)

        self._progress_label = ttk.Label(main)
        self._progress_label.pack(anchor='w', pady=(6, 0))
        self._result_label = ttk.Label(main, wraplength=860)
        self._result_label.pack(anchor='w')
        self._hint_label = ttk.Label(main, wraplength=860)
        self._hint_label.pack(anchor='w', pady=(4, 0))

        self.load_peers()
        self._tick()

    # ------------------------------------------------------------ core
    def _query(self, query: str, /, **args):
        got = ui_access.core_query(self._owner, query, **args)
        return thaw(got) if got is not None else None

    def _call(self, command: str, /, **args) -> int:
        """ positional only: the commands have an argument 'name' """
        return ui_access.core_call_then(self._owner, command, self._done, **args)

    def _done(self, ok, error):
        if not ok:
            self._say_error(error)

    def text_of(self, error) -> str:
        """ an error of the core as a text of the window (ft_ftpc_err_<key>), else as it came """
        error = str(error or '')
        for part in error.replace(':', ' ').split():
            if part.startswith('ft_ftpc_err_'):
                return self._getTabStr(part)
        return error

    def _say_error(self, error):
        try:
            self._result_label.configure(text=self.text_of(error))
        except tk.TclError:
            pass            # closed meanwhile

    # ------------------------------------------------------------ peers
    def load_peers(self):
        peers = self._query('ft.ftp_peers') or []
        self._peers = {p['name']: p for p in peers if isinstance(p, dict) and p.get('name')}
        names = sorted(self._peers)
        self._peer_box.configure(values=names)
        if self._peer_var.get() not in self._peers:
            self._peer_var.set(names[0] if names else '')
        self._show_peer()

    def _peer(self) -> dict:
        return self._peers.get(self._peer_var.get()) or {}

    def _show_peer(self):
        get, peer = self._getTabStr, self._peer()
        if not peer:
            self._login_label.configure(text=get('ft_ftpc_no_peers'))
        else:
            login = (get('ft_ftpc_login_key').format(peer['call']) if peer.get('secret_set')
                     else get('ft_ftpc_login_anon'))
            way = get('ft_ftpc_way_lan') if peer.get('way') == 'lan' else get('ft_ftpc_way_radio')
            self._login_label.configure(text=f"{peer['host']}:{peer['port']} · {way} · {login}")
        pw_ok = bool(peer) and peer.get('way') == 'lan' and not peer.get('secret_set')
        self._pw_entry.configure(state='normal' if pw_ok else 'disabled')
        if not pw_ok:
            self._pw_var.set('')
        self._hint_label.configure(text=get('ft_ftpc_hint_lan') if peer.get('way') == 'lan'
                                   else get('ft_ftpc_hint_radio'))
        self._buttons()

    def _open_peers(self):
        PeersDialog(self)

    # ------------------------------------------------------------ actions
    def _connect(self):
        peer = self._peer()
        if peer:
            self._shown_result = None
            self._call('ft.ftp_connect', name=peer['name'], password=self._pw_var.get())
            self._pw_var.set('')            # the password is not kept in the window

    def _selected(self) -> dict:
        sel = self._tree.selection()
        entries = {str(i): e for i, e in enumerate(self._state.get('entries') or [])}
        return entries.get(sel[0], {}) if sel else {}

    def _open_entry(self):
        entry = self._selected()
        if entry.get('dir'):
            cwd = self._state.get('cwd') or '/'
            self._call('ft.ftp_cwd', path=f"{cwd.rstrip('/')}/{entry['name']}")

    def _up(self):
        self._call('ft.ftp_cwd', path=parent_path(self._state.get('cwd')))

    def _get(self, resume: bool):
        entry = self._selected()
        if entry and not entry.get('dir'):
            self._call('ft.ftp_get', name=entry['name'], resume=resume)

    def _put(self):
        if self._remote:
            files = self._query('ft.ftp_send_files') or []
            if not files:
                self._say_error('ft_ftpc_err_send_empty')
                return
            SendPick(self, [f['name'] for f in files])
            return
        path = filedialog.askopenfilename(parent=self, title=self._getTabStr('ft_ftpc_put'))
        if path:
            self._call('ft.ftp_put_path', path=path)

    def put_name(self, name: str):
        self._call('ft.ftp_put', name=name)

    def _delete(self):
        entry = self._selected()
        if not entry or entry.get('dir'):
            return
        if messagebox.askokcancel(self._getTabStr('ft_ftpc_delete'),
                                  self._getTabStr('ft_ftpc_delete_q').format(entry['display']), parent=self):
            self._call('ft.ftp_delete', name=entry['name'])

    # ------------------------------------------------------------ refresh
    def _tick(self):
        try:
            state = self._query('ft.ftp_state')
            if state is not None:
                self.show_state(state)
            self._after = self.after(EVERY_MS, self._tick)
        except tk.TclError:
            self._after = None      # window closing

    def show_state(self, state: dict):
        get = self._getTabStr
        self._state = state
        phase = state.get('phase') or 'off'
        text = get(f'ft_ftpc_phase_{phase}')
        if phase != 'off' and state.get('login'):
            text += ' · ' + get(f"ft_ftpc_kind_{state['login']}")
        self._phase_label.configure(text=text)
        self._cwd_label.configure(text=get('ft_ftpc_folder').format(state.get('cwd') or '–'))
        rows = {str(i): ((('▸ ' if e.get('dir') else '') + str(e.get('display') or '')),
                         '' if e.get('dir') else fmt_size(e.get('size')), fmt_mtime(e.get('mtime')))
                for i, e in enumerate(state.get('entries') or [])}
        have = set(self._tree.get_children())
        for iid in have - set(rows):
            self._tree.delete(iid)
        for iid, values in rows.items():
            if iid in have:
                if tuple(self._tree.item(iid, 'values')) != tuple(str(v) for v in values):
                    self._tree.item(iid, values=values)
            else:
                self._tree.insert('', tk.END, iid=iid, values=values)
        if state.get('op') in ('get', 'put'):
            size = state.get('size', -1)
            self._progress_label.configure(text=get('ft_ftpc_progress').format(
                fmt_size(state.get('done', 0)), fmt_size(size) if size and size > 0 else '?'))
        else:
            self._progress_label.configure(text='')
        result = state.get('result') or {}
        if result and result != self._shown_result:
            self._shown_result = result
            self._result_label.configure(text=self.result_text(result))
        if state.get('note') == 'free_port' and phase != 'off':
            self._hint_label.configure(text=get('ft_ftpc_hint_free_port'))
        self._buttons()

    def result_text(self, result: dict) -> str:
        get = self._getTabStr
        if result.get('ok'):
            if result.get('op') == 'get':
                return get('ft_ftpc_done_get').format(result.get('file') or '')
            return get('ft_ftpc_done')
        if result.get('key'):
            text = get(f"ft_ftpc_err_{result['key']}")
        else:
            text = f"{result.get('code') or ''} {result.get('text') or ''}".strip() or get('ft_ftpc_err_failed')
        return get('ft_ftpc_failed').format(text)

    def _buttons(self):
        st = self._state or {}
        phase = st.get('phase') or 'off'
        ready = phase == 'ready'
        entry = self._selected()
        file_sel = ready and bool(entry) and not entry.get('dir')
        cwd = str(st.get('cwd') or '')
        for btn, on in ((self._btn_connect, phase == 'off' and bool(self._peer())), (self._btn_close, phase != 'off'),
                        (self._btn_up, ready and cwd not in ('', '/')), (self._btn_get, file_sel),
                        (self._btn_resume, file_sel), (self._btn_put, ready and cwd.upper().startswith('/UPLOAD')),
                        (self._btn_del, file_sel and cwd.upper().startswith('/UPLOAD')),
                        (self._btn_abort, st.get('op') in ('get', 'put'))):
            btn.configure(state='normal' if on else 'disabled')

    def destroy_win(self):
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass        # already gone
            self._after = None
        PoPTToplevel.destroy_win(self)


class SendPick(tk.Toplevel):
    """ F11: the remote GUI picks a file of the core's FT send folder """
    def __init__(self, win, names):
        super().__init__(win)
        self._win = win
        get = win._getTabStr
        self.title(get('ft_ftpc_put'))
        self.transient(win)
        ttk.Label(self, text=get('ft_ftpc_send_pick'), padding=(10, 8)).pack(anchor='w')
        self._list = tk.Listbox(self, height=min(12, max(3, len(names))), width=50)
        for name in names:
            self._list.insert(tk.END, name)
        self._list.pack(fill=tk.BOTH, expand=True, padx=10)
        row = ttk.Frame(self, padding=(10, 8))
        row.pack(fill=tk.X)
        ttk.Button(row, text=get('ft_ftpc_put'), command=self._ok).pack(side=tk.RIGHT)
        ttk.Button(row, text=get('ft_ftpc_cancel'), command=self.destroy).pack(side=tk.RIGHT, padx=(0, 6))

    def _ok(self):
        sel = self._list.curselection()
        if sel:
            self._win.put_name(self._list.get(sel[0]))
        self.destroy()


class PeersDialog(tk.Toplevel):
    """ the client's key ring: name, address, port, login call, "code without challenge"; the secret is pasted
        once and never shown again. Core only (RECHTE>FILETRANSFER-3): in the remote GUI only the list """
    def __init__(self, win):
        super().__init__(win)
        self._win = win
        get = win._getTabStr
        self.title(get('ft_ftpc_peers'))
        self.transient(win)
        local = not win._remote
        main = ttk.Frame(self, padding=(10, 8))
        main.pack(fill=tk.BOTH, expand=True)
        cols = ('name', 'addr', 'call', 'way', 'key')
        self._tree = ttk.Treeview(main, columns=cols, show='headings', selectmode='browse', height=7)
        for col, head, width in (('name', 'ft_ftpc_f_name', 160), ('addr', 'ft_ftpc_f_addr', 160),
                                 ('call', 'ft_ftpc_f_call', 90), ('way', 'ft_ftpc_f_way', 90),
                                 ('key', 'ft_ftpc_f_key', 110)):
            self._tree.heading(col, text=get(head))
            self._tree.column(col, width=width, stretch=col == 'name')
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind('<<TreeviewSelect>>', lambda e: self._fill())
        form = ttk.Frame(main)
        form.pack(fill=tk.X, pady=(8, 0))
        self._vars = {}
        for n, (key, label, width) in enumerate((('name', 'ft_ftpc_f_name', 22), ('host', 'ft_ftpc_f_host', 16),
                                                 ('port', 'ft_ftpc_f_port', 6), ('call', 'ft_ftpc_f_call', 8))):
            ttk.Label(form, text=get(label)).grid(row=0, column=2 * n, sticky='w', padx=(0 if n == 0 else 8, 4))
            var = tk.StringVar(self)
            ttk.Entry(form, textvariable=var, width=width, state='normal' if local else 'disabled').grid(
                row=0, column=2 * n + 1, sticky='w')
            self._vars[key] = var
        self._cwc = tk.BooleanVar(self)
        ttk.Checkbutton(main, text=get('ft_ftpc_f_cwc'), variable=self._cwc,
                        state='normal' if local else 'disabled').pack(anchor='w', pady=(6, 0))
        row = ttk.Frame(main)
        row.pack(fill=tk.X, pady=(8, 0))
        state = 'normal' if local else 'disabled'
        for key, cmd in (('ft_ftpc_save', self._save), ('ft_ftpc_remove', self._remove),
                         ('ft_ftpc_key_set', self._key_set), ('ft_ftpc_key_delete', self._key_delete)):
            ttk.Button(row, text=get(key), command=cmd, state=state).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(row, text=get('ft_ftpc_cancel'), command=self.destroy).pack(side=tk.RIGHT)
        self._msg = ttk.Label(main, wraplength=640,
                              text='' if local else get('ft_ftpc_peers_core_only'))
        self._msg.pack(anchor='w', pady=(6, 0))
        self._show()

    def _show(self):
        get = self._win._getTabStr
        self._tree.delete(*self._tree.get_children())
        for name in sorted(self._win._peers):
            p = self._win._peers[name]
            self._tree.insert('', tk.END, iid=name, values=(
                name, f"{p['host']}:{p['port']}", p.get('call') or '–',
                get('ft_ftpc_way_lan') if p.get('way') == 'lan' else get('ft_ftpc_way_radio'),
                (p.get('key_set') or get('ft_ftpc_yes')) if p.get('secret_set') else '–'))

    def _fill(self):
        sel = self._tree.selection()
        p = self._win._peers.get(sel[0]) if sel else None
        if p:
            for key in ('name', 'host', 'port', 'call'):
                self._vars[key].set(str(p.get(key) or ''))
            self._cwc.set(bool(p.get('code_without_challenge')))

    def _after_change(self, ok, error):
        if not ok:
            self._msg.configure(text=self._win.text_of(error))
            return
        self._msg.configure(text=self._win._getTabStr('ft_ftpc_done'))
        self._win.load_peers()
        self._show()

    def _send(self, command, /, **args):
        ui_access.core_call_then(self._win._owner, command, self._after_change, **args)

    def _save(self):
        v = {k: var.get().strip() for k, var in self._vars.items()}
        try:
            port = int(v['port'])
        except ValueError:
            self._msg.configure(text=self._win._getTabStr('ft_ftpc_err_port'))
            return
        if self._cwc.get() and not messagebox.askokcancel(self._win._getTabStr('ft_ftpc_peers'),
                                                          self._win._getTabStr('ft_ftpc_cwc_warn'), parent=self):
            self._cwc.set(False)
        self._send('ft.ftp_peer_set', name=v['name'], host=v['host'], port=port, call=v['call'],
                   without_challenge=bool(self._cwc.get()))

    def _name(self) -> str:
        sel = self._tree.selection()
        return sel[0] if sel else self._vars['name'].get().strip()

    def _remove(self):
        name = self._name()
        if name and messagebox.askokcancel(self._win._getTabStr('ft_ftpc_peers'),
                                           self._win._getTabStr('ft_ftpc_remove_q').format(name), parent=self):
            self._send('ft.ftp_peer_delete', name=name)

    def _key_set(self):
        name = self._name()
        if not name:
            return
        from gui.gui_classes.guiCL_ask import ask_string
        text = ask_string(self._win._getTabStr('ft_ftpc_key_set'),
                          self._win._getTabStr('ft_ftpc_key_q').format(name), show='*', parent=self, maxlen=128)
        if text:
            self._send('ft.ftp_key_set', name=name, secret=text)

    def _key_delete(self):
        name = self._name()
        if name:
            self._send('ft.ftp_key_delete', name=name)
