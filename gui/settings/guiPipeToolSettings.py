""" Opt by Grok-AI """
import tkinter as tk
from tkinter import ttk
from tkinter import filedialog as fd
from tkinter import messagebox
# Automatische Port-Erkennung

from ax25.ax25_l2.ax25dec_enc import PIDByte
from cfg.bundled import bundled
from cfg.constant import COLOR_MAP
from cfg.default_config import getNew_pipe_cfg, PIPE_TCP_DEFAULT_ADDR
from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from core.pipe_model import cfg_key, kind_of, problems_of, warnings as pipe_warnings  # pure (R61)
from fnc.str_fnc import get_strTab
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.settings.pipe_fields import PipeFlowFields, PipeRxLimitField, PipeReinitField, PipeFolderLabel, \
    dialog_dir, stored_name
from gui.settings import remote_fields


def pipe_problem_text(problems, tr) -> str:
    """ one line per (field, str_key, args) of PipeManager.validate/warnings/save; the PipeManager keys
        'pipe_err_*' / 'pipe_warn_*' are shown with the GUI texts 'ptab_pipe_err_*' / 'ptab_pipe_warn_*' """
    lines = []
    for _field, key, args in problems:
        text = tr(f'ptab_{key}')
        try:
            text = text.format(*args)
        except (IndexError, KeyError, ValueError):
            pass                        # a translation without the placeholder: the text alone
        lines.append(f'• {text}')
    return '\n'.join(lines)


def baud_shown(baud, rates) -> str:
    """ R47: the stored baud rate is an int, the list holds strings; keep a stored rate as it is """
    text = str(baud).strip()
    return text if text in rates or text.isdigit() else '115200'


def pick_own_call(current: str, stored: str, calls: list) -> str:
    """ R47: a port change keeps a call the user picked if the new port has it; else the stored
    call of the pipe (as before, also when it is no station call of the port), else the first call
    of the port """
    calls = list(calls or [])
    if current and current in calls:
        return current
    if stored:
        return stored
    return calls[0] if calls else (current or '')


def conn_pipe_defaults(conn_row) -> dict:
    """ R47: own call and port of a connection, for a new pipe on it (empty dict when unknown);
        conn_row: the answer of the query pipe.of(ch_id) (Fern-S2 I, KOORDINATION>GUI-2-64) """
    ret = {}
    row = conn_row if isinstance(conn_row, dict) else {}
    call = row.get('my_call', '')
    if call:
        ret['pipe_parm_own_call'] = str(call)
    port_id = row.get('port_id')
    if isinstance(port_id, int) and not isinstance(port_id, bool):
        ret['pipe_parm_port'] = port_id
    return ret


def _tuples(cfg: dict) -> dict:
    """ a config of pipe.cfgs as the window keeps it (address and cmd/pf as tuples) """
    return {k: tuple(v) if k in ('pipe_be_address', 'pipe_parm_cmd_pf') and isinstance(v, list) else v
            for k, v in dict(cfg or {}).items()}


def wire_cfg(cfg: dict) -> dict:
    """ a pipe config for pipe.save / pipe.attach: tuples as lists (the module turns them back) """
    return {k: list(v) if isinstance(v, tuple) else v for k, v in cfg.items()}


