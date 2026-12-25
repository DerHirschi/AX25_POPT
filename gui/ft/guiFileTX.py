"""
Send dialog (DEV-FileTransfer S6, SKIZZE_FT_GUI section 2; style checked by DEV-GUI, GUI>FILETRANSFER-1).

Fern-GUI S2 (R58): the dialog reaches the core only through the facade of the main window (gui/guiMain/ui_access):
    query   ft_offer(ch_id)     peer, usable / alive, automatic protocol and why, baud of the port
    command ft.send(...)        OK: the core queues the files on that channel's connection (core/ui_port/ft_port.py)
The channel is taken when the window opens (PRIO 28: a channel switch later must not redirect the files).
Several files, protocol 'automatic' (DIDADIT if the station announced it, else AutoBIN) or a fixed one,
send pause, rough duration from the baud rate of the port. The core puts one FileTransport per file into the queue
of that connection, each file once, read in its load worker. 'Pack as ZIP' (F5.5, off when the window opens): all
files as one archive (ax25_ft/ft_zip), one FileTransport.
R47: the window watches its link (ft_offer alive) and checks every listed file again on OK (empty, gone); the core
checks them once more and answers with the dialog's string key.
"""
import os
import tkinter as tk
from tkinter import filedialog as fd
from tkinter import ttk

import ax25.ax25_ft.ft_zip as ft_zip          # pure (IMPORT_PURE): the scan sees the module, not the package
from cfg.constant import FT_MODES
from gui.ft import ft_view
from gui.ft.ft_rowtip import RowTip
from gui.ft.ft_tkfont import text_width
from gui.guiMain import ui_access
from gui.guiToplevelBase import PoPTToplevel
from gui.settings.port_settings.common import show_state

AUTO = 'auto'
LINK_WATCH_MS = 1000
# string keys the core answers a refused ft.send with ('key' or 'key: detail'), shown as the dialog showed them
SEND_ERRORS = ('ft_send_no_conn', 'ft_send_app_bind', 'ft_send_link_gone', 'ft_send_files_bad', 'ft_send_zip_error')


def file_size(path: str):
    """ size in bytes or None (unreadable / not a file) - a stat, no read """
    try:
        return os.path.getsize(path) if os.path.isfile(path) and os.access(path, os.R_OK) else None
    except (OSError, ValueError):
        return None


def error_key(error) -> tuple:
    """ ('ft_send_files_bad', 'a, b') from the core's answer; ('', text) for anything else """
    text = str(error or '')
    key, _sep, detail = text.partition(': ')
    return (key, detail) if key in SEND_ERRORS else ('', text)


