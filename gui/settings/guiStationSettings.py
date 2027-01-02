import copy
import tkinter as tk
from types import SimpleNamespace
from tkinter import ttk, messagebox
from tkinter import filedialog as fd
from tkinter import scrolledtext  # noqa: F401  (loads tk.scrolledtext used below)
from tkinter.colorchooser import askcolor
# Automatische Port-Erkennung

from cfg.constant import COLOR_MAP, CLI_NAMES, CLI_TYP_PIPE, CLI_TYP_NO_CLI, CLI_TYP_CONVERSE
from cfg.default_config import getNew_pipe_cfg, getNew_station_cfg, PIPE_TCP_DEFAULT_ADDR
from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook
from gui.settings.pipe_fields import PipeFlowFields, PipeRxLimitField, PipeReinitField, PipeFolderLabel, \
    dialog_dir, keep_stored, stored_name
from cfg.logger_config import logger
from cfg.pipe_cfg import within_pipe_limits
from cfg.popt_config import POPT_CFG
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx, mirror_of
from gui.gui_classes.guiCL_text_keep import replace_keeping_cursor
from cfg.station_text_cfg import STAT_KEY as STATION_TEXT_KEY, ANSI_TEXTS_KEY, ansi_texts
import cli.cli_prompt as cli_prompt
import cli.cli_winstop as cli_winstop
from fnc.ansi_strip import STAT_ANSI_KEY
from fnc.ax25_fnc import validate_ax25Call
from fnc.str_fnc import zeilenumbruch_lines, get_strTab, format_number
from gui.guiMsgBoxes import AskMsg, call_vali_warning
from gui.gui_classes import guiCL_text_menu as text_menu
from gui.gui_classes.guiCL_row_menu import mouse_buttons
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.guiStationTextTab import StationTextTab
from gui.settings import station_text_model as M
from gui.text_preview import open_text_preview
from gui import fonts
from gui.settings import remote_fields


# R83-2 D4: the text tabs with the switch 'ANSI' (keys of cfg/station_text_cfg.ANSI_TEXTS_KEY)
NORMAL_TEXT_KINDS = ('ctx', 'btx', 'itx', 'litx', 'atx', 'utx')


