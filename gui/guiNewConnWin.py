import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, Menu, messagebox

from cfg.popt_config import POPT_CFG
from gui.settings.port_settings.radio_ports import VIRTUAL_PORT_TYPES
from fnc.ax25_fnc import get_list_fm_viaStr
from fnc.socket_fnc import get_ip_by_hostname, check_ip_add_format
from fnc.str_fnc import get_strTab
from gui.guiMain.chan_mine import net_operator, own_calls, remote_system_on
from gui.guiMain.ui_access import core_call, core_query, mirror_of
from gui.guiToplevelBase import PoPTToplevel
from ax25.ax25_l2.ax25_path import duplicate_digi      # R41 3a (DEV-AX25)
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.gui_classes.guiCL_popup import popup_menu
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui import new_conn_local as nl
from gui.new_conn_model import FAV_MAX, add_fav, clean_favs, default_own_call, fav_refusal, history_rows, \
    join_target, local_bases, local_call, local_ssids, move_fav, port_label, remove_fav, row_values, \
    split_target, stamp, sysop_call
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import bind_menu

CONN_HISTORY_MAX = 100      # cleanup 13g (user decision 2026-12-18): oldest entries drop out
JOB_POLL_MS = 100           # Fern-GUI S2: how often the dialog looks for the job_done of its connect
HELP_TOPIC = 'newconn'      # data/help/<lang>/topics/newconn.txt (N191)
NEW_CONN_CALL_ACTIONS = ('route', 'userdb')     # PRIO 149 stage 2: list rows (connecting is the window's own)
# PRIO 142: the window and its fonts (named fonts: scale_fonts / +10 % reach them; fixed tuples did not)
WIN_SIZE = (840, 320)       # F1
WIN_MAX = (1280, 720)       # the smallest screen of the fit rules
FIT_RESERVE = 32            # px more width when it grows: font metrics differ between machines (N191 fit)
PORTS_PER_ROW = 5           # more ports: a second row of buttons
PORT_ROW_W = 460            # px: a row of port buttons breaks before it gets wider (long names, 12 ports)
LABEL_W = 6                 # label column of the form (Ziel, via, AXIP, Als)
FORM_FONT = 'TkFixedFont'
HINT_FONT = 'TkSmallCaptionFont'
BTN_PAD = 8                 # px: text padding of a tk.Button (padx 1 + border 2 + highlight + slack)
BTN_FONT = 'TkHeadingFont'
FAV_ROWS_SHOWN = 4
HIST_ROWS_SHOWN = 5


def radio_port_rows(ports) -> list:
    """ Fern-GUI S2: sorted ids of the radio ports from the 'ports' snapshot {port_id: row}; virtual ports (row
    'virtual', or a type in VIRTUAL_PORT_TYPES) are left out like radio_port_ids did on the live ports """
    out = []
    for port_id, row in dict(ports or {}).items():
        row = row or {}
        if row.get('virtual') or str(row.get('type', '') or '').upper() in VIRTUAL_PORT_TYPES:
            continue
        out.append(port_id)
    return sorted(out)


def is_masked(text) -> bool:
    """ an address the core masked for a network client ('***', the security area's '***#<hex>' tokens,
    core/ui_port/leaks.REDACTED): never written back as an address """
    return str(text or '').strip().startswith('***')


def trim_conn_history(hist: dict, limit: int = CONN_HISTORY_MAX) -> dict:
    """ Keep the newest `limit` entries in place (dict insertion order: oldest first). """
    for key in list(hist.keys())[:max(0, len(hist) - limit)]:
        del hist[key]
    return hist


def getNew_ConnHistory(own_call: str,
                       ssid: int,
                       dest_call: str,
                       add_str: str,
                       port_id: int):
    return {
        'own_call': str(own_call),
        'ssid': int(ssid),
        'dest_call': str(dest_call),
        'address_str': str(add_str),
        'port_id': int(port_id),
    }


