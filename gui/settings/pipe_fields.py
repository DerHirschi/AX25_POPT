"""
Pipe fields of the gap audit U7 (DEV-GUI-2, KOORDINATION>GUI-2-30), shared by the pipe tool window and the pipe
page of the station settings:
- U7-3 line ends (pipe_parm_line_mode), buffer per direction (pipe_be_queue_kib), receive file limit
  (pipe_parm_rx_max_kib)
- U7-4 'Reconnect after a loss' (pipe_be_reinit_conn): a pipe on a link, backend TCP client or serial
- U7-5 the folder of the pipe files data/pipe/<port>-<call>/ (core/pipe/paths.py): named under the file fields,
  the file dialog starts there and a chosen file in it is stored by its name

The station settings build a new pipe config on save: they take these values from the stored one when the
page has no field for them (keep_stored), so a save never resets them.
"""
import os
import tkinter as tk
from tkinter import ttk

from cfg.constant import CFG_data_path
from cfg.pipe_cfg import LIMITS, LINE_MODES
from gui.gui_classes.guiCL_info import info_icon

LINE_KEYS = {'raw': 'pipe_line_raw', 'text': 'pipe_line_text'}
REINIT_BACKENDS = ('tcp-client', 'serial')      # the backends that can reconnect (core/pipe/runtime.make_backend)
FIELD_KEYS = ('pipe_parm_line_mode', 'pipe_be_queue_kib', 'pipe_parm_rx_max_kib', 'pipe_be_reinit_conn')
DEFAULTS = {'pipe_parm_line_mode': 'raw', 'pipe_be_queue_kib': 64, 'pipe_parm_rx_max_kib': 10240,
            'pipe_be_reinit_conn': False}


def line_mode_labels(tr) -> list:
    """ [(mode, label)] in the order of the combobox """
    return [(mode, tr(LINE_KEYS[mode])) for mode in LINE_MODES]


def _number(text, key) -> int:
    """ int within LIMITS[key]; ValueError for text that is no number or out of range (shown by the caller) """
    low, high = LIMITS[key]
    value = int(str(text).strip())
    if not low <= value <= high:
        raise ValueError(f'{value} ({low}-{high})')
    return value


def pipe_folder(port, call, data_path=CFG_data_path) -> str:
    """ 'data/pipe/<port>-<call>/' of a pipe, '' without a usable call (core/pipe/paths.pipe_dir rule) """
    from core.pipe.paths import pipe_id_ok, PIPE_SUBDIR
    call = str(call or '').strip().upper()
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = -1
    pipe_id = f'{port}-{call}' if call else ''
    if not pipe_id or not pipe_id_ok(pipe_id):
        return ''
    return os.path.join(str(data_path), PIPE_SUBDIR, pipe_id) + os.sep


def stored_name(path: str, folder: str) -> str:
    """ a chosen file inside the pipe folder is stored by its name relative to the folder (paths.resolve),
        any other path as it is - the PipeManager says on save whether it may be used """
    if not path or not folder:
        return path or ''
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(folder))
    except ValueError:                  # other drive (Windows)
        return path
    if rel == os.curdir or rel.startswith(os.pardir):
        return path
    return rel


def dialog_dir(folder: str) -> str:
    """ start folder of the file dialog: the pipe folder (made with 0700 as core/pipe does), else data/ """
    if folder:
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            return folder
        except OSError:
            pass
    return CFG_data_path


def keep_stored(new_cfg: dict, old_cfg: dict, keys=FIELD_KEYS):
    """ the values of keys from the stored config into a newly built one (absent: the default stays) """
    for key in keys:
        if old_cfg and key in old_cfg:
            new_cfg[key] = old_cfg[key]
    return new_cfg