class StatSetTab:
    def __init__(self, new_setting, tabclt: ttk.Notebook, root):
        self._root_win     = root
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._get_colorMap = lambda: COLOR_MAP.get(root.style_name, ('black', '#d9d9d9'))
        self.own_tab       = ttk.Frame(tabclt)
        #########################################################################
        # Config
        self._new_station_setting = new_setting
        self._stat_call = self._new_station_setting.get('stat_parm_Call', 'NOCALL')
        # R58 (CONFIG-87 C3): the text files come from the core (stat.texts) and go back with stat.texts_save
        self._was_stored = self._stat_call in mirror_of(self).get_stat_CFG_keys()      # GCV-14
        self._texts = self._read_texts()
        self._writes, self._deletes = {}, []

        c_text  = self._load_fm_file(self._stat_call + '.ctx')
        b_text  = self._load_fm_file(self._stat_call + '.btx')
        i_text  = self._load_fm_file(self._stat_call + '.itx')
        li_text = self._load_fm_file(self._stat_call + '.litx')
        a_text  = self._load_fm_file(self._stat_call + '.atx')
        u_text  = self._load_fm_file(self._stat_call + '.utx') or ''     # unknown command (U1, TNN)

        if c_text is None:
            c_text = zeilenumbruch_lines(self._getTabStr('default_ctext'))
        if b_text is None:
            b_text = zeilenumbruch_lines(self._getTabStr('default_btext'))
        if i_text is None:
            i_text = ''
        if li_text is None:
            li_text = ''
        if a_text is None:
            a_text = ''

        stat_call       = self._new_station_setting.get('stat_parm_Call', '')
        stat_name       = self._new_station_setting.get('stat_parm_Name', '')
        stat_cli_typ    = self._new_station_setting.get('stat_parm_cli', CLI_TYP_NO_CLI)
        stat_paclen     = self._new_station_setting.get('stat_parm_PacLen', 0)
        stat_maxframe   = self._new_station_setting.get('stat_parm_MaxFrame', 0)
        # Pipe
        pipe_cfg        = mirror_of(self).get_pipe_CFG_fm_UID(stat_call, -1) or {}
        self._stored_pipe_cfg = dict(pipe_cfg)      # U7: values without a field on this page stay on save
        #########################################################################
        # Vars
        self._qso_fg_tx = self._new_station_setting.get('stat_parm_qso_col_text_tx', 'white')
        self._qso_bg_tx = self._new_station_setting.get('stat_parm_qso_col_bg', 'black')
        self._qso_fg_rx = self._new_station_setting.get('stat_parm_qso_col_text_rx', '#25db04')
        #########################################################################
        # Gui-Vars
        self.call_var          = tk.StringVar(self.own_tab, value=stat_call)
        self._cli_select_var   = tk.StringVar(self.own_tab, value=stat_cli_typ)
        self._name_var         = tk.StringVar(self.own_tab, value=stat_name)
        self._max_pac_var      = tk.StringVar(self.own_tab, value=str(stat_maxframe))
        self._len_pac_var      = tk.StringVar(self.own_tab, value=str(stat_paclen))
        # WinSTOP name exchange switches (cli/cli_winstop.py), defaults when not stored
        ws_cfg = cli_winstop.winstop_cfg(self._new_station_setting)
        self._ws_vars = {k: tk.BooleanVar(self.own_tab, value=v) for k, v in ws_cfg.items()}
        self._prompt_var       = tk.StringVar(
            self.own_tab, value=self._new_station_setting.get(cli_prompt.PROMPT_KEY, '') or cli_prompt.PROMPT_POPT)
        # R83-2 D5 (user 02.01.): send ANSI from this station (on = by the peer's A, off / missing = none)
        self._ansi_var = tk.BooleanVar(self.own_tab, value=self._new_station_setting.get(STAT_ANSI_KEY) is True)
        # R83-2 D4: per text the switch 'ANSI' (\033[ ... go out as ESC [), off = the text as it is (ASCII art)
        self._ansi_on = ansi_texts(self._new_station_setting)
        self._ansi_text_vars = {kind: tk.BooleanVar(self.own_tab, value=kind in self._ansi_on)
                                for kind in NORMAL_TEXT_KINDS}
        # Bytes Counter
        self._c_text_count_var  = tk.StringVar(self.own_tab, value="--- Bytes")
        self._b_text_count_var  = tk.StringVar(self.own_tab, value="--- Bytes")
        self._i_text_count_var  = tk.StringVar(self.own_tab, value="--- Bytes")
        self._li_text_count_var = tk.StringVar(self.own_tab, value="--- Bytes")
        self._a_text_count_var  = tk.StringVar(self.own_tab, value="--- Bytes")

        # Pipe
        self._backend_var       = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_backend', 'file'))
        self._tx_filename_var   = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_pipe_tx', ''))
        self._rx_filename_var   = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_pipe_rx', ''))
        self._loop_timer_var    = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_pipe_loop_timer', 10))
        self._max_pac_delay_var = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_MaxPacDelay', 30))
        self._addr_var          = tk.StringVar(self.own_tab)
        self._send_init_var     = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_be_send_at_init', ''))
        self._flush_rx_var      = tk.BooleanVar(self.own_tab,value=pipe_cfg.get('pipe_be_flush_rx_at_init', False))
        self._pipe_ctext_var    = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_c_text', ''))
        # self._pipe_encoding_var = tk.StringVar(self.own_tab, value=pipe_cfg.get('pipe_parm_txt_encoder', 'UTF-8'))
        self._serial_port_var   = tk.StringVar(self.own_tab, )
        self._baudrate_var      = tk.StringVar(self.own_tab, value="9600")
        addr = pipe_cfg.get('pipe_be_address', PIPE_TCP_DEFAULT_ADDR)
        self._addr_var.set(f"{addr[0]}:{addr[1]}" if isinstance(addr, (tuple, list)) else str(addr))
        # Vorbelegung aus Config
        baud_rates = ['9600', '19200', '38400', '57600', '115200', '230400', '460800', '921600']
        if isinstance(addr, (tuple, list)) and len(addr) >= 2:
            if addr[0].startswith('/dev/') or addr[0].startswith('COM'):
                self._serial_port_var.set(addr[0])
                self._baudrate_var.set(str(addr[1]) if addr[1] in baud_rates else "115200")

        #########################################################################
        # Frames
        upper_frame = ttk.Frame(self.own_tab)
        tab_frame   = ttk.Frame(self.own_tab)
        upper_frame.pack(fill='x',    expand=False)
        tab_frame.pack(  fill='both', expand=True, padx=5, pady=5)
        # =======================================================================
        # Upper Frame
        u_frame = ttk.Frame(upper_frame)
        l_frame = ttk.Frame(upper_frame)
        # pady 4 (was 10): the text variants tab needs the height with 10 % wider fonts (user 22.12.)
        u_frame.pack(padx=5, pady=(6, 2), fill='x')
        l_frame.pack(padx=5, pady=(2, 4), fill='x')
        # u_frame
        call_f = ttk.Frame(u_frame)
        cli_f  = ttk.Frame(u_frame)
        name_f = ttk.Frame(u_frame)
        call_f.pack(side='left', padx=10)
        cli_f.pack( side='left', padx=20)     # was 50: room for the converse hint with wider fonts (user 22.12.)
        name_f.pack(side='left', padx=20)
        # l_frame
        maxPac_f = ttk.Frame(l_frame)
        lenPac_f = ttk.Frame(l_frame)
        prompt_f = ttk.Frame(l_frame)
        maxPac_f.pack(side='left', padx=10)
        lenPac_f.pack(side='left', padx=30)
        prompt_f.pack(side='left', padx=30)
        #########################################################################
        # Call
        ttk.Label(call_f, text=f'{self._getTabStr("call")}:').pack(side='left', padx=5)
        self.call = ttk.Entry(call_f,
                              textvariable=self.call_var,
                              width=10)
        self.call.pack(side='left')
        # self.call.insert(tk.END, self._stat_call)
        #########################################################################
        # CLI
        ttk.Label(cli_f, text='Station-Typ:').pack(side='left', padx=5)
        opt = list(CLI_NAMES)                   # = cli.CLI_OPT keys (R61, test)
        opt = [self._cli_select_var.get()] + opt
        cli = ttk.OptionMenu(cli_f, self._cli_select_var, *opt, command=self.chk_CLI)
        cli.pack(side='left')
        # station type CONV (PRIO 55, DEV-Converse): short hint, the long text as tooltip
        # wraps: in FR/IT/ES/PT the row was up to 92 px too wide with DejaVu +10 % (all-language fit test, R40)
        self._conv_hint = ttk.Label(cli_f, text='', wraplength=230, justify='left')
        self._conv_hint.pack(side='left', padx=(8, 0))
        Tooltip(self._conv_hint, lambda: self._getTabStr('stat_conv_tip'))
        self._show_conv_hint()
        #################
        # Name
        ttk.Label(name_f, text=f'{self._getTabStr("name")}:').pack(side='left', padx=5)
        self._name = ttk.Entry(
            name_f,
            textvariable=self._name_var,
            width=15)
        self._name.pack(side='left')
        #################
        # MaxPac
        ttk.Label(maxPac_f, text='Max-Pac:').pack(side='left', padx=5)
        self._max_pac = ttk.Spinbox(maxPac_f,
                                    textvariable=self._max_pac_var,
                                    from_=0,
                                    to=7,
                                    increment=1,
                                    width=2)
        self._max_pac.pack(side='left')
        #################
        # PacLen
        ttk.Label(lenPac_f, text='Pac-Len:').pack(side='left', padx=5)
        self._pac_len = ttk.Entry(lenPac_f,
                                  textvariable=self._len_pac_var,
                                  width=3)
        self._pac_len.pack(side='left')
        #################
        # Prompt template (cli/cli_prompt.py; TNN gap list U1)
        ttk.Label(prompt_f, text=self._getTabStr('stx_prompt')).pack(side='left', padx=5)
        self._prompt = ttk.Combobox(prompt_f, textvariable=self._prompt_var,
                                    values=cli_prompt.PRESETS, width=34)
        self._prompt.pack(side='left')
        # the variables behind ⓘ: as a label the row was 37 px too wide at 1280x720 with DejaVu Sans (user 22.12.)
        info_icon(prompt_f, cli_prompt.VARIABLES).pack(side='left', padx=5)
        # R83-2 D5: the switch 'send ANSI' of this station above the text tabs, its long text as tooltip
        self._ansi_check = ttk.Checkbutton(l_frame, text=self._getTabStr('stx_ansi_send'), variable=self._ansi_var)
        self._ansi_check.pack(side='left', padx=(10, 0))
        Tooltip(self._ansi_check, lambda: self._getTabStr('stx_ansi_send_tip'))

        # ========================================================================================
        # ========================================================================================
        # Tabs for C-Text and so on
        # Root Tab
        self._textTab = ScrollNotebook(tab_frame)    # GUI-2-154: ◀ ▶ instead of a cut tab row
        self._textTab.pack(fill='both', expand=True)
        # ########################################################################################
        # ========================================================================================
        # C-Text Tab
        tab_ctext = ttk.Frame(self._textTab)
        tab_ctext.pack(expand=True, fill='both')

        c_text_frame = ttk.Frame(tab_ctext)
        c_text_frame.pack(padx=50, pady=10, fill='y', expand=True)
        self._c_text_ent = tk.Text(c_text_frame, font=fonts.mono(c_text_frame, 12))
        self._c_text_ent.configure(width=80, height=17)
        self._c_text_ent.pack(fill='y', expand=True)
        self._c_text_ent.insert(tk.END, c_text)
        # Byte Counter
        # packed first (below the text): the text gives up rows when the tab is short, not the counter
        self._text_foot(c_text_frame, self._c_text_count_var, 'ctx', self._c_text_ent)
        self._update_bytes_counter(self._c_text_count_var, c_text)

        # ########################################################################################
        # ========================================================================================
        # Bye Text Tab
        tab_byetext = ttk.Frame(self._textTab)
        tab_byetext.pack(expand=True, fill='both')

        b_text_frame = ttk.Frame(tab_byetext)
        b_text_frame.pack(padx=50, pady=10, fill='y', expand=True)
        self._bye_text_ent = tk.Text(b_text_frame, font=fonts.mono(b_text_frame, 12))
        self._bye_text_ent.configure(width=80, height=17)
        self._bye_text_ent.pack(fill='y', expand=True)
        self._bye_text_ent.insert(tk.END, b_text)
        # Byte Counter
        # packed first (below the text): the text gives up rows when the tab is short, not the counter
        self._text_foot(b_text_frame, self._b_text_count_var, 'btx', self._bye_text_ent)
        self._update_bytes_counter(self._b_text_count_var, b_text)
        # ########################################################################################
        # ========================================================================================
        # Info Text Tab
        tab_infotext = ttk.Frame(self._textTab)
        tab_infotext.pack(expand=True, fill='both')

        i_text_frame = ttk.Frame(tab_infotext)
        i_text_frame.pack(padx=50, pady=10, fill='y', expand=True)
        self._info_text_ent = tk.scrolledtext.ScrolledText(i_text_frame, font=fonts.mono(i_text_frame, 12))
        self._info_text_ent.configure(width=80 , height=17)
        self._info_text_ent.pack(fill='y', expand=True)
        self._info_text_ent.insert(tk.END, i_text)
        # Byte Counter
        # packed first (below the text): the text gives up rows when the tab is short, not the counter
        self._text_foot(i_text_frame, self._i_text_count_var, 'itx', self._info_text_ent)
        self._update_bytes_counter(self._i_text_count_var, i_text)
        # ########################################################################################
        # ========================================================================================
        # Long Info Text Tab
        tab_loinfotext = ttk.Frame(self._textTab)
        tab_loinfotext.pack(expand=True, fill='both')

        li_text_frame = ttk.Frame(tab_loinfotext)
        li_text_frame.pack(padx=50, pady=10, fill='y', expand=True)
        self._long_info_text_ent = tk.scrolledtext.ScrolledText(li_text_frame, font=fonts.mono(li_text_frame, 12))
        self._long_info_text_ent.configure(width=80, height=17)
        self._long_info_text_ent.pack(fill='y', expand=True)
        self._long_info_text_ent.insert(tk.END, li_text)
        # Byte Counter
        # packed first (below the text): the text gives up rows when the tab is short, not the counter
        self._text_foot(li_text_frame, self._li_text_count_var, 'litx', self._long_info_text_ent)
        self._update_bytes_counter(self._li_text_count_var, li_text)
        # ########################################################################################
        # ========================================================================================
        # Status Text Tab
        tab_akttext = ttk.Frame(self._textTab)
        tab_akttext.pack(expand=True, fill='both')

        a_text_frame = ttk.Frame(tab_akttext)
        a_text_frame.pack(padx=50, pady=10, fill='y', expand=True)
        self._akt_info_text_ent = tk.scrolledtext.ScrolledText(a_text_frame, font=fonts.mono(a_text_frame, 12))
        self._akt_info_text_ent.configure(width=80, height=17)
        self._akt_info_text_ent.pack(fill='y', expand=True)
        self._akt_info_text_ent.insert(tk.END, a_text)
        # Byte Counter
        # packed first (below the text): the text gives up rows when the tab is short, not the counter
        self._text_foot(a_text_frame, self._a_text_count_var, 'atx', self._akt_info_text_ent)
        self._update_bytes_counter(self._a_text_count_var, a_text)
        # ########################################################################################
        # ========================================================================================
        # Unknown command tab (U1 decision 3: a text, never a program; empty = the PoPT line)
        tab_unknown = ttk.Frame(self._textTab)
        tab_unknown.pack(expand=True, fill='both')
        u_text_frame = ttk.Frame(tab_unknown)
        u_text_frame.pack(padx=50, pady=10)
        ttk.Label(u_text_frame, text=self._getTabStr('stx_unknown_hint'), wraplength=700,
                  justify='left').pack(anchor='w', pady=(0, 5))
        self._unknown_text_ent = tk.scrolledtext.ScrolledText(u_text_frame, font=fonts.mono(u_text_frame, 12))
        self._unknown_text_ent.configure(width=80, height=8)
        self._unknown_text_ent.pack()
        self._unknown_text_ent.insert(tk.END, u_text)
        self._text_foot(u_text_frame, None, 'utx', None)
        # ########################################################################################
        # ========================================================================================
        # Pipe Tab
        tab_pipe = ttk.Frame(self._textTab)

        # ===================================================================
        # 2. AX.25 Timing & Paketparameter
        # ===================================================================
        frm_pac = ttk.LabelFrame(tab_pipe, text=f" {self._getTabStr('packet_timing_param')} ")
        frm_pac.pack(fill="x", padx=10, pady=4)      # U7: 4 instead of 8 (page height at +10 % fonts)

        row = 0

        ttk.Label(frm_pac, text="Max Pac Delay (s):").grid(row=row, column=4, sticky="w", padx=20)
        ttk.Spinbox(frm_pac, values=[str(x * 10) for x in range(1, 37)], textvariable=self._max_pac_delay_var,
                    width=6).grid(row=row, column=5, padx=8)

        #row += 1
        ttk.Label(frm_pac, text="TX-File Check Timer (s):").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Spinbox(frm_pac, from_=5, to=360, increment=5, textvariable=self._loop_timer_var, width=6).grid(row=row,
                                                                                                           column=1,
                                                                                                           padx=8)
        # U7-3 line ends and buffer per direction (gap audit, KOORDINATION>GUI-2-30)
        self._pipe_flow = PipeFlowFields(frm_pac, self._getTabStr, pipe_cfg, compact=True)
        self._pipe_flow.frame.grid(row=1, column=0, columnspan=6, sticky='w')

        # ===================================================================
        # 3. Backend Auswahl
        # ===================================================================
        frm_backend = ttk.LabelFrame(tab_pipe, text=f" {self._getTabStr('backen_config')} ")
        frm_backend.pack(fill="x", padx=10, pady=4)

        ttk.Label(frm_backend, text="Backend:").pack(side="left", padx=8, pady=6)
        cb = ttk.Combobox(frm_backend, textvariable=self._backend_var,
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
        self.frm_file = ttk.LabelFrame(tab_pipe, text=" File Backend ")
        self.frm_file.pack(fill="x", padx=10, pady=4)

        row = 0
        ttk.Label(self.frm_file, text=f"{self._getTabStr('tx_file')}:", width=12).grid(row=row, column=0, sticky="w",
                                                                                       padx=8, pady=4)
        ttk.Entry(self.frm_file, textvariable=self._tx_filename_var, width=60).grid(row=row, column=1, sticky="we",
                                                                                   padx=8)
        ttk.Button(self.frm_file, text="...", width=3, command=lambda: self._select_files(tx=True)).grid(row=row,
                                                                                                         column=2,
                                                                                                         padx=4)

        row += 1
        ttk.Label(self.frm_file, text=f"{self._getTabStr('rx_file')}:", width=12).grid(row=row, column=0, sticky="w",
                                                                                       padx=8, pady=4)
        ttk.Entry(self.frm_file, textvariable=self._rx_filename_var, width=60).grid(row=row, column=1, sticky="we",
                                                                                   padx=8)
        ttk.Button(self.frm_file, text="...", width=3, command=lambda: self._select_files(tx=False)).grid(row=row,
                                                                                                          column=2,
                                                                                                          padx=4)
        # U7-3 receive limit and U7-5 folder in one row (the page has no height to spare at +10 % fonts)
        row_rx = ttk.Frame(self.frm_file)
        row_rx.grid(row=2, column=0, columnspan=3, sticky='w', padx=8, pady=(0, 2))
        self._pipe_rx_limit = PipeRxLimitField(row_rx, self._getTabStr, pipe_cfg, side='left')
        self._pipe_folder = PipeFolderLabel(row_rx, self._getTabStr, side='left')
        self.call_var.trace_add('write', lambda *_a: self._show_pipe_folder())
        self._show_pipe_folder()

        self.frm_file.columnconfigure(1, weight=1)

        # ===================================================================
        # 5. TCP / Serial gemeinsame Optionen (nur für tcp-server, tcp-client, serial)
        # ===================================================================
        self.frm_net = ttk.LabelFrame(tab_pipe, text=f" {self._getTabStr('net_ser_opt')} ")
        # wird später gepackt

        row = 0
        # --- Address / Port (nur für TCP) ---
        self.lbl_addr = ttk.Label(self.frm_net, text=f"{self._getTabStr('address')} / {self._getTabStr('port')}:")
        self.lbl_addr.grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.ent_addr = ttk.Entry(self.frm_net, textvariable=self._addr_var, width=30)
        self.ent_addr.grid(row=row, column=1, columnspan=2, sticky="we", padx=8)

        row += 1
        ttk.Label(self.frm_net, text="Send at Init:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Entry(self.frm_net, textvariable=self._send_init_var, width=50).grid(row=row, column=1, columnspan=2,
                                                                                sticky="we", padx=8)

        row += 1
        self.flush_cb = ttk.Checkbutton(self.frm_net, text="Flush RX at Connect", variable=self._flush_rx_var)
        self.flush_cb.grid(row=row, column=1, sticky="w", padx=8, pady=2)

        # U7-4: the station pipe is always on a link; TCP client and serial can build the backend again
        row += 1
        self._pipe_reinit = PipeReinitField(self.frm_net, self._getTabStr, pipe_cfg, on_link=True)
        self._pipe_reinit.frame.grid(row=row, column=1, columnspan=2, sticky="w", padx=8, pady=2)

        row += 1
        ttk.Label(self.frm_net, text="C-Text:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Entry(self.frm_net, textvariable=self._pipe_ctext_var, width=70).grid(row=row, column=1, columnspan=2,
                                                                            sticky="we", padx=8)
        """
        row += 1
        ttk.Label(self.frm_net, text="Encoding:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        ttk.Combobox(self.frm_net, textvariable=self._pipe_encoding_var,
                     values=['UTF-8', 'CP437', 'ISO-8859-1', 'ASCII', 'latin1'], state="readonly", width=15).grid(
            row=row, column=1, sticky="w", padx=8)
        """
        self.frm_net.columnconfigure(1, weight=1)

        # ===================================================================
        # 6. Serial-spezifische Optionen (separat!)
        # ===================================================================
        self.frm_serial = ttk.LabelFrame(tab_pipe, text=f" {self._getTabStr('serial_interface')} ")

        row = 0
        ttk.Label(self.frm_serial, text="Serial Port:").grid(row=row, column=0, sticky="w", padx=8, pady=6)
        available_ports, ports_remote = remote_fields.serial_ports(self)    # PRIO 98: not this computer's
        self.cb_serial_port = ttk.Combobox(self.frm_serial, textvariable=self._serial_port_var, values=available_ports,
                                           width=20)
        if ports_remote:                        # PRIO 98: the core's ports cannot be listed here
            Tooltip(self.cb_serial_port, remote_fields.text(remote_fields.PORTS_KEY))
        self.cb_serial_port.grid(row=row, column=1, padx=8, pady=6)

        ttk.Label(self.frm_serial, text="Baudrate:").grid(row=row, column=2, sticky="w", padx=20)
        self.cb_baud = ttk.Combobox(self.frm_serial,
                                    textvariable=self._baudrate_var,
                                    values=baud_rates,
                                    width=12,
                                    state="readonly")
        self.cb_baud.grid(row=row, column=3, padx=8, pady=6)

        self.frm_serial.columnconfigure(1, weight=1)

        # ########################################################################################
        # ========================================================================================
        # Individual Colors for QSO Window Tab
        tab_colors = ttk.Frame(self._textTab)

        self._color_example_text = tk.Text(tab_colors,
                                           height=5,
                                           width=50,
                                           font=('Courier', 11),
                                           bg=str(self._qso_bg_tx),
                                           fg=str(self._qso_fg_tx)
                                           )
        self._color_example_text.place(x=200, y=10)
        self._color_example_text.insert(tk.END, 'TEST TEXT Test. 1234. 73... ')
        # FG
        ttk.Button(tab_colors,
                  text='TX-Text',
                  command=lambda: self._choose_color('tx_fg')
                  ).place(x=20, y=20)

        # BG
        ttk.Button(tab_colors,
                  text='BG',
                  command=lambda: self._choose_color('tx_bg')
                  ).place(x=20, y=100)


        self._color_example_text_rx = tk.Text(tab_colors,
                                              height=5,
                                              width=50,
                                              font=('Courier', 11),
                                              bg=str(self._qso_bg_tx),
                                              fg=str(self._qso_fg_rx)
                                              )
        self._color_example_text_rx.place(x=200, y=130)
        self._color_example_text_rx.insert(tk.END, 'TEST TEXT Test. 1234. 73... ')
        # FG
        ttk.Button(tab_colors,
                  text='RX-Text',
                  command=lambda: self._choose_color('rx_fg')
                  ).place(x=20, y=140)

        # ===========================================================================================
        #
        # GUI-295: short tab labels (the row was up to 476 px too wide in ES/FR/PT and classic)
        self._textTab.add(tab_ctext,        text=self._getTabStr('st_tab_c'))
        self._textTab.add(tab_byetext,      text=self._getTabStr('st_tab_q'))
        self._textTab.add(tab_infotext,     text=self._getTabStr('st_tab_i'))
        self._textTab.add(tab_loinfotext,   text=self._getTabStr('st_tab_li'))
        self._textTab.add(tab_akttext,      text=self._getTabStr('st_tab_news'))
        self._textTab.add(tab_unknown,      text=self._getTabStr('st_tab_unknown'))
        # PRIO 52 P52-4: text variants per port / schedule (gui/settings/guiStationTextTab.py)
        self.text_variant_tab = StationTextTab(
            self._textTab, self._stat_call, mirror_of(self).get_station_text_cfg(self._stat_call),
            self._load_fm_file, self._station_ports(), normal_texts=self._normal_texts, ansi_on=self._ansi_on,
            normal_ansi=lambda: [k for k in NORMAL_TEXT_KINDS if self._ansi_text_vars[k].get()],
            example_vars=self.example_vars)
        self._textTab.add(self.text_variant_tab, text=self._getTabStr('st_tab_variants'))
        self._textTab.add(tab_pipe,         text='Pipe')
        self._textTab.add(tab_colors,       text=self._getTabStr('st_tab_colors'))
        self._textTab.add(self._winstop_tab(), text='WinSTOP')
        self._pipe_tab = tab_pipe   # selected by the widget: index 5 has not been 'Pipe' since more text tabs came

        self._c_text_ent.bind(          "<KeyRelease>", lambda e:self._chk_umbruch(self._c_text_ent, self._c_text_count_var))
        self._info_text_ent.bind(       "<KeyRelease>", lambda e:self._chk_umbruch(self._info_text_ent, self._i_text_count_var))
        self._long_info_text_ent.bind(  "<KeyRelease>", lambda e:self._chk_umbruch(self._long_info_text_ent, self._li_text_count_var))
        self._akt_info_text_ent.bind(   "<KeyRelease>", lambda e:self._chk_umbruch(self._akt_info_text_ent, self._a_text_count_var))
        self._bye_text_ent.bind(        "<KeyRelease>", lambda e:self._chk_umbruch(self._bye_text_ent, self._b_text_count_var))
        self._update_backend_fields()
        if pipe_cfg:
            self._textTab.select(self._pipe_tab)

        self._init_r_click_menu()

    #=============================================
    def _init_r_click_menu(self):
        """ PRIO 67 stage 2: Cut / Copy / Paste / Select all come from the class menu of every text field
        (guiCL_text_menu); the byte counters follow a paste or cut from the menu or the keys. The C text field
        adds 'default text' to that menu. """
        for text_ent, count_var in ((self._c_text_ent, self._c_text_count_var),
                                    (self._bye_text_ent, self._b_text_count_var),
                                    (self._info_text_ent, self._i_text_count_var),
                                    (self._long_info_text_ent, self._li_text_count_var),
                                    (self._akt_info_text_ent, self._a_text_count_var)):
            for seq in ('<<Paste>>', '<<Cut>>'):
                text_ent.bind(seq, lambda e, w=text_ent, v=count_var: self._after_edit(w, v), add='+')
        for seq in mouse_buttons(self._c_text_ent):
            self._c_text_ent.bind(seq, self._c_text_menu, add='+')

    def _after_edit(self, text_ent, count_var):
        """ after Tk's own <<Paste>> / <<Cut>> (class binding, runs after this widget binding) """
        def update():
            try:
                self._chk_umbruch(text_ent, count_var)
            except tk.TclError:
                pass                    # window closed meanwhile
        text_ent.after_idle(update)

    def _c_text_menu(self, event):
        """ the class text menu plus 'default text' (a copy-paste-show menu: nothing is sent) """
        widget = self._c_text_ent
        menu = None
        try:
            widget.focus_set()
            menu = text_menu.build(widget)
            menu.add_separator()
            menu.add_command(label=self._getTabStr('default_text'), command=self._set_default_c_text,
                             state='normal' if text_menu.editable(widget) else 'disabled')
            popup_menu(menu, event.x_root, event.y_root)
        except tk.TclError:
            pass                        # window closed while opening the menu
        return 'break'

    #=============================================
    def _set_default_c_text(self):
        self._c_text_ent.delete(0.0, tk.END)
        self._c_text_ent.insert(tk.INSERT, self._getTabStr('default_ctext'))
        self._chk_umbruch(self._c_text_ent, self._c_text_count_var)

    #=============================================
    @staticmethod
    def _update_bytes_counter(text_var: tk.StringVar, text: str):
        text_var.set(f"{format_number(len(text))} Bytes")

    def _chk_umbruch(self, tx_widget: tk.Text, bytecounter_var: None or tk.StringVar = None):
        #ind2 = str(int(float(tx_widget.index(tk.INSERT)))) + '.0'
        old_text = tx_widget.get(0.0, tk.END)[:-1]
        text = zeilenumbruch_lines(old_text)
        if hasattr(bytecounter_var, 'set'):
            self._update_bytes_counter(bytecounter_var, text)
        # R73 (live 2.127.90): the cursor stays where it was (was: whole text inserted again, cursor at the end)
        replace_keeping_cursor(tx_widget, text)

    #=============================================
    def _station_ports(self) -> list:
        return [(port_id, str(cfg.get('parm_PortName', '') or ''))
                for port_id, cfg in sorted(mirror_of(self).get_port_CFGs().items()) if isinstance(port_id, int)]

    def _normal_texts(self) -> dict:
        widgets = {'ctx': self._c_text_ent, 'btx': self._bye_text_ent, 'itx': self._info_text_ent,
                   'litx': self._long_info_text_ent, 'atx': self._akt_info_text_ent}
        return {kind: w.get('1.0', tk.END)[:-1] for kind, w in widgets.items()}

    def _read_texts(self) -> dict:
        """ {file name: text} of a stored station from the core; a new station has none """
        if self._stat_call not in mirror_of(self).get_stat_CFG_keys():
            return {}
        answer = core_link.query(self, 'stat.texts', call=self._stat_call)
        if not isinstance(answer, dict):
            logger.warning(f"Station settings: texts of {self._stat_call} not read (no answer of the core)")
            return {}
        if answer.get('skipped'):
            logger.warning(f"Station settings: texts of {self._stat_call} too long, not shown: {answer['skipped']}")
        return dict(answer.get('texts') or {})

    def _text_foot(self, frame, count_var, kind: str, text_widget):
        """ the row below a text: its byte counter (if any) and the switch 'ANSI' of the text (R83-2 D4); packed
        first (below the text): the text gives up rows when the tab is short, not this row """
        row = ttk.Frame(frame)
        if text_widget is not None:
            row.pack(anchor='w', side='bottom', fill='x', before=text_widget)
        else:
            row.pack(anchor='w', fill='x', pady=(4, 0))
        if count_var is not None:
            ttk.Label(row, textvariable=count_var).pack(side='left')
        button = ttk.Button(row, text=self._getTabStr('stx_preview_btn'), command=lambda: self.open_preview(kind))
        button.pack(side='right')
        Tooltip(button, lambda: self._getTabStr('stx_preview_tip'))
        setattr(self, f'_preview_btn_{kind}', button)
        check = ttk.Checkbutton(row, text=self._getTabStr('stx_ansi_text'), variable=self._ansi_text_vars[kind])
        check.pack(side='right', padx=(0, 8))
        Tooltip(check, lambda: self._getTabStr('stx_ansi_text_tip'))
        setattr(self, f'_ansi_check_{kind}', check)
        return row

    def _kind_text(self, kind: str) -> str:
        widget = {'ctx': self._c_text_ent, 'btx': self._bye_text_ent, 'itx': self._info_text_ent,
                  'litx': self._long_info_text_ent, 'atx': self._akt_info_text_ent,
                  'utx': self._unknown_text_ent}[kind]
        return widget.get('1.0', 'end-1c')

    def example_vars(self, ansi: bool):
        """ R83-2 D6: text -> text with the example values (this station's call, Max-Pac, Pac-Len as entered) """
        def _num(var):
            try:
                return int(var.get())
            except (ValueError, TypeError, tk.TclError):
                return 0
        call, max_frame, pac_len = self.call_var.get().upper(), _num(self._max_pac_var), _num(self._len_pac_var)
        return lambda text: M.example_text(text, call, max_frame, pac_len, ansi=ansi)

    def open_preview(self, kind: str):
        """ R83-2 D6: the preview window (gui/text_preview) of a normal text as it would go out, from the
        entered values (the remote GUI too: nothing asked from the core) """
        ansi = bool(self._ansi_text_vars[kind].get())
        tab = {'ctx': 'st_tab_c', 'btx': 'st_tab_q', 'itx': 'st_tab_i', 'litx': 'st_tab_li', 'atx': 'st_tab_news',
               'utx': 'st_tab_unknown'}[kind]
        title = f"{self._getTabStr('tpv_title')}: {self.call_var.get().upper()} - {self._getTabStr(tab)}"
        return open_text_preview(self.own_tab, self._kind_text(kind), ansi=ansi, variables=self.example_vars(ansi),
                                 title=title, tr=self._getTabStr)

    def _ansi_text_list(self) -> list:
        """ the stored form of the switches: normal kinds, then '<variant>.<kind>' of the variants tab """
        normal = [k for k in NORMAL_TEXT_KINDS if self._ansi_text_vars[k].get()]
        return self.text_variant_tab.ansi_keys(normal)

    def _load_fm_file(self, filename: str):
        return self._texts.get(filename)

    def _save_to_file(self, filename: str, data: str):
        """ collected; stat.texts_save writes them after the config of this save (a new station is stored then).
            GCV-14 (KOORDINATION>GUI-323): only a text that differs from the one read - an empty field of a file
            the station does not have is no write """
        if filename in self._deletes:
            self._deletes.remove(filename)
        if data == (self._texts.get(filename) or ''):
            self._writes.pop(filename, None)
            return ''
        self._writes[filename] = data
        return ''

    def _delete_file(self, filename: str):
        """ GCV-14: only a file the station has (read from the core) is deleted - never one that was not read """
        self._writes.pop(filename, None)
        if filename in self._texts and filename not in self._deletes:
            self._deletes.append(filename)

    #=============================================
    def _choose_color(self, fg_bg: str):
        if fg_bg == 'tx_fg':
            col = askcolor(self._qso_fg_tx,
                           title=self._getTabStr('text_color'), parent=self._root_win)
            if not col:
                return
            if col[1] is None:
                return
            self._qso_fg_tx = str(col[1])
            self._color_example_text.configure(fg=str(col[1]))
        elif fg_bg == 'tx_bg':
            col = askcolor(self._qso_bg_tx,
                           title=self._getTabStr('text_color'), parent=self._root_win)
            if not col:
                return
            if col[1] is None:
                return
            self._qso_bg_tx = str(col[1])
            self._color_example_text.configure(bg=str(col[1]))
            self._color_example_text_rx.configure(bg=str(col[1]))
        elif fg_bg == 'rx_fg':
            col = askcolor(self._qso_fg_rx,
                           title=self._getTabStr('text_color'), parent=self._root_win)
            if not col:
                return
            if col[1] is None:
                return
            self._qso_fg_rx = str(col[1])
            self._color_example_text_rx.configure(fg=str(col[1]))

    def _show_conv_hint(self):
        hint = getattr(self, '_conv_hint', None)
        if hint is not None:
            is_conv = self._cli_select_var.get() == CLI_TYP_CONVERSE
            hint.configure(text=self._getTabStr('stat_conv_hint') if is_conv else '')

    def _winstop_tab(self):
        """ WinSTOP name exchange ('?' in its station ID, //SI), a tab of its own: as a row above the text tabs
        it cost the C text tab its height with 10 % wider fonts (fit test, R40) """
        tab = ttk.Frame(self._textTab)
        frame = ttk.Frame(tab)
        frame.pack(padx=50, pady=10, anchor='w')
        ttk.Label(frame, text=self._getTabStr('stx_ws')).pack(anchor='w', pady=(0, 5))
        for key, text in (('qth', '//QTH'), ('loc', '//LOC'),
                          ('si_ask', self._getTabStr('stx_ws_si_ask')),
                          ('si_answer', self._getTabStr('stx_ws_si_answer')),
                          ('all_sysop', self._getTabStr('stx_ws_all'))):
            ttk.Checkbutton(frame, text=text, variable=self._ws_vars[key]).pack(anchor='w', padx=10, pady=2)
        return tab

    def chk_CLI(self, event=None):
        self._show_conv_hint()
        if self._cli_select_var.get() != CLI_TYP_PIPE:
            #self._loop_timer.configure(state='disabled')
            #self._tx_filename.configure(state='disabled')
            #self._rx_filename.configure(state='disabled')
            # self.cli_select_var.set(self.station_setting.stat_parm_cli.cli_name)
            self._c_text_ent.configure(state='normal')
            self._bye_text_ent.configure(state='normal')
            self._info_text_ent.configure(state='normal')
            self._long_info_text_ent.configure(state='normal')
            self._akt_info_text_ent.configure(state='normal')
            self._textTab.select(0)
        else:
            # self.cli_select_var.set('PIPE')  # default value
            self._c_text_ent.configure(state='disabled')
            self._bye_text_ent.configure(state='disabled')
            self._info_text_ent.configure(state='disabled')
            self._long_info_text_ent.configure(state='disabled')
            self._akt_info_text_ent.configure(state='disabled')

            #self._loop_timer.configure(state='normal')
            #self._tx_filename.configure(state='normal')
            #self._rx_filename.configure(state='normal')

            # self.loop_timer_var.set(str(pipe.parm_tx_file_check_timer))
            self._textTab.select(self._pipe_tab)

    def _update_backend_fields(self):
        backend = self._backend_var.get()

        if backend == 'file':
            self.frm_file.pack(fill="x", padx=10, pady=4)
            self.frm_net.pack_forget()
            self.frm_serial.pack_forget()

        elif backend in ['tcp-server', 'tcp-client']:
            self.frm_file.pack_forget()
            self.frm_net.pack(fill="x", padx=10, pady=4)
            self.frm_serial.pack_forget()

            # Address-Feld anzeigen
            self.lbl_addr.grid()
            self.ent_addr.grid()

            # Auto-Reconnect nur bei TCP-Client
            if backend == 'tcp-client':
                # self.reinit_cb.grid()
                self.flush_cb.grid()
            else:
                # self.reinit_cb.grid_remove()
                self.flush_cb.grid_remove()

        elif backend == 'serial':
            self.frm_file.pack_forget()
            self.frm_net.pack(fill="x", padx=10, pady=4)
            self.frm_serial.pack(fill="x", padx=10, pady=4)

            # Address-Feld verstecken, Serial-Felder anzeigen
            self.lbl_addr.grid_remove()
            self.ent_addr.grid_remove()

        else:
            self.frm_file.pack_forget()
            self.frm_net.pack_forget()
            self.frm_serial.pack_forget()
        if self._pipe_reinit.show_for(backend):     # U7-4: TCP client and serial
            self._pipe_reinit.frame.grid()
        else:
            self._pipe_reinit.frame.grid_remove()

    def _select_files(self, tx=True):
        if remote_fields.refuse_picker(self):     # PRIO 98: over the net a path of the core's computer
            return
        filetypes = (
            ('text files', '*.txt'),
            ('All files', '*.*')
        )
        folder = self._show_pipe_folder()
        filenames = fd.askopenfilenames(
            title='Open files',
            initialdir=dialog_dir(folder),          # U7-5: data/pipe/-1-<call>/
            filetypes=filetypes,
            parent=self._root_win)
        if filenames:
            name = stored_name(filenames[0], folder)     # a file in the pipe folder: by its name
            if tx:
                self._tx_filename_var.set(name)
            else:
                self._rx_filename_var.set(name)

    def _show_pipe_folder(self) -> str:
        """ U7-5: the folder data/pipe/-1-<call>/ of the station pipe under the file fields """
        label = getattr(self, '_pipe_folder', None)
        if label is None:
            return ''
        try:
            return label.update(-1, self.call_var.get())
        except tk.TclError:
            return ''

    def prompt_ok(self) -> bool:
        """ The prompt template is one line of at most 60 characters (or empty) """
        return cli_prompt.valid_prompt(self._prompt_var.get())

    def input_errors(self) -> list:
        """ the number fields that are no whole number (field label), checked before anything is taken (Cleanup
        hunt r42: an error in one field threw away the other, or the old pipe configuration was gone already) """
        fields = [('Max-Pac', self._max_pac_var), ('Pac-Len', self._len_pac_var)]
        if self._cli_select_var.get() == CLI_TYP_PIPE:
            fields += [('TX-File Check Timer', self._loop_timer_var), ('Max Pac Delay', self._max_pac_delay_var)]
            backend = self._backend_var.get()
            if backend == 'serial':
                fields.append(('Baud', self._baudrate_var))
            elif backend in ('tcp-server', 'tcp-client') and ':' in self._addr_var.get():
                fields.append(('Port', SimpleNamespace(get=lambda: self._addr_var.get().strip().split(':', 1)[1])))
        bad = []
        for label, var in fields:
            try:
                int(str(var.get()).strip())
            except (ValueError, tk.TclError):
                bad.append(label)
        if self._cli_select_var.get() == CLI_TYP_PIPE:       # U7-3: number and range, before anything is taken
            for field in (getattr(self, '_pipe_flow', None), getattr(self, '_pipe_rx_limit', None)):
                if field is None:
                    continue
                try:
                    field.apply({})
                except (ValueError, tk.TclError):
                    bad.append(field.error_label)
        return bad

    def path_errors(self) -> list:
        """ CORE-264 (E13.88): 'TX'/'RX' when the pipe file breaks the path rule (a new path outside
        data/pipe/<port>-<call>/, symlinks resolved; only a path stored before the start stays) - checked before
        anything is taken, the old pipe configuration stays """
        if self._cli_select_var.get() != CLI_TYP_PIPE:
            return []
        from core.pipe_model import path_errors
        cfg = {'pipe_parm_own_call': self.call_var.get().upper(), 'pipe_parm_port': -1,
               'pipe_parm_pipe_tx': str(self._tx_filename_var.get()),
               'pipe_parm_pipe_rx': str(self._rx_filename_var.get())}
        return [args[0] for _field, _key, args in path_errors(cfg)]

    def set_vars_to_cfg(self):
        with cfg_tx(self) as tx:            # the settings window's transaction if one is open
            return self._set_vars_to_cfg(tx)

    def _set_vars_to_cfg(self, tx):
        # CALL
        call = self.call_var.get().upper()
        self.call_var.set(call)
        old_call = str(self._new_station_setting.get('stat_parm_Call', ''))
        self._stat_call = str(call)
        # self.station_setting.stat_parm_Call = call

        var_maxpac = self._new_station_setting.get('stat_parm_MaxFrame', 0)
        var_paclen = self._new_station_setting.get('stat_parm_PacLen', 0)
        try:
            var_maxpac = int(self._max_pac_var.get())
        except ValueError:
            pass
        try:
            var_paclen = int(self._len_pac_var.get())
        except ValueError:
            pass

        # CLI
        cli_key = self._cli_select_var.get()
        if cli_key not in [CLI_TYP_PIPE]:
            tx.del_pipe_CFG(f'{-1}-{old_call}')
        else:
            # PIPE: the old configuration goes only when the new one is built (input_errors checked before)
            new_pipe_cfg = getNew_pipe_cfg()
            new_pipe_cfg['pipe_parm_own_call']  = call
            new_pipe_cfg['pipe_parm_pipe_tx']   = str(self._tx_filename_var.get())
            new_pipe_cfg['pipe_parm_pipe_rx']   = str(self._rx_filename_var.get())
            try:
                new_pipe_cfg['pipe_parm_pipe_loop_timer'] = int(self._loop_timer_var.get())
            except ValueError:
                new_pipe_cfg['pipe_parm_pipe_loop_timer'] = 10
            new_pipe_cfg['pipe_parm_PacLen']        = var_paclen
            new_pipe_cfg['pipe_parm_MaxFrame']      = var_maxpac
            new_pipe_cfg['pipe_parm_Proto']         = True
            new_pipe_cfg['pipe_parm_permanent']     = True
            new_pipe_cfg['pipe_parm_port']          = -1

            new_pipe_cfg['pipe_parm_MaxPacDelay']   = int(self._max_pac_delay_var.get())

            # Backend-spezifische Adresse korrekt speichern
            backend = self._backend_var.get()
            new_pipe_cfg['pipe_parm_backend'] = backend

            if backend in ['tcp-server', 'tcp-client']:
                addr_str = self._addr_var.get().strip()
                if ':' in addr_str:
                    ip, port = addr_str.split(':', 1)
                    port = int(port)
                else:
                    ip, port = addr_str, 8023
                new_pipe_cfg['pipe_be_address'] = (ip.strip(), port)

            elif backend == 'serial':
                port = self._serial_port_var.get().strip()
                try:
                    baud = int(self._baudrate_var.get())
                except Exception as _ex:
                    _ex = _ex
                    baud = 9600
                new_pipe_cfg['pipe_be_address'] = (port, baud)

            # Rest wie gehabt
            new_pipe_cfg['pipe_be_send_at_init']     = self._send_init_var.get()
            new_pipe_cfg['pipe_parm_c_text']         = self._pipe_ctext_var.get()
            new_pipe_cfg['pipe_be_flush_rx_at_init'] = bool(self._flush_rx_var.get())
            keep_stored(new_pipe_cfg, self._stored_pipe_cfg)       # U7: nothing without a field is reset
            self._pipe_reinit.apply(new_pipe_cfg, backend)          # U7-4
            self._pipe_flow.apply(new_pipe_cfg)                     # U7-3 (ValueError: see input_errors)
            self._pipe_rx_limit.apply(new_pipe_cfg)
            within_pipe_limits(new_pipe_cfg)                        # E13.102: else set_pipe_CFG refuses it
            #new_pipe_cfg['pipe_parm_txt_encoder']    = self._pipe_encoding_var.get()

            tx.del_pipe_CFG(f'{-1}-{old_call}')
            tx.set_pipe_CFG(new_pipe_cfg)

        #######################################################
        # self.station_setting.stat_parm_cli_cfg = dict(stat_parm_cli_cfg)
        self._save_to_file(self._stat_call + '.ctx', self._c_text_ent.get('1.0', tk.END)[:-1])
        self._save_to_file(self._stat_call + '.btx', self._bye_text_ent.get('1.0', tk.END)[:-1])
        self._save_to_file(self._stat_call + '.itx', self._info_text_ent.get('1.0', tk.END)[:-1])
        self._save_to_file(self._stat_call + '.litx', self._long_info_text_ent.get('1.0', tk.END)[:-1])
        self._save_to_file(self._stat_call + '.atx', self._akt_info_text_ent.get('1.0', tk.END)[:-1])
        u_text = self._unknown_text_ent.get('1.0', tk.END)[:-1]
        if u_text.strip():
            self._save_to_file(self._stat_call + '.utx', u_text)
        else:
            self._delete_file(self._stat_call + '.utx')          # no file: the PoPT line again
        # text variants (PRIO 52): files written/deleted only now; errors were checked before (_text_vali)
        text_cfg = self.text_variant_tab.apply(self._stat_call, self._save_to_file, self._delete_file)
        if text_cfg:
            self._new_station_setting[STATION_TEXT_KEY] = text_cfg
        elif text_cfg is not None:
            self._new_station_setting.pop(STATION_TEXT_KEY, None)

        # prompt template: '' (and the PoPT preset) = PoPT prompt, key not stored
        prompt = cli_prompt.normalize_prompt(self._prompt_var.get())
        if prompt and prompt != cli_prompt.PROMPT_POPT:
            self._new_station_setting[cli_prompt.PROMPT_KEY] = prompt
        else:
            self._new_station_setting.pop(cli_prompt.PROMPT_KEY, None)

        # WinSTOP switches: stored only when they differ from the defaults
        ws_cfg = cli_winstop.normalize_winstop_cfg({k: bool(v.get()) for k, v in self._ws_vars.items()})
        if ws_cfg != cli_winstop.DEFAULTS:
            self._new_station_setting[cli_winstop.WINSTOP_KEY] = ws_cfg
        else:
            self._new_station_setting.pop(cli_winstop.WINSTOP_KEY, None)

        #######################################################
        # New CFG
        self._new_station_setting['stat_parm_Call']             = str(call)
        self._new_station_setting['stat_parm_Name']             = str(self._name_var.get())
        # self._new_station_setting['stat_parm_is_Digi'] = bool(self._digi_set_var.get())
        self._new_station_setting['stat_parm_cli']              = str(cli_key)
        self._new_station_setting['stat_parm_PacLen']           = int(var_paclen)
        self._new_station_setting['stat_parm_MaxFrame']         = int(var_maxpac)
        self._new_station_setting[STAT_ANSI_KEY]                = bool(self._ansi_var.get())     # R83-2 D5
        ansi_list = self._ansi_text_list()                      # R83-2 D4: stored only when a switch is on
        if ansi_list:
            self._new_station_setting[ANSI_TEXTS_KEY] = ansi_list
        else:
            self._new_station_setting.pop(ANSI_TEXTS_KEY, None)
        self._new_station_setting['stat_parm_qso_col_text_tx']  = str(self._qso_fg_tx)
        self._new_station_setting['stat_parm_qso_col_text_rx']  = str(self._qso_fg_rx)
        self._new_station_setting['stat_parm_qso_col_bg']       = str(self._qso_bg_tx)


        if old_call != call and old_call:
            # renamed: the old station goes once the new one is stored (cfg.set never removes a station: the
            # core's stat.delete does, CONFIG>KOORDINATION-140 no. 23, R56)
            tx.on_done(lambda failed: None if failed else core_link.call(self._root_win, 'stat.delete', call=old_call))

        if old_call != call or not self._was_stored:
            # a new or renamed station gets its digi entry; GCV-14: an OK on a stored one wrote the defaults
            tx.set_digi_CFG_f_call(call, tx.get_digi_CFG_for_Call(call))
        self._send_texts(tx, call)

    def _send_texts(self, tx, call: str):
        """ the collected text files go to the core after the cfg.set of this transaction (stat.texts_save): the
        core knows a new or renamed station then """
        if not (self._writes or self._deletes):
            return
        tx.call('stat.texts_save', call=call, writes=dict(self._writes), deletes=list(self._deletes))
        self._texts.update(self._writes)
        for name in self._deletes:
            self._texts.pop(name, None)
        self._writes, self._deletes = {}, []

    def get_new_stat_sett(self):
        return self._new_station_setting

class StationSettingsWin(ttk.Frame):
    def __init__(self, tabctl, root_win=None):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win       # the settings window: its main window's client carries stat.delete
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._old_cfg   = self._get_config()
        self.style_name = root_win.style_name
        ####################################
        # Frames
        upper_frame = ttk.Frame(self)
        btn_frame   = ttk.Frame(self)
        btn_frame.pack(  fill='x',   expand=False, pady=10, padx=10)
        upper_frame.pack(fill='both', expand=True)
        ####################################
        # New Station, Del Station Buttons
        new_st_bt = ttk.Button(btn_frame,
                              text=self._getTabStr('new_stat'),
                              width=10,
                              command=self._new_stat_btn_cmd)
        del_st_bt = tk.Button(btn_frame,
                              text=self._getTabStr('delete'),
                              bg="red3",
                              width=10,
                              command=self._del_station_btn,
                              relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                              highlightthickness=0,
                              )

        new_st_bt.pack(side='left',  anchor='w')
        del_st_bt.pack(side='right', anchor='e')
        ####################################
        # Tab
        # Root Tab
        self._tabControl = ScrollNotebook(upper_frame)  # GUI-2-154: one tab per station, ◀ ▶ when many
        self._tabControl.pack(fill='both', expand=True)
        # Tab Vars
        # self.tab_index = 0
        self._tab_list = []
        # Tab Frames ( Station Setting )
        # the tabs edit their station config in place: a copy of their own (the mirror's copy is shared, R58)
        new_stat_settings = copy.deepcopy(mirror_of(self).get_stat_CFGs())
        for k, cfg in new_stat_settings.items():
            tab = StatSetTab(cfg, self._tabControl, self)
            self._tab_list.append(tab)
            self._tabControl.add(tab.own_tab, text=k)

    def _call_vali(self):
        for el in self._tab_list:
            call = el.call_var.get().upper()
            if not validate_ax25Call(call):
                call_vali_warning(self)
                el.call.select_range(0, 'end')
                return False
        return True

    def _text_vali(self):
        """ Text variants with errors: nothing is taken, like an invalid call (PRIO 52 P52-4) """
        for el in self._tab_list:
            if not el.prompt_ok():
                self._tabControl.select(self._tab_list.index(el))
                messagebox.showerror(self._getTabStr('stx_prompt'), self._getTabStr('stx_prompt_err'), parent=self)
                return False
            if el.text_variant_tab.errors():
                self._tabControl.select(self._tab_list.index(el))
                messagebox.showerror(self._getTabStr('stx_tab'),
                                     self._getTabStr('stx_save_err').format(el.call_var.get().upper()), parent=self)
                return False
        return True

    def _number_vali(self):
        """ no whole number in a number field: nothing is taken, the tab and the fields are shown """
        for el in self._tab_list:
            bad = el.input_errors()
            if bad:
                self._tabControl.select(self._tab_list.index(el))
                messagebox.showerror(self._getTabStr('stat_num_err_title'),
                                     self._getTabStr('stat_num_err').format(', '.join(bad)), parent=self)
                return False
        return True

    def _path_vali(self):
        """ CORE-264: a pipe file outside its folder (new) - nothing is taken, the tab is shown """
        for el in self._tab_list:
            bad = el.path_errors() if hasattr(el, 'path_errors') else []
            if bad:
                self._tabControl.select(self._tab_list.index(el))
                messagebox.showerror(self._getTabStr('stat_num_err_title'),
                                     self._getTabStr('ptab_pipe_err_path').format(', '.join(bad)), parent=self)
                return False
        return True

    def _set_all_vars_to_cfg(self) -> bool:
        if not self._call_vali() or not self._text_vali() or not self._number_vali() or not self._path_vali():
            return False
        dbl_calls = []
        for el in self._tab_list:
            call = el.call_var.get().upper()
            if call not in dbl_calls:
                el.set_vars_to_cfg()
                self._tabControl.tab(self._tab_list.index(el), text=call)
                self._tabControl.relayout_soon()     # the tab got wider or narrower
                dbl_calls.append(call)
            else:
                el.call_var.set(getNew_station_cfg().get('stat_parm_Call', 'NOCALL'))
        return True

    def _save_cfg_to_file(self):
        with cfg_tx(self) as tx:
            self._set_stat_confs(tx)

    def _set_stat_confs(self, tx):
        for conf in self._tab_list:
            new_stat_conf = conf.get_new_stat_sett()
            if new_stat_conf.get('stat_parm_Call', '') != getNew_station_cfg().get('stat_parm_Call', ''):
                tx.set_stat_CFG_fm_conf(new_stat_conf)      # the core writes the station file when it applies it

    def _new_stat_btn_cmd(self):
        new_sett = getNew_station_cfg()
        tab = StatSetTab(new_sett, self._tabControl, self)
        self._tabControl.add(tab.own_tab, text=new_sett.get('stat_parm_Call', 'NOCALL'))
        self._tabControl.select(len(self._tab_list))
        self._tab_list.append(tab)

    def _del_station_btn(self):
        msg = AskMsg(titel=self._getTabStr('del_station_hint_1'), message=self._getTabStr('del_station_hint_2'), parent_win=self)
        if msg:
            try:
                ind = self._tabControl.index('current')
            except tk.TclError:
                pass
            else:
                tab: StatSetTab = self._tab_list[ind]
                call = tab.call_var.get()
                if call not in self._get_config():
                    self._station_deleted(tab, True, '')        # never saved: only its tab goes
                    return
                # the core deletes config, digi and pipe entries and the user data (stat.delete, saves at once)
                job, why = core_link.call_then_try(self, 'stat.delete',
                                                   lambda ok, error: self._station_deleted(tab, ok, error), call=call)
                if not job:     # refused at once (from afar: a rule of the core) or no core - its reason (R71)
                    self._station_deleted(tab, False, why or core_link.NO_CORE)
        else:
            messagebox.showinfo(self._getTabStr('aborted'), self._getTabStr('lob3'), parent=self)

    def _station_deleted(self, tab, ok: bool, error: str):
        """ the core answered stat.delete (or the tab was never saved): the tab goes """
        if not ok:
            logger.error(f"Station settings: station not deleted: {error}")
            try:            # R71 #6: the user sees it, not only the log
                messagebox.showwarning(self._getTabStr('del_station_warning_1'),
                                       self._getTabStr('cfg_settings_refused').format(f'stat.delete: {error}'),
                                       parent=self)
            except tk.TclError:
                pass        # settings window closed meanwhile: the log line stays
            return
        try:
            if tab in self._tab_list:
                self._tab_list.remove(tab)
                self._tabControl.forget(tab.own_tab)
            messagebox.showwarning(self._getTabStr('del_station_warning_1'), self._getTabStr('del_station_warning_2'),
                                   parent=self)
        except tk.TclError:
            pass                    # settings window closed meanwhile: the station is gone all the same

    def clear_clipboard(self):
        self.clipboard_clear()

    def append_clipboard(self, text: str):
        self.clipboard_append(text)

    def get_clipboard(self):
        try:
            return self.clipboard_get()
        except tk.TclError:
            logger.warning("guiStationSettings: TclError Clipboard no STR")
            return ''

    def _get_config(self):
        return dict(mirror_of(self, module_globals=globals()).get_stat_CFGs())

    def save_config(self):
        """ errors: the settings window keeps OK from closing (K7); nothing is taken then (Cleanup hunt r42) """
        self.errors = []
        with cfg_tx(self) as tx:
            if not self._set_all_vars_to_cfg():
                self.errors = ['stat_settings']
                return False
            self._save_cfg_to_file()
            return self._old_cfg != dict(tx.get_stat_CFGs())

