"""
Send dialog (DEV-FileTransfer S6, SKIZZE_FT_GUI section 2; style checked by DEV-GUI, GUI>FILETRANSFER-1).

The connection is taken when the window opens (PRIO 28: a channel switch later must not redirect the files).
Several files, protocol 'automatic' (DIDADIT if the station announced it, else AutoBIN) or a fixed one,
send pause, rough duration from the baud rate of the port. OK puts one FileTransport per file into the queue
of that connection, each file once; the files are read in a worker thread (load_async), never in the Tk thread.
'Pack as ZIP' (F5.5, off when the window opens): all files as one archive (ax25_ft/ft_zip), one FileTransport.
R47: the window watches its link (link_alive) and checks every listed file again on OK (empty, gone).
"""
import os
import tkinter as tk
from tkinter import filedialog as fd
from tkinter import ttk

from ax25.ax25_ft import ft_zip
from ax25.ax25_ft.ax25FileTransfer import FileTransport, YAPP_MODES
from cfg.constant import FT_MODES
from gui.ft import ft_view
from gui.ft.ft_rowtip import RowTip
from gui.ft.ft_tkfont import text_width
from gui.guiToplevelBase import PoPTToplevel
from gui.settings.port_settings.common import show_state

AUTO = 'auto'
LINK_WATCH_MS = 1000


def file_size(path: str):
    """ size in bytes or None (unreadable / not a file) - a stat, no read """
    try:
        return os.path.getsize(path) if os.path.isfile(path) and os.access(path, os.R_OK) else None
    except (OSError, ValueError):
        return None


def usable(conn) -> bool:
    """ a connection files can be queued on: not bound to an external program (TNC emulation, app_bind) """
    return conn is not None and hasattr(conn, 'ft_queue') and getattr(conn, 'app_bind', None) is None


# L2 states of a link that is gone or going (ax25_L3_StateTab: 0 end, 1 free, 4 release)
_GONE_STATES = (0, 1, 4)


def link_alive(conn) -> bool:
    """ R47 F1: the connection still carries data. After a disconnect the object lives on (the dialog holds it)
        and keeps an ft_queue that nothing reads any more; files put there were lost without a word. """
    if not usable(conn):
        return False
    if getattr(conn, '_cleaned_up', False) is True or getattr(conn, '_await_disco', False) is True:
        return False
    is_disco = getattr(conn, 'is_disco', None)         # NET/ROM L4 session
    if callable(is_disco) and is_disco() is True:
        return False
    state = getattr(conn, 'l3_state_id', None)
    return not (isinstance(state, int) and state in _GONE_STATES)


def queue_files(conn, ft_objs) -> int:
    """ append to conn.ft_queue what is not in it yet; number appended (0 if the link is gone) """
    if not link_alive(conn):
        return 0
    added = 0
    for ft in ft_objs:
        if ft is not None and not getattr(ft, 'e', True) and ft not in conn.ft_queue:
            conn.ft_queue.append(ft)
            added += 1
    return added


def mark_yapp_batch(ft_objs) -> bool:
    """ several YAPP files of one send: one YAPP transfer (SI once, HD per file, ET after the last; F3.4) """
    objs = [ft for ft in ft_objs if ft is not None and getattr(ft, 'param_protocol', '') in YAPP_MODES]
    if len(objs) < 2 or len(objs) != len(ft_objs):
        return False
    token = object()
    for ft in objs:
        ft.yapp_batch = token
    return True