class PipeTab:
    def __init__(self, root_win, pipe_cfg=None, connection=None):
        """ connection: the row of pipe.of(ch_id) for a pipe on a connection, else None """
        self._root_win = root_win
        self.tab_clt = root_win.tabControl
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self.style = root_win.style
        self._connection = connection
        self.ch_id = connection.get('ch_id') if isinstance(connection, dict) else None
        self._get_colorMap = lambda: COLOR_MAP.get(self._root_win.style_name, ('black', '#d9d9d9'))

        # configuration: a stored one (PipeManager.list_cfgs) or a new one (SECURITY>GUI-15 MUSS-3)
        if pipe_cfg is None:
            self.pipe_cfg = getNew_pipe_cfg()
            if connection is None:
                self.pipe_cfg['pipe_parm_Proto'] = False
                self.pipe_cfg['pipe_parm_permanent'] = True
            else:
                # R47: the call and port fields are locked for a pipe on a connection; take them from it
                self.pipe_cfg.update(conn_pipe_defaults(connection))
            self.old_key = ''
            self.stored_proto = False
        else:
            self.pipe_cfg = dict(pipe_cfg)
            self.old_key = cfg_key(self.pipe_cfg)       # the stored key: a changed call/port renames it
            # a stored 'proto' pipe (a connection to this call gets it) stays one; OK must not start it as UI pipe
            self.stored_proto = kind_of(self.pipe_cfg) == 'proto'

        # sub tabs instead of a scroll frame (gap audit U7, KOORDINATION>GUI-2-30; no scroll in settings windows):
        # AX.25 | backend | lines & buffers
        self.own_tab = ttk.Frame(self.tab_clt)
        self.sub_nb = ttk.Notebook(self.own_tab)
        self.sub_nb.pack(fill='both', expand=True, padx=2, pady=2)
        main = ttk.Frame(self.sub_nb)
        self.sub_nb.add(main, text=self._getTabStr('pipe_sub_ax25'))
        main_backend = ttk.Frame(self.sub_nb)
        self.sub_nb.add(main_backend, text=self._getTabStr('pipe_sub_backend'))
        main_flow = ttk.Frame(self.sub_nb)
        self.sub_nb.add(main_flow, text=self._getTabStr('pipe_sub_flow'))
        self.flow = PipeFlowFields(main_flow, self._getTabStr, self.pipe_cfg)
        self.flow.frame.pack(fill='x', padx=10, pady=8)

        # ===================================================================
        # 1. Verbindungsparameter
        # ===================================================================
        frm_conn = ttk.LabelFrame(main, text=f" {self._getTabStr('ax25_param')} ")
        frm_conn.pack(fill="x", padx=10, pady=8)

        row = 0
        ttk.Label(frm_conn, text=f"{self._getTabStr('to')}:", width=15).grid(row=row, column=0, sticky="w", padx=5,
                                                                             pady=4)
        self.to_add_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_address_str', ''))
        self._to_add_ent = ttk.Entry(frm_conn, textvariable=self.to_add_var, width=38)
        self._to_add_ent.grid(row=row, column=1, columnspan=3, sticky="we",
                                                                         padx=5, pady=4)

        row += 1
        self.cmd_var = tk.BooleanVar(value=self.pipe_cfg.get('pipe_parm_cmd_pf', (False, False))[0])
        self._cmd_ent = ttk.Checkbutton(frm_conn, text="CMD/RPT", variable=self.cmd_var)
        self._cmd_ent.grid(row=row, column=1, sticky="w", padx=5)
        self.poll_var = tk.BooleanVar(value=self.pipe_cfg.get('pipe_parm_cmd_pf', (False, False))[1])
        self._poll_ent = ttk.Checkbutton(frm_conn, text="Poll", variable=self.poll_var)
        self._poll_ent.grid(row=row, column=2, sticky="w", padx=20)

        row += 1
        ttk.Label(frm_conn, text="PID:", width=15).grid(row=row, column=0, sticky="w", padx=5, pady=4)
        self.pid_var = tk.StringVar()
        pid = PIDByte()
        pac_types = dict(pid.pac_types)
        vals = []
        for x in pac_types.keys():
            pid.pac_types[int(x)]()
            vals.append(f"{hex(int(x)).upper()[2:]}>{pid.flag}")
        self._pid_ent = ttk.Combobox(frm_conn, textvariable=self.pid_var, values=vals, width=28, state="readonly")
        self._pid_ent.grid(row=row, column=1, columnspan=2, sticky="w", padx=5, pady=4)
        self.pid_var.set(f"{hex(self.pipe_cfg.get('pipe_parm_pid', 0xf0)).upper()[2:]}>{pid.flag}")

        row += 1
        ttk.Label(frm_conn, text=f"{self._getTabStr('port')}:", width=15).grid(row=row, column=0, sticky="w", padx=5,
                                                                               pady=4)
        self.port_var = tk.StringVar(value=str(self.pipe_cfg.get('pipe_parm_port', -1)))
        ports = ['-1'] + [str(p) for p in root_win.radio_port_ids()]
        self._port_ent = ttk.Combobox(frm_conn, textvariable=self.port_var, values=ports, width=6)
        self._port_ent.grid(row=row, column=1, sticky="w", padx=5, pady=4)
        self._port_ent.bind("<KeyRelease>", self._chk_port_id)
        self._port_ent.bind("<<ComboboxSelected>>", self._chk_port_id)
        self.port_var.trace_add('write', lambda *_a: self._show_folder())

        ttk.Label(frm_conn, text="Own Call:", width=12).grid(row=row, column=2, sticky="e", padx=5)
        self.call_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_own_call', ''))
        self._call_ent = ttk.Combobox(frm_conn, textvariable=self.call_var, width=12)
        self._call_ent.grid(row=row, column=3, sticky="w", padx=5)
        self.call_var.trace_add('write', lambda *_a: self._show_folder())
        self._chk_port_id()

        frm_conn.columnconfigure(1, weight=1)

        # ===================================================================
        # 2. AX.25 Timing & Paketparameter
        # ===================================================================
        frm_pac = ttk.LabelFrame(main, text=f" {self._getTabStr('packet_timing_param')} ")
        frm_pac.pack(fill="x", padx=10, pady=8)

        row = 0
        ttk.Label(frm_pac, text="Max Pac:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.max_pac_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_MaxFrame', 3))
        ttk.Spinbox(frm_pac, from_=1, to=7, textvariable=self.max_pac_var, width=5).grid(row=row, column=1, padx=8)

        ttk.Label(frm_pac, text="Pac-len:").grid(row=row, column=2, sticky="w", padx=20)
        self.pac_len_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_PacLen', 128))
        ttk.Spinbox(frm_pac, from_=1, to=256, textvariable=self.pac_len_var, width=6).grid(row=row, column=3, padx=8)

        row += 1        # two pairs a row (U7: one row of three pairs was 807 px wide with +10 % fonts)
        ttk.Label(frm_pac, text="TX-File Check Timer (sec):").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.loop_timer_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_pipe_loop_timer', 10))
        ttk.Spinbox(frm_pac, from_=5, to=360, increment=5, textvariable=self.loop_timer_var, width=6).grid(row=row,
                                                                                                           column=1,
                                                                                                           padx=8)

        ttk.Label(frm_pac, text="Max Pac Delay (s):").grid(row=row, column=2, sticky="w", padx=20)
        self.max_pac_delay_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_MaxPacDelay', 30))
        ttk.Spinbox(frm_pac, values=[str(x * 10) for x in range(1, 37)], textvariable=self.max_pac_delay_var,
                    width=6).grid(row=row, column=3, padx=8)

        # ===================================================================
        # 3. Backend Auswahl
        # ===================================================================
        frm_backend = ttk.LabelFrame(main_backend, text=f" {self._getTabStr('backen_config')} ")
        frm_backend.pack(fill="x", padx=10, pady=8)

        ttk.Label(frm_backend, text="Backend:").pack(side="left", padx=8, pady=6)
        self.backend_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_backend', 'file'))
        cb = ttk.Combobox(frm_backend, textvariable=self.backend_var,
                          values=[
                              'file',
                              'tcp-server',
                              'tcp-client',
                              'serial'
                          ],
                          state="readonly", width=15)
        cb.pack(side="left", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self._update_backend_fields())

        # ===================================================================
        # 4. File-Backend (immer sichtbar bei 'file')
        # ===================================================================
        self.frm_file = ttk.LabelFrame(main_backend, text=" File Backend ")
        self.frm_file.pack(fill="x", padx=10, pady=8)

        row = 0
        ttk.Label(self.frm_file, text=f"{self._getTabStr('tx_file')}:", width=12).grid(row=row, column=0, sticky="w",
                                                                                       padx=8, pady=4)
        self.tx_filename_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_pipe_tx', ''))
        ttk.Entry(self.frm_file, textvariable=self.tx_filename_var, width=44).grid(row=row, column=1, sticky="we",
                                                                                   padx=8)
        ttk.Button(self.frm_file, text="...", width=3, command=lambda: self._select_files(tx=True)).grid(row=row,
                                                                                                         column=2,
                                                                                                         padx=4)

        row += 1
        ttk.Label(self.frm_file, text=f"{self._getTabStr('rx_file')}:", width=12).grid(row=row, column=0, sticky="w",
                                                                                       padx=8, pady=4)
        self.rx_filename_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_pipe_rx', ''))
        ttk.Entry(self.frm_file, textvariable=self.rx_filename_var, width=44).grid(row=row, column=1, sticky="we",
                                                                                   padx=8)
        ttk.Button(self.frm_file, text="...", width=3, command=lambda: self._select_files(tx=False)).grid(row=row,
                                                                                                          column=2,
                                                                                                          padx=4)

        self.rx_limit = PipeRxLimitField(self.frm_file, self._getTabStr, self.pipe_cfg, row=2)     # U7-3
        self.folder_label = PipeFolderLabel(self.frm_file, self._getTabStr, row=3)                   # U7-5
        self.frm_file.columnconfigure(1, weight=1)

        # ===================================================================
        # 5. TCP / Serial gemeinsame Optionen (nur für tcp-server, tcp-client, serial)
        # ===================================================================
        self.frm_net = ttk.LabelFrame(main_backend, text=f" {self._getTabStr('net_ser_opt')} ")
        # wird später gepackt

        row = 0
        # --- Address / Port (nur für TCP) ---
        self.lbl_addr = ttk.Label(self.frm_net, text=f"{self._getTabStr('address')} / {self._getTabStr('port')}:")
        self.lbl_addr.grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.addr_var = tk.StringVar()
        addr = self.pipe_cfg.get('pipe_be_address', PIPE_TCP_DEFAULT_ADDR)
        self.addr_var.set(f"{addr[0]}:{addr[1]}" if isinstance(addr, (tuple, list)) else str(addr))
        self.ent_addr = ttk.Entry(self.frm_net, textvariable=self.addr_var, width=30)
        self.ent_addr.grid(row=row, column=1, columnspan=2, sticky="we", padx=8)

        row += 1
        ttk.Label(self.frm_net, text="Send at Init:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.send_init_var = tk.StringVar(value=self.pipe_cfg.get('pipe_be_send_at_init', ''))
        ttk.Entry(self.frm_net, textvariable=self.send_init_var, width=40).grid(row=row, column=1, columnspan=2,
                                                                                sticky="we", padx=8)

        row += 1
        self.flush_rx_var = tk.BooleanVar(value=self.pipe_cfg.get('pipe_be_flush_rx_at_init', False))
        self.flush_cb = ttk.Checkbutton(self.frm_net, text="Flush RX at Connect", variable=self.flush_rx_var)
        self.flush_cb.grid(row=row, column=1, sticky="w", padx=8, pady=2)

        # U7-4: a pipe on a link (proto) with TCP client or serial; UI pipes always reconnect (pipe_manager)
        row += 1
        self.reinit = PipeReinitField(self.frm_net, self._getTabStr, self.pipe_cfg,
                                      on_link=connection is not None or self.stored_proto)
        self.reinit.frame.grid(row=row, column=1, columnspan=2, sticky="w", padx=8, pady=2)

        row += 1
        ttk.Label(self.frm_net, text="C-Text:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.ctext_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_c_text', ''))
        ttk.Entry(self.frm_net, textvariable=self.ctext_var, width=40).grid(row=row, column=1, columnspan=2,
                                                                            sticky="we", padx=8)
        """
        row += 1
        ttk.Label(self.frm_net, text="Encoding:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.encoding_var = tk.StringVar(value=self.pipe_cfg.get('pipe_parm_txt_encoder', 'UTF-8'))
        ttk.Combobox(self.frm_net, textvariable=self.encoding_var,
                     values=['UTF-8', 'CP437', 'ISO-8859-1', 'ASCII', 'latin1'], state="readonly", width=15).grid(
            row=row, column=1, sticky="w", padx=8)
        """
        self.frm_net.columnconfigure(1, weight=1)

        # ===================================================================
        # 6. Serial-spezifische Optionen (separat!)
        # ===================================================================
        self.frm_serial = ttk.LabelFrame(main_backend, text=f" {self._getTabStr('serial_interface')} ")

        row = 0
        ttk.Label(self.frm_serial, text="Serial Port:").grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.serial_port_var = tk.StringVar()
        available_ports, ports_remote = remote_fields.serial_ports(self)    # PRIO 98: not this computer's
        self.cb_serial_port = ttk.Combobox(self.frm_serial, textvariable=self.serial_port_var, values=available_ports,
                                           width=20)
        if ports_remote:                        # PRIO 98: the core's ports cannot be listed here
            from gui.gui_classes.guiCL_tooltip import Tooltip as _Tip
            _Tip(self.cb_serial_port, remote_fields.text(remote_fields.PORTS_KEY))
        self.cb_serial_port.grid(row=row, column=1, padx=8, pady=6)

        ttk.Label(self.frm_serial, text="Baudrate:").grid(row=row, column=2, sticky="w", padx=20)
        self.baudrate_var = tk.StringVar(value="9600")
        baud_rates = ['9600', '19200', '38400', '57600', '115200', '230400', '460800', '921600']
        self.cb_baud = ttk.Combobox(self.frm_serial,
                                    textvariable=self.baudrate_var,
                                    values=baud_rates,
                                    width=12,
                                    state="readonly")
        self.cb_baud.grid(row=row, column=3, padx=8, pady=6)

        # Vorbelegung aus Config
        if isinstance(addr, (tuple, list)) and len(addr) >= 2:
            if addr[0].startswith('/dev/') or addr[0].startswith('COM'):
                self.serial_port_var.set(addr[0])
                self.baudrate_var.set(baud_shown(addr[1], baud_rates))

        self.frm_serial.columnconfigure(1, weight=1)

        # ===================================================================
        # Initiale Anzeige aktualisieren
        # ===================================================================
        self._update_backend_fields()
        self._is_unProt()
        self._show_folder()

    def _select_files(self, tx=True):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        self._root_win.attributes("-topmost", False)
        # self.root.lower
        filetypes = (
            ('text files', '*.txt'),
            ('All files', '*.*')
        )

        folder = self._show_folder()
        filenames = fd.askopenfilenames(
            title='Open files',
            initialdir=dialog_dir(folder),          # U7-5: data/pipe/<port>-<call>/
            filetypes=filetypes,
            parent=self._root_win)

        if filenames:
            name = stored_name(filenames[0], folder)     # a file in the pipe folder: by its name
            if tx:
                self.tx_filename_var.set(name)
            else:
                self.rx_filename_var.set(name)

    def _show_folder(self) -> str:
        """ U7-5: the folder data/pipe/<port>-<call>/ under the file fields; '' without an own call """
        label = getattr(self, 'folder_label', None)
        if label is None:
            return ''
        try:
            return label.update(self.port_var.get(), self.call_var.get())
        except tk.TclError:
            return ''

    def _chk_port_id(self, event=None):
        vals = []
        port_id = self.port_var.get()

        if port_id:
            try:
                port_id = int(port_id)
            except ValueError:          # R47: half typed ('-') or not a number: wait for more keys
                return
            vals = self._root_win.port_calls(port_id)
            self.call_var.set(pick_own_call(self.call_var.get(), self.pipe_cfg.get('pipe_parm_own_call', ''), vals))

        self._call_ent.config(values=vals)

    def _update_backend_fields(self):
        backend = self.backend_var.get()

        if backend == 'file':
            self.frm_file.pack(fill="x", padx=10, pady=8)
            self.frm_net.pack_forget()
            self.frm_serial.pack_forget()

        elif backend in ['tcp-server', 'tcp-client']:
            self.frm_file.pack_forget()
            self.frm_net.pack(fill="x", padx=10, pady=8)
            self.frm_serial.pack_forget()

            # Address-Feld anzeigen
            self.lbl_addr.grid()
            self.ent_addr.grid()

            if backend == 'tcp-client':
                self.flush_cb.grid()
            else:
                self.flush_cb.grid_remove()

        elif backend == 'serial':
            self.frm_file.pack_forget()
            self.frm_net.pack(fill="x", padx=10, pady=8)
            self.frm_serial.pack(fill="x", padx=10, pady=8)

            # Address-Feld verstecken, Serial-Felder anzeigen
            self.lbl_addr.grid_remove()
            self.ent_addr.grid_remove()

        else:
            self.frm_file.pack_forget()
            self.frm_net.pack_forget()
            self.frm_serial.pack_forget()
        if self.reinit.show_for(backend):           # U7-4: TCP client and serial
            self.reinit.frame.grid()
        else:
            self.reinit.frame.grid_remove()
        fit = getattr(self._root_win, 'fit_size', None)
        if callable(fit):
            fit()                                   # GUI-2-136: serial shows two frames, the window grows

    def _is_unProt(self):
        if self.pipe_cfg.get('pipe_parm_Proto', True):
            self._to_add_ent.config(state='disabled')
            self._call_ent.config(state='disabled')
            self._pid_ent.config(state='disabled')
            self._cmd_ent.config(state='disabled')
            self._poll_ent.config(state='disabled')
            self._port_ent.config(state='disabled')
            # self.max_pac_ent.config(state='disabled')
            # self.pac_len_ent.config(state='disabled')
        else:
            self._to_add_ent.config(state='normal')
            self._call_ent.config(state='normal')
            self._pid_ent.config(state='normal')
            self._cmd_ent.config(state='normal')
            self._poll_ent.config(state='normal')
            # self.max_pac_ent.config(state='normal')
            # self.pac_len_ent.config(state='normal')

    def get_connection(self):
        return self._connection


class PipeToolSettings(tk.Toplevel):
    def __init__(self, root):
        tk.Toplevel.__init__(self, master=root.main_win)
        try:
            self._build(root)
        except Exception:
            # R47 P2: the window registered itself first; a half built one must not stay
            # (the next open would only lift the empty window)
            if getattr(root.toplevel_manager, 'settings_win', None) is self:
                root.toplevel_manager.settings_win = None
            try:
                self.destroy()
            except tk.TclError:
                pass
            raise

    def _build(self, root):
        self._gui_main        = root
        self._getTabStr   = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        root.toplevel_manager.settings_win = self
        self.win_height   = 600
        self.win_width    = 860
        self.style      = root.style
        self.style_name = root.style_name
        self.title(self._getTabStr('pipetool_settings'))
        self.geometry(f"{self.win_width}x"
                      f"{self.win_height}+"
                      f"{self._gui_main.main_win.winfo_x()}+"
                      f"{self._gui_main.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._destroy_win)
        self.resizable(False, False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ##########################
        # Fern-S2 I (KOORDINATION>GUI-2-64): everything through pipe.* of the facade, no core objects
        get_ui = getattr(root, 'get_ui_client', None)
        self._ui = get_ui() if callable(get_ui) else None
        self._sub = subscribe_or_none(self._ui, self._on_event, {'job_done'}, 'pipe_window')   # R66: closed core
        self._todo = []                 # [(tab, cfg)] still to apply on OK
        self._pending = None            # (job id, tab, cfg) of the running pipe.save / pipe.attach
        self._side_jobs = set()         # pipe.remove / pipe.detach: a failure is logged
        self.applied_tabs = []
        ##########################
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        main_f.columnconfigure(0, weight=1)
        main_f.rowconfigure(1, weight=1)
        # KOORDINATION>GUI-2-136 (R81): a grid instead of place() at fixed points of 860x600 - "Cancel" and
        # "Pipe on connection" were cut (wider fonts, themes, languages); the window grows to its content
        ##########################
        # New Station, Del Station Buttons
        top_f = ttk.Frame(main_f)
        top_f.grid(row=0, column=0, sticky='we', padx=20, pady=(10, 6))
        top_f.columnconfigure(2, weight=1)
        ttk.Button(top_f,
                  text=self._getTabStr('new_pipe'),
                  command=self._new_pipe_btn_cmd).grid(row=0, column=0, sticky='w')
        ttk.Button(top_f,
                  text=self._getTabStr('new_pipe_fm_connection'),
                  command=self._new_pipe_on_conn).grid(row=0, column=1, sticky='w', padx=(20, 0))
        tk.Button(top_f,
                  text=self._getTabStr('delete'),
                  bg="red3",
                  height=1,
                  width=10,
                  relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                  highlightthickness=0,
                  command=self._del_btn_cmd).grid(row=0, column=3, sticky='e', padx=(20, 0))

        self.tabControl = ttk.Notebook(main_f)
        self.tabControl.grid(row=1, column=0, sticky='nsew', padx=20)
        self.tabControl.bind('<<NotebookTabChanged>>', lambda _e=None: self.fit_size(), add='+')
        ##########################
        # OK, Save, Cancel
        bottom_f = ttk.Frame(main_f)
        bottom_f.grid(row=2, column=0, sticky='we', padx=20, pady=(6, 10))
        bottom_f.columnconfigure(1, weight=1)
        ttk.Button(bottom_f,
                  text=self._getTabStr('OK'),
                  command=self._ok_btn_cmd).grid(row=0, column=0, sticky='w')
        ttk.Button(bottom_f,
                  text=self._getTabStr('cancel'),
                  command=self._destroy_win).grid(row=0, column=2, sticky='e')
        self.tab_list = []
        self._tab_no = 0                # R47 P1: running tab number; len(tab_list) repeated after a delete
        # every stored pipe of the PipeManager (SECURITY>GUI-15 MUSS-3: no old AX25Pipe objects any more)
        for pipe_cfg in (self._query('pipe.cfgs', {}) or {}).values():
            self._add_tab(PipeTab(self, pipe_cfg=_tuples(pipe_cfg)))
        self.fit_size()

    def fit_size(self):
        """ KOORDINATION>GUI-2-136: the old 860x600 at least, larger when the content asks for it (wider fonts, a
        long language, the serial backend) - never smaller than its content, so nothing is cut; never over the
        screen """
        try:
            self.update_idletasks()
            want_w = max(self.win_width, self.winfo_reqwidth())
            want_h = max(self.win_height, self.winfo_reqheight())
            want_w = min(want_w, self.winfo_screenwidth())
            want_h = min(want_h, self.winfo_screenheight())
            if (self.winfo_width(), self.winfo_height()) != (want_w, want_h):
                self.geometry(f'{want_w}x{want_h}')
        except tk.TclError:
            pass

    def _add_tab(self, tab, select=True):
        self.tabControl.add(tab.own_tab, text=str(self._tab_no))
        self._tab_no += 1
        if select:
            self.tabControl.select(tab.own_tab)
        self.tab_list.append(tab)

    # ------------------------------------------------------------ facade
    def _query(self, name, default, **args):
        if self._ui is None:
            return default
        try:
            return self._ui.query(name, **args)
        except Exception as ex:     # noqa: BLE001 - refused (no admin), core gone: nothing to show
            logger.warning(f"pipe window: {name}: {ex}")
            return default

    def radio_port_ids(self) -> list:
        """ the radio ports for the port field (query ports: virtual ones left out) """
        rows = self._query('ports', {}) or {}
        return [int(pid) for pid, row in rows.items() if not (row or {}).get('virtual')]

    def port_calls(self, port_id: int) -> list:
        return list(self._query('port_calls', [], port_id=int(port_id)) or [])

    def _set_vars(self):
        """ the configs of all tabs from their fields, [(tab, cfg)] (ValueError: a number field with text) """
        out = []
        for tab in self.tab_list:
            conn        = tab.get_connection()
            pipe_cfg    = tab.pipe_cfg
            pipe_cfg['pipe_parm_own_call']      = str(tab.call_var.get().upper())        # TODO Call/Input Vali
            pipe_cfg['pipe_parm_address_str']   = str(tab.to_add_var.get().upper())   # TODO Call/Input Vali
            pipe_cfg['pipe_parm_port']          = int(tab.port_var.get())
            proto = conn is not None or tab.stored_proto
            pipe_cfg['pipe_parm_Proto']         = proto
            pipe_cfg['pipe_parm_permanent']     = not proto
            pipe_cfg['pipe_parm_PacLen']        = int(tab.pac_len_var.get())
            pipe_cfg['pipe_parm_MaxFrame']      = int(tab.max_pac_var.get())
            pipe_cfg['pipe_parm_pid']           = int(tab.pid_var.get().split('>')[0], 16)
            pipe_cfg['pipe_parm_cmd_pf']        = (bool(tab.cmd_var.get()), bool(tab.poll_var.get()))
            pipe_cfg['pipe_parm_pipe_tx']       = tab.tx_filename_var.get()
            pipe_cfg['pipe_parm_pipe_rx']       = tab.rx_filename_var.get()
            pipe_cfg['pipe_parm_MaxPacDelay']       = int(tab.max_pac_delay_var.get())
            pipe_cfg['pipe_parm_pipe_loop_timer']   = int(tab.loop_timer_var.get())

            # Backend-spezifische Adresse korrekt speichern
            backend = tab.backend_var.get()
            pipe_cfg['pipe_parm_backend'] = backend

            if backend in ['tcp-server', 'tcp-client']:
                addr_str = tab.addr_var.get().strip()
                if ':' in addr_str:
                    ip, port = addr_str.split(':', 1)
                    port = int(port)
                else:
                    ip, port = addr_str, 8023
                pipe_cfg['pipe_be_address'] = (ip.strip(), port)

            elif backend == 'serial':
                port = tab.serial_port_var.get().strip()
                try:
                    baud = int(tab.baudrate_var.get())
                except Exception as _ex:
                    _ex = _ex
                    baud = 9600
                pipe_cfg['pipe_be_address'] = (port, baud)

            # Rest wie gehabt
            pipe_cfg['pipe_be_send_at_init'] = tab.send_init_var.get()
            pipe_cfg['pipe_be_flush_rx_at_init'] = bool(tab.flush_rx_var.get())
            tab.reinit.apply(pipe_cfg, backend)             # U7-4
            tab.flow.apply(pipe_cfg)                        # U7-3 line ends, buffer (ValueError: shown)
            tab.rx_limit.apply(pipe_cfg)                    # U7-3 receive file limit
            pipe_cfg['pipe_parm_c_text'] = tab.ctext_var.get()
            #pipe_cfg['pipe_parm_txt_encoder'] = tab.encoding_var.get()

            out.append((tab, dict(pipe_cfg)))
        return out

    def _next(self):
        """ one tab after the other through pipe.save / pipe.attach (SECURITY>GUI-15 MUSS-3: checked, stored and
            started by the PipeManager with the S9 limits); all done: the window closes """
        if not self._todo:
            self._finish()
            return
        tab, cfg = self._todo[0]
        if tab.ch_id is not None:
            name, args = 'pipe.attach', dict(ch_id=int(tab.ch_id), cfg=wire_cfg(cfg))
        else:
            name, args = 'pipe.save', dict(cfg=wire_cfg(cfg), old_key=tab.old_key)
        try:
            if self._ui is None:
                raise RuntimeError('no core')
            job = self._ui.call(name, **args)
        except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin), no core
            self._todo = []
            self._show_problems(tab, [('', 'pipe_err_value', (str(ex),))])
            return
        self._pending = (job, tab, cfg)
        self._poll()

    def _poll(self):
        """ job_done of the running save at once (the settings tasker runs once a second only) """
        if self._pending is None:
            return
        self.tasker()
        if self._pending is not None:
            try:
                self.after(100, self._poll)
            except tk.TclError:     # window gone
                pass

    def _on_event(self, kind, fields):
        job = fields.get('id')
        if job in self._side_jobs:
            self._side_jobs.discard(job)
            if not fields.get('ok'):
                logger.warning(f"pipe window: {fields.get('name')}: {fields.get('error')}")
            return
        if self._pending is None or job != self._pending[0]:
            return
        _job, tab, cfg = self._pending
        self._pending = None
        if not fields.get('ok'):
            self._todo = []
            error = fields.get('error') or ''
            self._show_problems(tab, problems_of(error) or [('', 'pipe_err_value', (error,))])
            return
        if tab.ch_id is None:
            tab.old_key = cfg_key(cfg)
            warnings = pipe_warnings(cfg)
            if warnings:
                messagebox.showwarning(self._getTabStr('pipetool_settings'),
                                       pipe_problem_text(warnings, self._getTabStr), parent=self)
        self.applied_tabs.append(self.tabControl.tab(tab.own_tab, 'text'))
        self._todo.pop(0)
        self._next()

    def _show_problems(self, tab, problems):
        """ the problems of one tab; the tabs applied before it stay applied (SECURITY>GUI-16 NIT) """
        if tab is not None:
            self.tabControl.select(tab.own_tab)
        text = pipe_problem_text(problems, self._getTabStr)
        if self.applied_tabs:
            text += '\n\n' + self._getTabStr('ptab_pipe_applied_before').format(', '.join(self.applied_tabs))
        messagebox.showerror(self._getTabStr('ptab_pipe_not_saved'), text, parent=self)

    """
    def save_btn_cmd(self):
        self.set_vars()
        self._gui_main.msg_to_monitor('Info: Pipe-Tool Settings wurden gespeichert..')
        self._gui_main.msg_to_monitor('Lob: Gute Entscheidung!')
    """

    def _ok_btn_cmd(self):
        if self._pending is not None:               # still applying: one OK at a time
            return
        self.applied_tabs = []
        try:
            todo = self._set_vars()
        except (ValueError, tk.TclError) as ex:     # a number field with text in it
            self._show_problems(None, [('', 'pipe_err_value', (str(ex),))])
            return                                  # the window stays open, nothing else is lost
        self._todo = todo
        self._next()

    def _finish(self):
        self._gui_main.ch_status_update()
        self._gui_main.sysMsg_to_monitor('Info: Pipe-Tool Settings wurden gespeichert..')
        self._gui_main.sysMsg_to_monitor('Lob: Du hast dir heute noch kein Lob verdient.')
        self._destroy_win()

    def _destroy_win(self):
        if self._sub is not None:
            self._ui.unsubscribe(self._sub)
            self._sub = None
        self._pending = None
        self.destroy()
        self._gui_main.toplevel_manager.settings_win = None

    # Uniform close API (see gui/guiToplevelBase.py)
    destroy_win = _destroy_win

    def tasker(self):
        if self._sub is not None:
            self._sub.drain()

    def _new_pipe_btn_cmd(self):
        self._add_tab(PipeTab(self))

    def _new_pipe_on_conn(self):
        """ a pipe on the connection of the current channel (pipe.of: own call and port for the locked fields) """
        row = self._query('pipe.of', None, ch_id=int(getattr(self._gui_main, 'channel_index', 0) or 0))
        if row:
            self._add_tab(PipeTab(self, connection=row), select=False)

    def _side_job(self, name, **args):
        try:
            if self._ui is None:
                raise RuntimeError('no core')
            self._side_jobs.add(self._ui.call(name, **args))
        except Exception as ex:     # noqa: BLE001 - CommandRefused (no admin), no core
            logger.warning(f"pipe window: {name}: {ex}")

    def _del_btn_cmd(self):
        try:
            ind = self.tabControl.index('current')
        except tk.TclError:
            pass
        else:
            tab = self.tab_list[ind]
            conn = tab.get_connection()
            if conn is not None:
                self._side_job('pipe.detach', ch_id=int(tab.ch_id))     # the link stays and gets its CLI back
            elif tab.old_key:
                self._side_job('pipe.remove', key=tab.old_key)          # config away and the running pipe closed
            del self.tab_list[ind]
            self.tabControl.forget(ind)
            self._gui_main.ch_status_update()
            #del dummy_pipe