class PipeFlowFields:
    """ line ends and buffer (U7-3) in a frame of their own """

    def __init__(self, parent, tr, cfg: dict, compact: bool = False):
        """ compact: both fields in one row (station pipe page: its height is short) """
        self._tr = tr
        self._labels = line_mode_labels(tr)
        self.frame = ttk.Frame(parent)
        self.error_label = tr('pipe_queue_kib')
        mode = cfg.get('pipe_parm_line_mode', DEFAULTS['pipe_parm_line_mode'])
        label = dict(self._labels).get(mode, self._labels[0][1])
        self.line_var = tk.StringVar(self.frame, value=label)
        self.queue_var = tk.StringVar(self.frame, value=str(cfg.get('pipe_be_queue_kib',
                                                                    DEFAULTS['pipe_be_queue_kib'])))
        ttk.Label(self.frame, text=tr('pipe_line_mode') + ':').grid(row=0, column=0, sticky='w', padx=8, pady=4)
        self.line_box = ttk.Combobox(self.frame, textvariable=self.line_var, state='readonly', width=30,
                                     values=[text for _mode, text in self._labels])
        self.line_box.grid(row=0, column=1, sticky='w', padx=8, pady=4)
        info_icon(self.frame, tr('pipe_line_hint')).grid(row=0, column=2, sticky='w')
        low, high = LIMITS['pipe_be_queue_kib']
        row, col = (0, 3) if compact else (1, 0)
        ttk.Label(self.frame, text=tr('pipe_queue_kib') + ':').grid(row=row, column=col, sticky='w',
                                                                    padx=(20 if compact else 8, 8), pady=4)
        self.queue_box = ttk.Spinbox(self.frame, from_=low, to=high, increment=4, width=7,
                                     textvariable=self.queue_var)
        self.queue_box.grid(row=row, column=col + 1, sticky='w', padx=8, pady=4)
        info_icon(self.frame, tr('pipe_queue_hint').format(low, high)).grid(row=row, column=col + 2, sticky='w')

    def apply(self, cfg: dict):
        """ into cfg; ValueError for a buffer that is no number or out of range """
        cfg['pipe_parm_line_mode'] = {text: mode for mode, text in self._labels}.get(self.line_var.get(), 'raw')
        cfg['pipe_be_queue_kib'] = _number(self.queue_var.get(), 'pipe_be_queue_kib')


class PipeRxLimitField:
    """ receive file limit (U7-3), a row of the file frame """

    def __init__(self, parent, tr, cfg: dict, row: int = 0, side: str = ''):
        """ side: packed into parent (one row with the folder, station page) instead of a grid row """
        self.error_label = tr('pipe_rx_max_kib')
        self.var = tk.StringVar(parent, value=str(cfg.get('pipe_parm_rx_max_kib',
                                                          DEFAULTS['pipe_parm_rx_max_kib'])))
        low, high = LIMITS['pipe_parm_rx_max_kib']
        box = ttk.Frame(parent)
        if side:
            box.pack(side=side, padx=(0, 20))
        else:
            box.grid(row=row, column=0, columnspan=3, sticky='w', padx=8, pady=4)
        ttk.Label(box, text=tr('pipe_rx_max_kib') + ':').pack(side='left')
        self.spin = ttk.Spinbox(box, from_=low, to=high, increment=1024, width=9, textvariable=self.var)
        self.spin.pack(side='left', padx=(8, 0))
        info_icon(box, tr('pipe_rx_max_hint').format(low, high)).pack(side='left', padx=(6, 0))

    def apply(self, cfg: dict):
        cfg['pipe_parm_rx_max_kib'] = _number(self.var.get(), 'pipe_parm_rx_max_kib')


class PipeReinitField:
    """ 'Reconnect after a loss' (U7-4): shown for TCP client and serial, usable for a pipe on a link """

    def __init__(self, parent, tr, cfg: dict, on_link: bool):
        self.on_link = bool(on_link)
        self.var = tk.BooleanVar(parent, value=bool(cfg.get('pipe_be_reinit_conn', False)))
        self.frame = ttk.Frame(parent)
        self.check = ttk.Checkbutton(self.frame, text=tr('pipe_reinit'), variable=self.var)
        self.check.pack(side='left')
        info_icon(self.frame, tr('pipe_reinit_hint')).pack(side='left', padx=(6, 0))
        if not self.on_link:
            self.check.configure(state='disabled')     # UI pipes always reconnect (pipe_manager)

    def show_for(self, backend: str) -> bool:
        return backend in REINIT_BACKENDS

    def apply(self, cfg: dict, backend: str):
        cfg['pipe_be_reinit_conn'] = bool(self.var.get()) if self.on_link and self.show_for(backend) else False


class PipeFolderLabel:
    """ U7-5: names the folder of the pipe files under the file fields """

    def __init__(self, parent, tr, row: int = 0, side: str = ''):
        self._tr = tr
        self.folder = ''
        box = ttk.Frame(parent)
        if side:
            box.pack(side=side)
        else:
            box.grid(row=row, column=0, columnspan=3, sticky='w', padx=8, pady=(0, 4))
        self.label = ttk.Label(box, anchor='w')
        self.label.pack(side='left')
        info_icon(box, tr('pipe_folder_hint')).pack(side='left', padx=(6, 0))

    def update(self, port, call) -> str:
        self.folder = pipe_folder(port, call)
        text = self._tr('pipe_folder').format(self.folder) if self.folder else self._tr('pipe_folder_none')
        self.label.configure(text=text)
        return self.folder