class NewConnWin(PoPTToplevel):
    """ PRIO 142 (R75): two columns - left the form (port, target, via, AXIP, own call / SSID / channel, buttons),
    right the favourites and the history as lists (gui/new_conn_model.py, decisions F1-F4 there) """
    def __init__(self, root_gui):
        # AP-9b: only the window boilerplate comes from PoPTToplevel; registration (new_conn_win, once
        # built) and closing (_destroy_new_conn_win, destroy_win is its alias) are unchanged
        super().__init__(root_gui, title=get_strTab('newcon_title', POPT_CFG.get_guiCFG_language()),
                         size=WIN_SIZE, offset=(0, 0))     # PRIO 142 F1: 840x320 (was 660x230, N191)
        self._main          = root_gui
        # Fern-GUI S2: the core only through the facade (queries, commands, job_done), never the live handler
        self._ui            = root_gui.get_ui_client()      # None: the core has no UI port (nothing connects)
        self._ui_sub        = subscribe_or_none(self._ui, self._on_ui_event, {'job_done'}, 'new_conn_win')  # R66
        self._pending       = None      # (job id, address string, history entry, ch_id) of the running connect
        self._conn_hist     = self._main.connect_history
        # PRIO 108 d (G4): the remote GUI's operator connects only with its account call (and its SSIDs) on the
        # ports where that is a station, never locally; without gui.remote_system the core refuses any connect
        self._operator      = net_operator(root_gui)
        self.attributes("-topmost", True)
        #################################################
        # Vars
        ch_id = self._main.guiChannels.get_free_channel(self._main.channel_index)
        self._port_index                 = 0
        self._port_btn: {int: tk.Button} = {}
        self._call_txt_inp_var           = tk.StringVar(self)
        self._via_var                    = tk.StringVar(self)       # PRIO 142 F2
        self._own_call_var               = tk.StringVar(self)
        self._own_ssid_var               = tk.StringVar(self)
        self._ch_id_var                  = tk.StringVar(self, value=str(ch_id))
        self._axip_ip_var                = tk.StringVar(self)
        self._axip_port_var              = tk.StringVar(self)
        self._ax_ip_ip                   = None
        self._ax_ip_port                 = None
        self._sysop                      = self._sysop_call()        # PRIO 142 (b)
        # N191 'Local (internal)': own station -> another own station over the local interlink (no port)
        self._local                      = False
        self._local_btn                  = None
        self._local_stations             = []       # local_stations() of the core, asked when the button is pressed
        self._local_dest                 = {}       # label in the destination list -> call
        #################################################
        main_f = ttk.Frame(self)
        main_f.pack(expand=True, fill=tk.BOTH)
        main_f.columnconfigure(0, weight=3)
        main_f.columnconfigure(1, weight=2)
        main_f.rowconfigure(0, weight=1)
        left = ttk.Frame(main_f)
        left.grid(row=0, column=0, sticky='nsew', padx=(10, 4), pady=(6, 4))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(5, weight=1)
        self._left = left
        right = ttk.Frame(main_f)
        right.grid(row=0, column=1, sticky='nsew', padx=(4, 10), pady=(6, 4))
        self._right = right
        #################################################
        #
        port_btn_frame   = ttk.Frame(left, borderwidth=3)
        dest_call_frame  = ttk.Frame(left, borderwidth=3)
        self._via_frame  = ttk.Frame(left, borderwidth=3)
        self._axip_frame = ttk.Frame(left, borderwidth=3)
        own_call_frame   = ttk.Frame(left, borderwidth=3)
        self._own_call_frame = own_call_frame
        lower_btn_frame  = ttk.Frame(left, borderwidth=6)

        port_btn_frame.grid(  row=0, column=0, sticky='ew')
        dest_call_frame.grid( row=1, column=0, sticky='ew', padx=4)
        self._via_frame.grid( row=2, column=0, sticky='ew', padx=4)
        self._axip_frame.grid(row=3, column=0, sticky='ew', padx=4)
        own_call_frame.grid(  row=4, column=0, sticky='ew', padx=4)
        lower_btn_frame.grid( row=5, column=0, sticky='sew')

        ports = self._ports()
        self._ports_seen = ports
        port_list = radio_port_rows(ports)
        if self._operator:
            port_list = [port for port in port_list if self._calls_of(port, ports)]     # Audit 122 A2: one 'ports'
            if port_list and self._port_index not in port_list:
                self._port_index = port_list[0]
        for port in port_list:
            # PRIO 142: 'Nr Name' in full, a new row from the 6th port or a full row on (the window never scrolls)
            btn = tk.Button(port_btn_frame,
                            text=port_label(ports, port),
                            bg="red",
                            height=1,
                            command=lambda l_port=port: self._set_port_index(l_port),
                            relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                            highlightthickness=0,
                            )
            self._port_btn[port] = btn
        # N191: after the port buttons, same look; no port, no path, no frame on air
        self._local_btn = tk.Button(port_btn_frame,
                                    text=self._getTabStr('gtab_newcon_local'),
                                    bg="red",
                                    height=1,
                                    command=self._set_local,
                                    relief="flat",
                                    highlightthickness=0,
                                    )
        self._local_tip = Tooltip(self._local_btn, self._getTabStr('gtab_newcon_local_tip'))
        if self._operator:
            self._local_btn = None              # G4: no local connect from the net (never packed)
        self._wrap_buttons(list(self._port_btn.values()) + ([self._local_btn] if self._local_btn else []))

        dest_call_frame.columnconfigure(1, weight=1)
        ttk.Label(dest_call_frame, text=f"{self._getTabStr('ziel')}:", width=LABEL_W).grid(row=0, column=0, sticky='w')
        self._call_txt_inp = ttk.Combobox(dest_call_frame,
                                          font=FORM_FONT,
                                          values=self._hist_keys(),
                                          textvariable=self._call_txt_inp_var
                                          )
        self._call_txt_inp.bind("<<ComboboxSelected>>", self._set_fm_conn_hist)
        self._call_txt_inp.bind("<FocusOut>", self._split_target)      # F2: 'MD7USR MD9DIG' -> via MD9DIG
        self._call_txt_inp.grid(row=0, column=1, sticky='ew', padx=(4, 0))
        ############
        # via (PRIO 142 F2)
        self._via_frame.columnconfigure(1, weight=1)
        ttk.Label(self._via_frame, text=self._getTabStr('gtab_newcon_via'), width=LABEL_W).grid(row=0, column=0,
                                                                                               sticky='w')
        self._via_ent = ttk.Entry(self._via_frame, textvariable=self._via_var, font=FORM_FONT)
        self._via_ent.grid(row=0, column=1, sticky='ew', padx=(4, 0))
        ttk.Label(self._via_frame, text=self._getTabStr('gtab_newcon_via_hint'),
                  font=HINT_FONT).grid(row=1, column=1, sticky='w', padx=(4, 0))
        ############
        # AXIP: always in its place (the window does not jump), usable only on an AXIP port
        ttk.Label(self._axip_frame, text='AXIP', width=LABEL_W).pack(side=tk.LEFT)
        self._ax_ip_ip = \
            (
                ttk.Label(self._axip_frame, text='IP:'),
                ttk.Entry(self._axip_frame,
                          textvariable=self._axip_ip_var,
                          font=FORM_FONT,
                          width=15),
            )
        self._ax_ip_ip[0].pack(side=tk.LEFT, padx=(4, 0))
        self._ax_ip_ip[1].pack(side=tk.LEFT, padx=4)
        self._ax_ip_port = \
            (
                ttk.Label(self._axip_frame, text='Port:'),
                ttk.Entry(self._axip_frame,
                          textvariable=self._axip_port_var,
                          font=FORM_FONT,
                          width=6)
            )
        self._ax_ip_port[0].pack(side=tk.LEFT, padx=(6, 0))
        self._ax_ip_port[1].pack(side=tk.LEFT, padx=4)
        self._axip_hint = ttk.Label(self._axip_frame, text=self._getTabStr('gtab_newcon_axip_only'), font=HINT_FONT)
        self._axip_hint.pack(side=tk.LEFT, padx=(2, 0))

        ############
        # Own Call
        ttk.Label(own_call_frame, text=self._getTabStr('gtab_newcon_as'), width=LABEL_W).pack(side=tk.LEFT)
        opt = ['NOCALL']
        if self._port_index in self._ports():
            opt = self._stat_calls(self._port_index)
            if not opt:
                opt = ['NOCALL']
        first = default_own_call(opt, self._sysop) or opt[0]
        opt = [first] + opt
        self._own_call_dd_men = ttk.OptionMenu(own_call_frame,
                                              self._own_call_var,
                                              *opt,
                                               )
        self._own_call_dd_men.pack(side=tk.LEFT, padx=(4, 0))
        self._own_call_dd_men.bind("<ButtonRelease-1>", self._set_ssid)
        self._own_call_var.set(opt[0])
        self._own_call_var.trace_add('write', self._own_call_changed)     # N191: the destination list follows
        ################################
        # Own SSID
        ssid_frame = ttk.Frame(own_call_frame)
        if not self._operator:                      # G4: the account's calls come with their SSID
            ssid_frame.pack(side=tk.LEFT, padx=(8, 0))
        self._ssid_frame = ssid_frame               # N191: hidden for a local connect (own call = the station)
        ttk.Label(ssid_frame,
                  text='SSID',
                  ).pack(side=tk.LEFT, padx=(0, 4))
        #####
        free_ssid_list = self._free_ssids(self._own_call_var.get())
        if not free_ssid_list:
            free_ssid_list = ['', '']
        else:
            free_ssid_list = [free_ssid_list[0]] + free_ssid_list
        self._own_ssid_men = ttk.OptionMenu(ssid_frame,
                                               self._own_ssid_var,
                                               *free_ssid_list)
        self._own_ssid_men.pack(side=tk.LEFT, padx=2)
        self._own_ssid_var.set(free_ssid_list[0])
        # PRIO 142 (a): for 'Local (internal)' the SSIDs of own stations only (packed in local mode)
        self._local_ssid_var = tk.StringVar(self)
        self._local_ssid_frame = ttk.Frame(own_call_frame)
        ttk.Label(self._local_ssid_frame, text='SSID').pack(side=tk.LEFT, padx=(0, 4))
        self._local_ssid_men = ttk.OptionMenu(self._local_ssid_frame, self._local_ssid_var, '', '')
        self._local_ssid_men.pack(side=tk.LEFT, padx=2)
        self._local_ssid_var.trace_add('write', self._own_call_changed)
        ##################################################
        # CH-ID
        ch_id_frame = ttk.Frame(own_call_frame)
        ch_id_frame.pack(side=tk.LEFT, padx=(10, 0))
        self._ch_id_frame = ch_id_frame
        ch_opt = self._main.guiChannels.get_all_free_channels()
        if not ch_opt:
            ch_opt = ['']
        ch_opt = [ch_id] + ch_opt

        ttk.Label(ch_id_frame,
                  text=self._getTabStr('channel'),
                  ).pack(side=tk.LEFT, padx=(0, 4))
        ch_id_opt = ttk.OptionMenu(ch_id_frame,
                                   self._ch_id_var,
                                   *ch_opt)
        ch_id_opt.pack(side=tk.LEFT)
        ############
        # BTN
        conn_btn = tk.Button(lower_btn_frame,
                             text=self._getTabStr('gtab_newcon_connect'),
                             font=BTN_FONT,
                             bg="green",
                             relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                             highlightthickness=0,
                             command=self._process_new_conn_win)
        conn_btn.pack(side=tk.LEFT, padx=4)
        self._note = ttk.Label(lower_btn_frame, text='', foreground='red', font=HINT_FONT, wraplength=220)
        self._note.pack(side=tk.LEFT, padx=4)      # PRIO 142 (a): a refusal said in the window, not only in the QSO
        self._conn_btn = conn_btn
        self._conn_off_tip = None
        if self._operator and not remote_system_on(root_gui):
            # G4: the station has the remote GUI's connects switched off - grey, the reason on the button
            conn_btn.configure(state='disabled', bg='grey')
            self._conn_off_tip = Tooltip(conn_btn, self._getTabStr('rcon_connect_remote_off'))
        abort_btn = ttk.Button(lower_btn_frame,
                               text=self._getTabStr('cancel'),
                               command=lambda: self._destroy_new_conn_win())
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E, padx=4)
        help_btn = HelpButton(lower_btn_frame, self._help_text(), title=self._getTabStr('newcon_title'))
        help_btn.pack(side=tk.RIGHT, anchor=tk.E)
        ##############
        # right column: favourites and history (PRIO 142)
        self._favs = clean_favs(getattr(self._main, 'connect_favs', None))
        self._fav_rows = {}         # tree iid -> index in self._favs
        self._hist_rows = {}        # tree iid -> history key
        self._init_lists(right)
        ##############
        # KEY BINDS
        self.bind('<Return>',   lambda event: self._process_new_conn_win())
        self.bind('<KP_Enter>', lambda event: self._process_new_conn_win())
        self.bind('<Escape>',   lambda event: self._destroy_new_conn_win())
        ##############
        # Menubar
        self._init_menubar()
        self._main.toplevel_manager.new_conn_win = self
        ##############
        self._set_port_btn()

        self._call_txt_inp.focus_set()
        self._set_port_index(self._port_index)
        self._fit_size()
        # R83 (user bug): in the remote GUI the lists are the remote station's - asked now, shown when they come
        refresh = getattr(getattr(self._main, 'conn_lists', None), 'refresh', None)
        if callable(refresh):
            refresh(self._lists_came)

    def _lists_came(self):
        """ the station's lists arrived (remote GUI): favourites, history and the target suggestions anew """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._favs = clean_favs(getattr(self._main, 'connect_favs', None))
        self._conn_hist = self._main.connect_history
        self._call_txt_inp.configure(values=self._hist_keys())
        self._fill_favs()
        self._fill_hist()

    def _hist_store(self, add=None, delete: str = ''):
        """ R83: one change of the history stored at once as that change (gui/new_conn_lists.py: the station's
        lists, in the remote GUI over the facade) - never the dialog's whole copy, which may be older than what
        another GUI of the station stored meanwhile. A main without conn_lists (stand-ins) keeps the same dict """
        conn_lists = getattr(self._main, 'conn_lists', None)
        if conn_lists is None:
            return
        if add is not None:
            conn_lists.add_history(*add)
        if delete:
            conn_lists.del_history(delete)

    def _fit_size(self):
        """ F1 'about 840x320': larger only when the content asks for it (many ports, wide fonts), never over
        WIN_MAX - the window never scrolls """
        try:
            self.update_idletasks()
            want_w = min(WIN_MAX[0], max(WIN_SIZE[0], self.winfo_reqwidth() + FIT_RESERVE))
            want_h = min(WIN_MAX[1], max(WIN_SIZE[1], self.winfo_reqheight()))
            # R83 (TESTWACHE Win desktop): compared with the window as it is, not with WIN_SIZE - on Windows the
            # menu bar (built after the size was set) takes its height from the 840x320: the window was 840x300
            # and the help button cut by 14 px
            if (want_w, want_h) != (self.winfo_width(), self.winfo_height()):
                self.geometry(f'{want_w}x{want_h}')
        except tk.TclError:
            pass

    @staticmethod
    def _wrap_buttons(buttons):
        """ the port buttons in rows: at most PORTS_PER_ROW, never wider than PORT_ROW_W (measured text) """
        row = col = width = 0
        for btn in buttons:
            try:
                need = tkfont.Font(font=btn.cget('font')).measure(btn.cget('text')) + 2 * BTN_PAD + 3
            except tk.TclError:
                need = 0
            if col and (col >= PORTS_PER_ROW or width + need > PORT_ROW_W):
                row, col, width = row + 1, 0, 0
            btn.grid(row=row, column=col, padx=(0, 3), pady=1, sticky='w')
            row, col, width = row, col + 1, width + need

    # ------------------------------------------------------------ PRIO 142 lists
    def _init_lists(self, right):
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        right.rowconfigure(4, weight=1)
        cols = ('dest', 'via', 'port')
        heads = ('gtab_newcon_col_dest', 'gtab_newcon_col_via', 'gtab_newcon_col_port')
        widths = (90, 110, 80)
        ttk.Label(right, text=self._getTabStr('gtab_newcon_favs')).grid(row=0, column=0, sticky='w')
        self._fav_tree = self._tree(right, 1, cols, heads, widths, FAV_ROWS_SHOWN)
        btns = ttk.Frame(right)
        btns.grid(row=2, column=0, sticky='w', pady=(2, 4))
        ttk.Button(btns, text=self._getTabStr('gtab_newcon_fav_add'), command=self.add_fav).pack(side=tk.LEFT)
        ttk.Button(btns, text=self._getTabStr('gtab_newcon_fav_del'), command=self.remove_fav).pack(side=tk.LEFT,
                                                                                                  padx=(4, 0))
        ttk.Label(right, text=self._getTabStr('gtab_newcon_recent')).grid(row=3, column=0, sticky='w')
        self._hist_tree = self._tree(right, 4, cols, heads, widths, HIST_ROWS_SHOWN)
        self._fav_tree.tag_configure('grey', foreground='grey')
        for tree, pick, menu in ((self._fav_tree, self._on_fav_pick, self._fav_menu),
                                 (self._hist_tree, self._on_hist_pick, self._hist_menu)):
            tree.bind('<<TreeviewSelect>>', lambda _e, f=pick: f())                  # F4: a click fills
            tree.bind('<Double-1>', lambda _e, f=pick: f(connect=True))              # F4: a double click connects
            bind_menu(tree, menu, add=None)                                      # GUI-2-166 (Mac M2)
        self._fav_tree.bind('<Control-Up>', lambda _e: self.move_fav(-1) or 'break')     # F3
        self._fav_tree.bind('<Control-Down>', lambda _e: self.move_fav(1) or 'break')
        self._fill_favs()
        self._fill_hist()

    @staticmethod
    def _tree(parent, row, cols, heads, widths, height):
        box = ttk.Frame(parent)
        box.grid(row=row, column=0, sticky='nsew')
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        tree = ttk.Treeview(box, columns=cols, show='headings', height=height, selectmode='browse')
        lang = POPT_CFG.get_guiCFG_language()
        for col, head, width in zip(cols, heads, widths):
            tree.heading(col, text=get_strTab(head, lang), anchor='w')
            tree.column(col, width=width, minwidth=40, stretch=True, anchor='w')
        bar = ttk.Scrollbar(box, orient='vertical', command=tree.yview)    # the list scrolls, never the window
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        return tree

    def _fill_favs(self, select: int = None):
        tree = self._fav_tree
        tree.delete(*tree.get_children())
        self._fav_rows = {}
        ports = self._ports_seen
        for n, ent in enumerate(self._favs):
            why = self._fav_why(ent)
            iid = tree.insert('', 'end', values=row_values(ent, ports, self._getTabStr('gtab_newcon_local')),
                              tags=('grey',) if why else ())
            self._fav_rows[iid] = n
        if select is not None:
            for iid, n in self._fav_rows.items():
                if n == select:
                    self._quiet_select(tree, iid)

    def _fill_hist(self):
        tree = self._hist_tree
        tree.delete(*tree.get_children())
        self._hist_rows = {}
        for key, ent in history_rows(self._conn_hist):
            if not isinstance(ent, dict):
                continue
            iid = tree.insert('', 'end', values=row_values(dict(ent, address_str=ent.get('address_str', key)),
                                                           self._ports_seen, self._getTabStr('gtab_newcon_local')))
            self._hist_rows[iid] = key

    def _quiet_select(self, tree, iid):
        """ select a row without filling the form (after a move) """
        self._quiet = True
        tree.selection_set(iid)
        tree.focus(iid)
        tree.see(iid)
        self.after_idle(lambda: setattr(self, '_quiet', False))

    def _fav_why(self, ent) -> str:
        """ '' or the reason text why a favourite cannot connect here (grey, R74 G4) """
        code = fav_refusal(ent, self._operator, lambda pid: pid in self._ports_seen and bool(self._stat_calls(pid)),
                           lambda call: bool(own_calls(self._main, [call])))
        return self._getTabStr(f'gtab_newcon_why_{code}') if code else ''

    def _selected(self, tree, rows):
        sel = tree.selection()
        return rows.get(sel[0]) if sel else None

    def _on_fav_pick(self, connect=False):
        if getattr(self, '_quiet', False):
            return
        n = self._selected(self._fav_tree, self._fav_rows)
        if n is None or not 0 <= n < len(self._favs):
            return
        ent = self._favs[n]
        why = self._fav_why(ent)
        if why:
            self._say(self._getTabStr('gtab_newcon_fav_no').format(why))
            return
        self._fill_from(ent, ent.get('address_str', ''))
        if connect:
            self._process_new_conn_win()

    def _on_hist_pick(self, connect=False):
        key = self._selected(self._hist_tree, self._hist_rows)
        if key is None or key not in self._conn_hist:
            return
        self._fill_from(self._conn_hist[key], key)
        if connect:
            self._process_new_conn_win()

    def _fav_menu(self, event):
        iid = self._fav_tree.identify_row(event.y)
        if iid:
            self._quiet_select(self._fav_tree, iid)
        menu = Menu(self, tearoff=False)
        menu.add_command(label=self._getTabStr('gtab_newcon_up'), command=lambda: self.move_fav(-1))
        menu.add_command(label=self._getTabStr('gtab_newcon_down'), command=lambda: self.move_fav(1))
        menu.add_separator()
        menu.add_command(label=self._getTabStr('gtab_newcon_fav_del'), command=self.remove_fav)
        self._add_call_items(menu, self._fav_tree, iid)
        self._popup(menu, event)

    def _hist_menu(self, event):
        iid = self._hist_tree.identify_row(event.y)
        if not iid:
            return
        self._hist_tree.selection_set(iid)
        key = self._hist_rows.get(iid)
        menu = Menu(self, tearoff=False)
        menu.add_command(label=self._getTabStr('gtab_newcon_fav_add'), command=lambda: self.hist_to_fav(key))
        menu.add_command(label=self._getTabStr('gtab_newcon_hist_del'), command=lambda: self.delete_hist(key))
        self._add_call_items(menu, self._hist_tree, iid)
        self._popup(menu, event)

    def _add_call_items(self, menu, tree, iid):
        """ PRIO 149 stage 2: route audit and user DB at the target call of the row (call_menu); connecting is
        this window's own job. A local target (no AX.25 call) and an empty row: greyed """
        call = tree.set(iid, 'dest') if iid else ''
        if iid and tree.set(iid, 'port') == self._getTabStr('gtab_newcon_local'):
            call = ''
        menu.add_separator()
        for _kind, key, command in call_menu.call_items(self._main, call, NEW_CONN_CALL_ACTIONS):
            menu.add_command(label=self._getTabStr(key), command=command,
                             state='normal' if command else 'disabled')

    @staticmethod
    def _popup(menu, event):
        popup_menu(menu, event.x_root, event.y_root, once=True)     # GUI-612: built per click

    def _say(self, text: str):
        """ a note of the lists in the QSO of the chosen channel (the dialog stays open) """
        try:
            ch_id = int(self._ch_id_var.get())
        except ValueError:
            ch_id = self._main.channel_index
        self._main.sysMsg_to_qso(f'*** {text}', ch_id)

    def _form_entry(self):
        """ the form as a history entry (Ziel, via, port, own call, SSID); None without a target """
        if self._local:
            dest = self._local_dest.get(self._call_txt_inp_var.get(), '')
            own = self._local_own()
            if not dest or not own:
                return None
            key = nl.hist_key(dest, self._getTabStr('gtab_newcon_local_hist'))
            return nl.hist_entry(own, dest, key)
        addr = join_target(self._call_txt_inp_var.get(), [self._via_var.get()])
        if not addr:
            return None
        own, _sep, ssid_str = self._own_call_var.get().partition('-')
        try:
            ssid = int(self._own_ssid_var.get()) if not self._operator else int(ssid_str or 0)
        except ValueError:
            ssid = 0
        return getNew_ConnHistory(own_call=own, ssid=ssid, dest_call=split_target(addr)[0], add_str=addr,
                                  port_id=self._port_index)

    def _store_favs(self, favs):
        self._favs = clean_favs(favs)
        self._main.connect_favs = list(self._favs)      # saved with gui_main_parm (guiMain.save_GUI_vars)

    def add_fav(self, entry=None):
        entry = entry or self._form_entry()
        if entry is None:
            return
        favs, why = add_fav(self._favs, entry)
        if why == 'full':
            self._say(self._getTabStr('gtab_newcon_fav_full').format(FAV_MAX))
            return
        if why == 'known':
            self._say(self._getTabStr('gtab_newcon_fav_known'))
            return
        self._store_favs(favs)
        self._fill_favs(select=len(self._favs) - 1)

    def hist_to_fav(self, key):
        ent = self._conn_hist.get(key)
        if isinstance(ent, dict):
            ent = {k: v for k, v in ent.items() if k != 'last'}
            ent.setdefault('address_str', key)
            self.add_fav(ent)

    def remove_fav(self):
        n = self._selected(self._fav_tree, self._fav_rows)
        if n is None:
            return
        self._store_favs(remove_fav(self._favs, n))
        self._fill_favs(select=min(n, len(self._favs) - 1) if self._favs else None)

    def move_fav(self, step: int):
        n = self._selected(self._fav_tree, self._fav_rows)
        if n is None:
            return
        favs, new = move_fav(self._favs, n, step)
        self._store_favs(favs)
        self._fill_favs(select=new)

    def delete_hist(self, key):
        if key in self._conn_hist:
            del self._conn_hist[key]
            self._hist_store(delete=key)
        self._call_txt_inp.configure(values=self._hist_keys())
        self._fill_hist()

    def _hist_keys(self) -> list:
        return [key for key, _ent in history_rows(self._conn_hist)]

    def _split_target(self, _event=None):
        """ F2: digis typed after the target move into the via field (before what is there) """
        if self._local:
            return
        dest, via = split_target(self._call_txt_inp_var.get())
        if via:
            self._call_txt_inp_var.set(dest)
            self._via_var.set(' '.join(via + [c for c in self._via_var.get().upper().split(' ') if c]))

    def _fill_from(self, ent: dict, key: str):
        """ a history entry or favourite into the form (port, target, via, own call, SSID) """
        if nl.is_local(ent):
            self._set_local()
            self._set_local_own(str(ent.get('own_call', '')))
            self._fill_local_targets(str(ent.get('dest_call', '')))
            return
        port_id = ent.get('port_id', None)
        own_call, ssid = self.hist_own_call(ent)
        dest, via = split_target(ent.get('address_str', '') or key)
        # R83 user bug (AXIP IP/port empty for a known station): the target first, then the port - the port's
        # AXIP lookup (mh_axip: UserDB, MH) asks for the call in the target field; since PRIO 142 (R75) it asked
        # for the one before (mostly empty). A new pick never keeps the address of the station before
        self._axip_ip_var.set('')
        self._axip_port_var.set('')
        self._call_txt_inp_var.set(dest)
        self._via_var.set(' '.join(via))
        if port_id is not None:
            self._set_port_index(port_id)
        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._free_ssids(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _sysop_call(self) -> str:
        """ (b) the sysop call of this station's config (the mirror); '' when it cannot be read (remote GUI) """
        try:
            return sysop_call(mirror_of(self._main).get_stat_CFGs())
        except Exception:       # noqa: BLE001 - only a default, the first call of the port then
            return ''

    def _init_menubar(self):
        menubar     = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuVerb    = Menu(menubar, tearoff=False)
        MenuVerb.add_command(label=self._getTabStr('delete'), command=self._reset_conn_history)
        menubar.add_cascade( label=self._getTabStr('newcon_history'), menu=MenuVerb, underline=0)

    def _set_port_index(self, index: int):
        port = self._ports().get(index)
        if port:
            if self._local:
                self._leave_local()
            self._port_index = index
            if str(port.get('type', '')) == 'AXIP':

                call_str = self._call_txt_inp_var.get().upper()
                if call_str:
                    call_str = call_str.split(' ')[0]
                self._ax_ip_ip[1].configure(state='normal')
                self._ax_ip_port[1].configure(state='normal')
                self._axip_hint.configure(text='')
                mh_ent = self._mh_axip(call_str)
                # Just if u switch after enter in call
                if mh_ent[1]:
                    ip  = mh_ent[0]
                    prt = str(mh_ent[1])
                    self._axip_ip_var.set(ip)
                    self._axip_port_var.set(prt)
                self._call_txt_inp.focus_set()

                opt = self._stat_calls(self._port_index)
                if not opt:
                    opt = ['']

                self._own_call_var.set('')
                self._own_call_dd_men['menu'].delete(0, 'end')

                # Insert list of new options (tk._setit hooks them up to var)
                for el in opt:
                    self._own_call_dd_men['menu'].add_command(label=el,
                                                              command=tk._setit(self._own_call_var, el))
                if opt:
                    self._own_call_var.set(default_own_call(opt, self._sysop) or opt[0])     # PRIO 142 (b)

            else:
                if self._ax_ip_ip is not None:
                    self._ax_ip_ip[1].configure(state='disabled')
                    self._ax_ip_port[1].configure(state='disabled')
                    self._axip_hint.configure(text=self._getTabStr('gtab_newcon_axip_only'))

                opt = self._stat_calls(self._port_index)
                if not opt:
                    opt = ['']
                self._own_call_var.set('')
                self._own_call_dd_men['menu'].delete(0, 'end')

                # Insert list of new options (tk._setit hooks them up to var)
                for el in opt:
                    self._own_call_dd_men['menu'].add_command(label=el,
                                                              command=tk._setit(self._own_call_var, el))

                if opt:
                    self._own_call_var.set(default_own_call(opt, self._sysop) or opt[0])     # PRIO 142 (b)

            self._set_ssid()
            self._set_port_btn()

    def _set_port_btn(self):
        if self._local_btn is not None:
            self._local_btn.configure(bg='green' if self._local else 'red')
        for k in self._port_btn.keys():
            btn = self._port_btn[k]
            if k == self._port_index and not self._local:
                btn.configure(bg='green')
            else:
                btn.configure(bg='red')

    def _process_new_conn_win(self):
        if self._pending is not None:
            return                              # Fern-GUI S2: the last connect still waits for its job_done
        axip_address    = ('', 0)
        axip_store      = None      # (call, host, port) typed by hand: into the UserDB once the core took the connect
        # PRIO 142 F2: the target field (may still hold 'MD7USR MD9DIG') and the via field
        addrs_str       = join_target(self._call_txt_inp_var.get(), [self._via_var.get()])
        try:
            ch_id       = int(self._ch_id_var.get())
        except ValueError:
            ch_id        = self._main.guiChannels.get_free_channel(self._main.channel_index)
        try:
            ssid        = int(self._own_ssid_var.get())
        except ValueError:
            ssid        = 0


        if ch_id is None:
            self._main.sysMsg_to_monitor('*** Error. No free Channel.')
            return
        if self._local:
            self._process_local(ch_id)
            return
        if addrs_str:
            own_call  = self._own_call_var.get()
            if self._operator:
                # G4: the account call exactly as the station has it (the core checks call and SSID)
                own_call, _sep, ssid_str = own_call.partition('-')
                ssid = int(ssid_str) if ssid_str.isdigit() else 0
            if '-' in own_call:
                own_call = own_call.split('-')[0]
            hist_call = str(own_call)
            if ssid:
                own_call = f"{own_call}-{ssid}"

            call_list = get_list_fm_viaStr(addrs_str)
            if not call_list:
                self._main.sysMsg_to_qso('*** Error. No valid Address.', ch_id)
                return
            dest_call = call_list[0]
            via_calls = call_list[1:]
            if self._refuse_dup_digi(via_calls, ch_id):
                return
            port = self._ports().get(self._port_index)
            if port:
                if str(port.get('type', '')) == 'AXIP':
                    # Just if u switch after enter in call
                    axip_ip_inp = self._ax_ip_ip[1].get()
                    axip_port   = self._ax_ip_port[1].get()
                    axip_ip     = get_ip_by_hostname(axip_ip_inp)
                    if not axip_ip and not check_ip_add_format(axip_ip_inp):
                        mh_ent = self._mh_axip(dest_call)
                        if mh_ent[0]:
                            ip = mh_ent[0]
                            prt = str(mh_ent[1])
                            # PRIO 28: the fields are ttk.Entry - delete('1.0') (Text syntax) raised a TclError
                            self._axip_ip_var.set(ip)
                            self._axip_port_var.set(prt)
                            axip_port = prt
                            if check_ip_add_format(ip):
                                axip_ip = ip
                            else:
                                axip_ip = get_ip_by_hostname(ip)     # was the empty axip_ip
                    else:

                        # R83 user bug part 2: stored once the core took the connect (_on_ui_event) - its
                        # connection has made the UserDB entry then; before, a station without one lost the
                        # address it was typed with (set_axip only writes an existing entry). Never a masked value
                        if axip_port.isdigit() and not self._operator and not is_masked(axip_ip_inp):
                            axip_store = (str(dest_call), str(axip_ip_inp), int(axip_port))

                    if axip_port.isdigit() and check_ip_add_format(axip_ip):
                        axip_address = axip_ip, int(axip_port)
                    else:
                        self._main.sysMsg_to_qso('*** Error. No valid AXIP-Address.', ch_id)
                        return

                hist_ent = getNew_ConnHistory(
                    own_call=hist_call,
                    ssid=int(ssid),
                    dest_call=dest_call,
                    add_str=addrs_str,
                    port_id=self._port_index,
                )
                # Fern-GUI S2: command chan.connect (connection_manager.new_outgoing_connection, exclusive, on
                # channel ch_id); success or the core's message come back as job_done (_on_ui_event)
                job_id = self._call('chan.connect', ch_id=int(ch_id), dest_call=str(dest_call),
                                    own_call=str(own_call), via=[str(c) for c in via_calls],
                                    port_id=int(self._port_index), axip_host=str(axip_address[0]),
                                    axip_port=int(axip_address[1]), ch_msg=ch_id)
                if job_id:
                    self._pending = (job_id, addrs_str, hist_ent, ch_id, axip_store)
                    self.after(JOB_POLL_MS, self._poll_ui)

    # ------------------------------------------------------------ N191 'Local (internal)'
    def _set_local(self):
        """ the button 'Local (internal)': destination = another own station, no path, no AXIP, no SSID """
        self._local_stations = self._query_local_stations()
        if not self._local:
            self._local = True
            self._axip_frame.grid_remove()
            self._via_frame.grid_remove()
            self._ssid_frame.pack_forget()
            self._local_ssid_frame.pack(side=tk.LEFT, padx=(8, 0), before=self._ch_id_frame)
        self._filling = True
        bases = local_bases(nl.own_calls(self._local_stations)) or ['']
        self._fill_menu(self._own_call_dd_men, self._own_call_var, bases)
        self._own_call_var.set(default_own_call(bases, self._sysop) or bases[0])   # R83-1 C6: the sysop call
        self._fill_local_ssids()
        self._filling = False
        self._fill_local_targets()
        self._set_port_btn()

    def _leave_local(self):
        self._local = False
        self._local_dest = {}
        self._local_ssid_frame.pack_forget()
        self._note.configure(text='')
        self._via_frame.grid()
        self._axip_frame.grid()
        self._ssid_frame.pack(side=tk.LEFT, padx=(8, 0), before=self._ch_id_frame)
        self._call_txt_inp.configure(state='normal', values=self._hist_keys())
        self._call_txt_inp_var.set('')

    def _fill_local_targets(self, dest_call: str = ''):
        """ the destination list: every own station but the chosen own one, unreachable ones marked """
        own = self._local_own()
        rows = nl.local_targets(self._local_stations, own, self._getTabStr('gtab_newcon_no_cli'),
                                self._getTabStr('gtab_newcon_off'))
        self._local_dest = dict(rows)
        labels = [label for label, _call in rows]
        self._call_txt_inp.configure(state='readonly', values=labels)
        want = str(dest_call or '').upper() or nl.first_target(self._local_stations, own) or ''
        self._call_txt_inp_var.set(next((label for label, call in rows if call == want), labels[0] if labels else ''))

    def _own_call_changed(self, var_name=None, *_args):
        if not self._local or getattr(self, '_filling', False):
            return
        if var_name == str(self._own_call_var):
            self._filling = True
            self._fill_local_ssids()            # another own call: its SSIDs
            self._filling = False
        self._fill_local_targets(self._local_dest.get(self._call_txt_inp_var.get(), ''))

    def _fill_local_ssids(self, want: str = ''):
        ssids = local_ssids(nl.own_calls(self._local_stations), self._own_call_var.get()) or ['0']
        self._fill_menu(self._local_ssid_men, self._local_ssid_var, ssids)
        if str(want) in ssids:
            self._local_ssid_var.set(str(want))

    def _local_own(self) -> str:
        """ (a) the own call of a local connect: the base call with the chosen SSID """
        return local_call(self._own_call_var.get(), self._local_ssid_var.get())

    def _set_local_own(self, call: str):
        """ a stored own call ('MD1XYZ-2') into call and SSID; one without an own station stays visible """
        base, _sep, ssid = str(call or '').upper().partition('-')
        self._filling = True
        self._own_call_var.set(base)
        self._fill_local_ssids(str(int(ssid)) if ssid.isdigit() else '0')
        if ssid.isdigit() and str(int(ssid)) != self._local_ssid_var.get():
            self._local_ssid_var.set(str(int(ssid)))        # no station with it: said on 'Connect'
        self._filling = False

    def _query_local_stations(self) -> list:
        return list(core_query(self._main, 'local_stations') or [])

    @staticmethod
    def _fill_menu(option_menu, var, options):
        option_menu['menu'].delete(0, 'end')
        for el in options:
            option_menu['menu'].add_command(label=el, command=tk._setit(var, el))
        var.set(options[0] if options else '')

    def _process_local(self, ch_id: int):
        own_call  = self._local_own()
        dest_call = self._local_dest.get(self._call_txt_inp_var.get(), '')
        if own_call and own_call not in nl.own_calls(self._local_stations):
            # (a): an own call with an SSID no own station has - a clear note, no silent stop
            text = self._getTabStr('gtab_newcon_no_station').format(own_call)
            self._note.configure(text=text)
            self._main.sysMsg_to_qso(f'*** {text}', ch_id)
            return
        if not own_call or not dest_call:
            self._main.sysMsg_to_qso(f"*** {self._getTabStr('gtab_newcon_no_target')}", ch_id)
            return
        key = nl.hist_key(dest_call, self._getTabStr('gtab_newcon_local_hist'))
        job_id = self._call('chan.connect', ch_id=int(ch_id), dest_call=str(dest_call), own_call=str(own_call),
                            via=[], port_id=nl.LOCAL_PORT_ID, local=True, ch_msg=ch_id)
        if job_id:
            self._pending = (job_id, key, nl.hist_entry(own_call, dest_call, key), ch_id, None)
            self.after(JOB_POLL_MS, self._poll_ui)

    def _help_text(self) -> str:
        try:
            from gui.msgcenter.signature_win import help_text
            return help_text(POPT_CFG.get_guiCFG_language(), HELP_TOPIC)
        except ImportError:
            return ''

    # ------------------------------------------------------------ facade (Fern-GUI S2)
    def _ports(self) -> dict:
        """ {port_id: row} of the 'ports' snapshot (name, type, running[, virtual]); {} if the core says no """
        return dict(core_query(self._main, 'ports') or {})         # S3.4b: over ui_access (refused: logged, None)

    def _stat_calls(self, port_id) -> list:
        """ own station calls of a port that exists (api.get_stat_calls_fm_port did the same) """
        return self._calls_of(port_id, self._ports())

    def _calls_of(self, port_id, ports) -> list:
        """ _stat_calls with the ports already read (Audit 122 A2: no 'ports' query per port in a loop) """
        if port_id not in ports:
            return []
        calls = list(mirror_of(self._main).get_stationCalls_fm_port(port_id) or [])     # R65 S2: the mirror
        return own_calls(self._main, calls) if getattr(self, '_operator', False) else calls

    def _free_ssids(self, call: str) -> list:
        return list(core_query(self._main, 'free_ssids', call=str(call or '')) or [])

    def _mh_axip(self, call: str) -> tuple:
        """ (host, port) known for a call (UserDB, MH); ('', 0) if unknown. The query gives a list (JSON) """
        ent = tuple(core_query(self._main, 'mh_axip', call=str(call or '')) or ('', 0))
        return (ent + ('', 0))[:2]

    def _call(self, name: str, ch_msg=None, **args):
        """ a command over ui_access (S3.4b: it logs a refusal and gives 0); refused: said in the QSO of ch_msg,
        returns the job id or 0 """
        job_id = core_call(self._main, name, **args)
        if not job_id and ch_msg is not None:
            self._main.sysMsg_to_qso(f'*** Error. {name} refused (see the log).', ch_msg)
        return job_id

    def _poll_ui(self):
        if self._pending is None or self._ui_sub is None:
            return
        self._ui_sub.drain()
        if self._pending is not None:
            try:
                self.after(JOB_POLL_MS, self._poll_ui)
            except tk.TclError:
                pass

    def _on_ui_event(self, kind, fields):
        if kind != 'job_done' or self._pending is None or fields.get('id') != self._pending[0]:
            return
        _job, addrs_str, hist_ent, ch_id, axip_store = self._pending
        self._pending = None
        if not fields.get('ok'):
            self._main.sysMsg_to_qso(str(fields.get('error') or '*** Error. No connection.'), ch_id)
            return
        if axip_store is not None:      # the connection is there, its UserDB entry too: the typed address stays
            call, host, port = axip_store
            self._call('userdb.set_axip', call=call, host=host, port=port)
        if addrs_str in self._conn_hist:
            del self._conn_hist[addrs_str]      # bring the newest entry up in the list
        self._conn_hist[addrs_str] = stamp(hist_ent)       # PRIO 142: 'last' orders the list 'Recent'
        trim_conn_history(self._conn_hist)
        self._hist_store(add=(addrs_str, self._conn_hist[addrs_str]))
        self._main.ch_status_update()
        self._destroy_new_conn_win()

    def _refuse_dup_digi(self, via_calls, ch_id) -> bool:
        """ R41 3a (DEV-AX25: build_new_connection refuses it): the same digi twice in the path sends every frame
        twice over it. Said here in the dialog, which stays open to fix the path (before: 'Busy. No free SSID'). """
        dup = duplicate_digi(via_calls)
        if not dup:
            return False
        text = get_strTab('gtab_newcon_dup_digi', POPT_CFG.get_guiCFG_language()).format(dup)
        self._main.sysMsg_to_qso(f'*** {text}', ch_id)
        try:
            messagebox.showerror(get_strTab('newcon_title', POPT_CFG.get_guiCFG_language()), text, parent=self)
        except tk.TclError:
            pass
        return True

    @staticmethod
    def hist_own_call(ent: dict):
        """ (own call, ssid as int) of a connect history entry; old entries keep the SSID in the call
        ('MD1XYZ-5'). PRIO 28: the SSID was a string then and never matched the free SSIDs (ints). """
        own_call = str(ent.get('own_call', '') or '')
        ssid = ent.get('ssid', 0)
        if '-' in own_call:
            own_call, ssid = own_call.split('-', 1)
        try:
            ssid = int(ssid)
        except (TypeError, ValueError):
            ssid = 0
        return own_call, ssid

    def _set_fm_conn_hist(self, event):
        if self._local:
            return                              # N191: the list shows the destinations, not the history
        ent_key  = self._call_txt_inp_var.get().upper()
        if ent_key in self._conn_hist:
            self._fill_from(self._conn_hist[ent_key], ent_key)

    def _set_ownCall_fm_hist(self):
        ent_key  = self._call_txt_inp_var.get().upper()
        own_call, ssid = self.hist_own_call(self._conn_hist.get(ent_key, {}))

        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._free_ssids(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _set_ssid(self, event=None):
        free_ssid_list = self._free_ssids(self._own_call_var.get())
        if not free_ssid_list:
            free_ssid_list = ['']


        self._own_ssid_var.set('')
        self._own_ssid_men['menu'].delete(0, 'end')

        # Insert list of new options (tk._setit hooks them up to var)
        for el in free_ssid_list:
            self._own_ssid_men['menu'].add_command(label=el,
                                                      command=tk._setit(self._own_ssid_var, el))
        if free_ssid_list:
            self._own_ssid_var.set(free_ssid_list[0])

    def preset_ent(self, call: str, port_id: int):
        if not call:
            return
        self._call_txt_inp_var.set(call.upper())
        self._set_port_index(port_id)
        self._set_ownCall_fm_hist()
        self._split_target()

    def _reset_conn_history(self, event=None):
        self._conn_hist            = {}
        self._main.connect_history = {}
        self._call_txt_inp.config(values=[])
        self._fill_hist()

    def _destroy_new_conn_win(self):
        sub, self._ui_sub = getattr(self, '_ui_sub', None), None
        if sub is not None:
            self._ui.unsubscribe(sub)
        self._pending = None
        self.destroy()
        self._main.toplevel_manager.new_conn_win = None

    def destroy_win(self):          # PoPTToplevel close handler (WM_DELETE_WINDOW, shutdown)
        self._destroy_new_conn_win()