class FileSend(PoPTToplevel):
    def __init__(self, root_win):
        PoPTToplevel.__init__(self, root_win, size=(720, 470), resizable=(True, True), manager_attr='FileSend_win')
        self.conn = root_win.get_conn() or None
        self._files = {}                # iid -> (path, size or None)
        self.FileOBJ = None             # last queued (old name, kept for callers)
        call, _direct = ft_view.peer(self.conn) if self.conn is not None else ('-', False)
        ch = getattr(self.conn, 'ch_index', '-') if self.conn is not None else '-'
        self.title(self._getTabStr('ft_send_title').format(call, ch))

        main = ttk.Frame(self, padding=(10, 8))
        main.pack(fill=tk.BOTH, expand=True)
        self._msg = ttk.Label(main, wraplength=680, justify='left')
        self._msg.pack(anchor='w')

        files = ttk.LabelFrame(main, text=self._getTabStr('ft_send_files'), padding=(8, 6))
        files.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        # the buttons are packed first: they keep their text width, the list takes the rest (GUI>FILETRANSFER-2)
        side = ttk.Frame(files)
        side.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 0))
        self._add_btn = ttk.Button(side, text=self._getTabStr('ft_btn_add'), command=self._select_files)
        self._add_btn.pack(fill=tk.X)
        ttk.Button(side, text=self._getTabStr('ft_btn_remove'), command=self._remove_files).pack(fill=tk.X,
                                                                                                pady=(4, 0))
        self._tree = ttk.Treeview(files, columns=('file', 'size'), show='headings', height=5, selectmode='extended')
        self._tree.heading('file', text=self._getTabStr('ft_col_file'))
        self._tree.heading('size', text=self._getTabStr('ft_col_size'))
        self._tree.column('file', width=300, minwidth=120, stretch=True)
        self._tree.column('size', width=text_width(self, (self._getTabStr('ft_col_size'),
                                                          ft_view.fmt_size(1023 * 1024 * 1024, self._getTabStr)),
                                                   90),
                          stretch=False, anchor='e')
        self._tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # only the file name in the list, the whole path as the row's tooltip (GUI>FILETRANSFER-2 KANN-3)
        self._row_tip = RowTip(self._tree, self.path_of)

        proto = ttk.LabelFrame(main, text=self._getTabStr('ft_send_proto'), padding=(8, 6))
        proto.pack(fill=tk.X, pady=(8, 0))
        auto_proto, why = ft_view.auto_protocol(self.conn)
        self._auto_proto = auto_proto
        self.protocol_var = tk.StringVar(self, value=AUTO)
        ttk.Radiobutton(proto, variable=self.protocol_var, value=AUTO, command=self._change_settings,
                        text=f"{self._getTabStr('ft_proto_auto').format(auto_proto)}  {self._getTabStr(why)}"
                        ).grid(row=0, column=0, columnspan=len(FT_MODES), sticky='w')
        for col, mode in enumerate(FT_MODES):
            ttk.Radiobutton(proto, variable=self.protocol_var, value=mode, text=mode,
                            command=self._change_settings).grid(row=1, column=col, sticky='w', padx=(0, 10))

        opts = ttk.Frame(main)
        opts.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(opts, text=self._getTabStr('send_if_free')).pack(side=tk.LEFT)
        self.wait_tx_var = tk.StringVar(self, value='0')
        ttk.Spinbox(opts, from_=0, to=360, increment=5, width=4, textvariable=self.wait_tx_var,
                    command=self._change_settings).pack(side=tk.LEFT, padx=(6, 2))
        ttk.Label(opts, text='s').pack(side=tk.LEFT)
        self.zip_var = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(opts, text=self._getTabStr('ft_send_zip'), variable=self.zip_var,
                        command=self._change_settings).pack(side=tk.LEFT, padx=(20, 0))
        self._estimate = ttk.Label(main)
        self._estimate.pack(anchor='w', pady=(6, 0))

        btns = ttk.Frame(main)
        btns.pack(fill=tk.X, pady=(10, 0))
        self._ok_btn = ttk.Button(btns, text=self._getTabStr('ft_btn_send_go'), command=self._ok_btn_cmd)
        self._ok_btn.pack(side=tk.LEFT)
        ttk.Button(btns, text=self._getTabStr('ft_btn_cancel'), command=self._chancel_btn_cmd).pack(side=tk.RIGHT)

        if self.conn is None:
            show_state(self._msg, 'down', self._getTabStr('ft_send_no_conn'))
            self._add_btn.configure(state='disabled')
        elif not usable(self.conn):
            show_state(self._msg, 'down', self._getTabStr('ft_send_app_bind'))
            self._add_btn.configure(state='disabled')
        self._change_settings()
        self._watch_id = self.after(LINK_WATCH_MS, self._watch_link) if usable(self.conn) else None

    # ---------------------------------------------------------------- files
    def _select_files(self):
        try:
            names = fd.askopenfilenames(title=self._getTabStr('ft_btn_add'), initialdir='data/', parent=self)
        except tk.TclError:
            return
        for path in names or ():
            self.add_file(path)
        self._change_settings()

    def add_file(self, path: str):
        if not path or any(p == path for p, _s in self._files.values()):
            return
        size = file_size(path)
        if size is None:
            show_state(self._msg, 'down', self._getTabStr('ft_send_unreadable').format(os.path.basename(path)))
            return
        if not size:            # R47 F2: an empty file is never sent (the transfer would end with an error)
            show_state(self._msg, 'down', self._getTabStr('ft_send_empty').format(os.path.basename(path)))
            return
        iid = self._tree.insert('', tk.END, values=(os.path.basename(path) or path,
                                                    ft_view.fmt_size(size, self._getTabStr)))
        self._files[iid] = (path, size)

    def path_of(self, iid) -> str:
        """ whole path of a row in the list ('' if there is none) """
        return self._files.get(iid, ('', None))[0]

    def _remove_files(self):
        for iid in self._tree.selection():
            self._files.pop(iid, None)
            self._tree.delete(iid)
        self._change_settings()

    # ---------------------------------------------------------------- settings
    def chosen_protocol(self) -> str:
        value = self.protocol_var.get()
        return self._auto_proto if value == AUTO else value

    def _get_wait(self) -> int:
        try:
            return max(0, int(self.wait_tx_var.get()))
        except (tk.TclError, ValueError):
            return 0

    def _change_settings(self, event=None):
        total = sum(s or 0 for _p, s in self._files.values())
        baud = ft_view.port_baud(self.conn)
        secs = ft_view.estimate_seconds(total, baud)
        text = self._getTabStr('ft_send_estimate').format(baud, ft_view.fmt_secs(secs)) if secs is not None \
            else self._getTabStr('ft_send_estimate_none')
        if self._files and self.chosen_protocol() == 'Text':
            text += '\n' + self._getTabStr('ft_send_text_warn')
        if self._files and self._zip_wanted():
            text += '\n' + self._getTabStr('ft_send_zip_as').format(ft_zip.zip_name(self._paths()))
        self._estimate.configure(text=text if self._files else '')
        self._ok_btn.configure(state='normal' if self._files and link_alive(self.conn) else 'disabled')

    def _zip_wanted(self) -> bool:
        var = getattr(self, 'zip_var', None)
        try:
            return bool(var.get()) if var is not None else False
        except tk.TclError:
            return False

    def _paths(self) -> list:
        return [path for path, _size in self._files.values()]

    # ---------------------------------------------------------------- OK / cancel
    def _new_file_obj(self, path: str):
        return FileTransport(filename=path, protocol=self.chosen_protocol(), connection=self.conn,
                             tx_wait=self._get_wait(), direction='TX', load_async=True)

    def _new_zip_obj(self, paths: list):
        """ one FileTransport for all files, packed in its load worker """
        return FileTransport(filename=ft_zip.zip_name(paths), protocol=self.chosen_protocol(), connection=self.conn,
                             tx_wait=self._get_wait(), direction='TX', zip_paths=paths)

    def _bad_files(self) -> list:
        """ R47 F2: names of listed files that are gone, unreadable or empty now (a stat each, no read) """
        return [os.path.basename(path) or path for path in FileSend._paths(self) if not file_size(path)]

    def _ok_btn_cmd(self):
        objs = []
        paths = FileSend._paths(self)
        # R47 F1: the link went while the dialog was open - say so before anything is built
        if not link_alive(self.conn):
            show_state(self._msg, 'down', self._getTabStr('ft_send_link_gone'))
            return
        # R47 F2: a file deleted or emptied after it was listed - name it (before: 'connection gone', or the
        # file was dropped without a word while the others were sent)
        bad = FileSend._bad_files(self)
        if bad:
            show_state(self._msg, 'down', self._getTabStr('ft_send_files_bad').format(', '.join(bad)))
            return
        if FileSend._zip_wanted(self):
            error = ft_zip.check(paths)         # a stat per file, no read
            if error:
                show_state(self._msg, 'down', self._getTabStr('ft_send_zip_error').format(error))
                return
            groups = [self._new_zip_obj(paths)]
        else:
            groups = [self._new_file_obj(path) for path in paths]
            mark_yapp_batch(groups)
        for ft in groups:
            if not ft.e:
                ft.ft_init()
            objs.append(ft)
        if objs:
            self.FileOBJ = objs[-1]
        # PRIO 28: the connection of the window, not the channel shown now
        if objs and not queue_files(self.conn, objs):
            # the link went while the dialog was open: say so, the dialog and its file list stay
            # (CLEANUP>FILETRANSFER-3; before, it closed without a word)
            show_state(self._msg, 'down', self._getTabStr('ft_send_link_gone'))
            return
        self._files.clear()
        self.destroy_win()

    def _chancel_btn_cmd(self):
        self.destroy_win()

    # ---------------------------------------------------------------- link watch
    def _watch_link(self):
        """ R47 F1: the link went while the dialog is open - say so at once, OK off, the list stays. Own timer:
            the send dialog is not one of the windows the main tasker calls. """
        self._watch_id = None
        if not link_alive(self.conn):
            show_state(self._msg, 'down', self._getTabStr('ft_send_link_gone'))
            self._add_btn.configure(state='disabled')
            self._change_settings()
            return
        self._watch_id = self.after(LINK_WATCH_MS, self._watch_link)

    def destroy_win(self):
        watch = getattr(self, '_watch_id', None)
        if watch is not None:
            self._watch_id = None
            try:
                self.after_cancel(watch)
            except tk.TclError:
                pass        # timer already gone with the window
        PoPTToplevel.destroy_win(self)

    def tasker(self):
        pass