class FileSend(PoPTToplevel):
    def __init__(self, root_win):
        PoPTToplevel.__init__(self, root_win, size=(720, 470), resizable=(True, True), manager_attr='FileSend_win')
        self._main_win = root_win
        try:
            self.ch_id = int(getattr(root_win, 'channel_index', 0) or 0)
        except (TypeError, ValueError):
            self.ch_id = 0
        self._files = {}                # iid -> (path, size or None)
        self._job = 0                   # ft.send sent, its answer not here yet
        self.offer = self._ask_offer()  # None: no connection on the channel (or no core)
        call = self.offer.get('peer', '-') if self.offer else '-'
        self.title(self._getTabStr('ft_send_title').format(call, self.ch_id if self.offer else '-'))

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
        auto_proto = str(self.offer.get('auto_protocol', 'AutoBin')) if self.offer else 'AutoBin'
        why = str(self.offer.get('why', 'ft_proto_auto_why_bin')) if self.offer else 'ft_proto_auto_why_bin'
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

        if self.offer is None:
            show_state(self._msg, 'down', self._getTabStr('ft_send_no_conn'))
            self._add_btn.configure(state='disabled')
        elif not self.offer.get('usable'):
            show_state(self._msg, 'down', self._getTabStr('ft_send_app_bind'))
            self._add_btn.configure(state='disabled')
        self._change_settings()
        self._watch_id = self.after(LINK_WATCH_MS, self._watch_link) if self._usable() else None

    # ---------------------------------------------------------------- core (facade)
    def _ask_offer(self):
        """ ft_offer of the window's channel: a dict, None without a connection or a core """
        got = ui_access.core_query(self._main_win, 'ft_offer', ch_id=self.ch_id) if self.ch_id else None
        return dict(got) if got else None

    def _usable(self) -> bool:
        return bool(self.offer and self.offer.get('usable'))

    def _alive(self) -> bool:
        return bool(self._usable() and self.offer.get('alive'))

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
        try:
            baud = int(self.offer.get('baud', 0) or 0) if self.offer else 0
        except (TypeError, ValueError):
            baud = 0
        secs = ft_view.estimate_seconds(total, baud)
        text = self._getTabStr('ft_send_estimate').format(baud, ft_view.fmt_secs(secs)) if secs is not None \
            else self._getTabStr('ft_send_estimate_none')
        if self._files and self.chosen_protocol() == 'Text':
            text += '\n' + self._getTabStr('ft_send_text_warn')
        if self._files and self._zip_wanted():
            text += '\n' + self._getTabStr('ft_send_zip_as').format(ft_zip.zip_name(self._paths()))
        self._estimate.configure(text=text if self._files else '')
        self._ok_btn.configure(state='normal' if self._files and self._alive() and not self._job else 'disabled')

    def _zip_wanted(self) -> bool:
        var = getattr(self, 'zip_var', None)
        try:
            return bool(var.get()) if var is not None else False
        except tk.TclError:
            return False

    def _paths(self) -> list:
        return [path for path, _size in self._files.values()]

    # ---------------------------------------------------------------- OK / cancel
    def _bad_files(self) -> list:
        """ R47 F2: names of listed files that are gone, unreadable or empty now (a stat each, no read) """
        return [os.path.basename(path) or path for path in FileSend._paths(self) if not file_size(path)]

    def _ok_btn_cmd(self):
        if self._job:
            return                          # the core has the files already, its answer is on the way
        paths = FileSend._paths(self)
        # R47 F1: the link went while the dialog was open - say so before anything is sent
        if not self._alive():
            show_state(self._msg, 'down', self._getTabStr('ft_send_link_gone'))
            return
        # R47 F2: a file deleted or emptied after it was listed - name it
        bad = FileSend._bad_files(self)
        if bad:
            show_state(self._msg, 'down', self._getTabStr('ft_send_files_bad').format(', '.join(bad)))
            return
        zip_wanted = FileSend._zip_wanted(self)
        if zip_wanted:
            error = ft_zip.check(paths)         # a stat per file, no read
            if error:
                show_state(self._msg, 'down', self._getTabStr('ft_send_zip_error').format(error))
                return
        if not paths:
            return
        # PRIO 28: the channel of the window, not the one shown now
        self._job = ui_access.core_call_then(self._main_win, 'ft.send', self._sent, ch_id=self.ch_id, paths=paths,
                                             protocol=self.chosen_protocol(), zip=zip_wanted,
                                             tx_wait=self._get_wait())
        if not self._job:
            show_state(self._msg, 'down', self._getTabStr('ft_send_no_conn'))
            return
        self._change_settings()

    def _sent(self, ok: bool, error=''):
        """ the core's answer to ft.send (Tk thread): closed when queued, else its reason; the list stays """
        self._job = 0
        if ok:
            self._files.clear()
            self.destroy_win()
            return
        key, detail = error_key(error)
        text = self._getTabStr(key).format(detail) if key else self._getTabStr('ft_send_failed').format(detail)
        show_state(self._msg, 'down', text)
        try:
            self._change_settings()
        except tk.TclError:
            pass                            # the window was closed meanwhile

    def _chancel_btn_cmd(self):
        self.destroy_win()

    # ---------------------------------------------------------------- link watch
    def _watch_link(self):
        """ R47 F1: the link went while the dialog is open - say so at once, OK off, the list stays. Own timer:
            the send dialog is not one of the windows the main tasker calls. """
        self._watch_id = None
        self.offer = self._ask_offer() or (dict(self.offer, alive=False) if self.offer else None)
        if not self._alive():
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
