import tkinter as tk
from gui.gui_classes.guiCL_popup import popup_menu
from datetime import datetime
from tkinter import ttk, TclError, messagebox

from ax25.ax25_l2.ax25dec_enc import PIDByte
from cfg.constant import CFG_TR_DX_ALARM_BG_CLR, ENCODINGS, COLOR_MAP, CLI_TYP_DIGI, CLI_TYP_PIPE, CLI_TYP_BOX, \
    CLI_TYP_TASK_FWD
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import conv_time_DE_str, get_time_delta, get_kb_str_fm_bytes, get_strTab
from gui.guiMain import conn_icons
from gui.gui_classes.conn_hist_model import ConnHistFeed, SIDE_MAX_ROWS, side_row, image_key
from gui.gui_classes.guiCL_tables import BoundedTree, feed_rows
from gui.gui_classes.guiCL_row_menu import RowMenu, open_userdb, station_monitor_entry
from gui.gui_classes.table_models import traces_change_key, side_mh_key, trace_rows
from gui.schema.frame import SystemSchemaFrame
from gui.guiMain.mon_filter_model import describe
from gui.gui_classes.guiCL_tooltip import TabTip
from gui.guiMain.frames.side_kanal import build_kanal
from gui.guiMain.frames.side_monitor import build_mon_options, build_mon_tx, sync_mon_pause
from gui.guiMain.frames.side_global import GlobalTab
from gui.guiMain.frames.side_pages import FIXED, GROUP_KEY, GROUP_SHORT, PAGES, SHORT, TAB_PAD, TAB_STYLE, code_of, group_of, hidden_pages, page_of, shown_page
from gui.prp.guiPRP_control import PRP_ControlFrame
from gui.routing.status_view import RoutingStatusView
from gui.guiMain.ui_access import (channel_row, channel_state, core_call, core_call_then, core_query,
                                   gui_cfg_merge, has_query, snapshot)
from gui.bbs_gui.bbs_status_view import BBSStatusView, run_action as bbs_run_action
from gui.boxmail.hook import tick as boxmail_tick
from gui.boxmail.view import BoxMailView
from gui.aprs.aprs_side_view import APRSMsgSideView
from sound.popt_sound import SOUND



def connection_rows(port_handler) -> list:
    """ [(key, conn)] of the side tab 'Connects', by channel. Channel 0 is no channel (CORE-53): many connections
        can have it at once (uplink of a local link, not yet assigned) - each gets a row of its own, keyed
        '0:<id>'; get_all_connections(with_null=True) held only one of them. Falls back to that dict without
        ConnectionManager.all_connections (older core). """
    cm = getattr(port_handler, 'connection_manager', None)
    every = getattr(cm, 'all_connections', None)
    if not callable(every):
        return sorted(port_handler.get_all_connections(with_null=True).items(), key=lambda kv: kv[0])
    rows, used = [], set()
    for conn in every():
        try:
            ch = int(getattr(conn, 'ch_index', 0) or 0)
        except (TypeError, ValueError):
            ch = 0
        key = ch if ch > 0 and ch not in used else f'{ch}:{id(conn)}'
        used.add(key)
        rows.append((ch, str(key), key, conn))
    return [(key, conn) for _ch, _s, key, conn in sorted(rows, key=lambda r: (r[0], r[1]))]

class SideTabbedFrame:
    def __init__(self, main_cl, frame, plot_frame=None, path_frame=None):
        """ plot_frame / path_frame: a frame, or a factory fnc(notebook) -> frame (B11: the plot frame is a
        child of this notebook, not of the main window); the frame is in self.side_plot """
        self.side_plot          = None
        self._root_class        = main_cl
        self._toplevelMng       = main_cl.toplevel_manager
        self.style              = self._root_class.style
        self._conn_typ_icon_tab = self._root_class.guiIcon.get_conn_typ_icon_16()
        ##########################################
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._get_colorMap  = lambda: COLOR_MAP.get(self._root_class.style_name, ('black', '#d9d9d9'))
        ##########################################
        ttk.Style(frame).configure(TAB_STYLE + '.Tab', padding=TAB_PAD)      # 12 short tabs in ~425 px
        self._tabControl = ttk.Notebook(
            frame,
            height=300,
            style=TAB_STYLE,
        )
        self._tabControl.bind('<<NotebookTabChanged>>', self.on_ch_stat_change)
        port_handler    = self._root_class.get_PH_mainGUI()
        ##########################################
        # Vars
        self._ch_is_disc  = True
        # M
        self._tree_data   = []
        self._last_mh_ent = []
        self._last_mh_key = None        # side_mh_key(): the entries change in place (PRIO 28)
        self._mh_iid_map  = {}  # Map: unique_key (z.B. call-port) -> Treeview IID
        # Tracer Tab
        self._trace_tree_data       = []
        self._trace_tree_data_old   = None     # change key (table_models.traces_change_key)
        # Connect Tab
        self._connects_iid_map  = {}  # Map: ch_id -> Treeview IID
        # Connect History (G3: display limit, reset detection – conn_hist_model)
        self._conn_hist_feed = ConnHistFeed(SIDE_MAX_ROWS)
        ##########################################
        # GUI Vars
        self._max_frame_var  = tk.StringVar( frame, value='1')
        self._pac_len_var    = tk.IntVar(    frame, value=128)
        self._t2_var         = tk.StringVar( frame, value='1700')
        self._t2_auto_var    = tk.BooleanVar(frame)
        self._rnr_var        = tk.BooleanVar(frame)
        self._t2speech_var   = tk.BooleanVar(frame, value=self._root_class.get_ch_var().t2speech)
        self._autoscroll_var = tk.BooleanVar(frame, value=self._root_class.get_ch_var().autoscroll)
        self._ansi_var       = tk.BooleanVar(frame, value=False)        # G8, per channel (was in the status bar)
        self._ts_var         = tk.BooleanVar(frame, value=False)        # time stamps, per channel (idem)
        self._rx_beep_var    = tk.BooleanVar(frame, value=False)        # RX-BEEP, per channel (idem, GUI-102)
        self._cliRemote_var  = tk.BooleanVar(frame, value=True)
        # RTT
        self._rtt_worst_var = tk.StringVar(frame)
        self._rtt_avg_var   = tk.StringVar(frame)
        self._rtt_last_var  = tk.StringVar(frame)
        self._rtt_best_var  = tk.StringVar(frame)
        #
        self._conn_duration_var = tk.StringVar(frame, value='--:--:--')
        self._tx_buff_var       = tk.StringVar(frame, value='')
        self._tx_count_var      = tk.StringVar(frame, value='')
        self._rx_count_var      = tk.StringVar(frame, value='')
        self._status_label_var  = tk.StringVar(frame, value='')

        ##########################################
        # User 22.12. (KOORDINATION>GUI-96/-99/-100): one flat row of tabs with the full area each; inner tabs only in
        # the groups Einstellungen (channel, Global) and Post; short tab texts with the full name as tooltip, right click = pages shown (side_pages)
        self._sub_nbs = {}                  # group -> inner notebook
        self._pages = {}
        self._hidden = []
        nb = self._tabControl
        settings = self._add_group(nb, 'settings')
        tab1_kanal      = self._add_page(settings, 'kanal', ttk.Frame(settings))
        tab4_settings   = self._add_page(settings, 'global', ttk.Frame(settings))
        tab_connects    = self._add_page(nb, 'connects', ttk.Frame(nb))
        tab2_mh         = self._add_page(nb, 'mh', ttk.Frame(nb))
        tab7_tracer     = self._add_page(nb, 'tracer', ttk.Frame(nb))
        # Routing status (ROADMAP 6.4 / 6.5.4)
        tab_routing     = self._add_page(nb, 'routing', ttk.Frame(nb))
        self._routing_status = RoutingStatusView(tab_routing, on_select=self._open_routing, height=12)
        self._routing_status.pack(fill='both', expand=True)
        # SY7: system schema, compact (boxes and states); a click opens the full window
        self._schema = SystemSchemaFrame(nb, self._root_class, compact=True, theme='theme')
        self._add_page(nb, 'schema', self._schema)
        tab6_monitor    = self._add_page(nb, 'monitor', ttk.Frame(nb))
        post = self._add_group(nb, 'post')
        # PRIO 58b (DEV-BBS K1c): compact BBS status; memory snapshot, no DB
        tab_bbs         = self._add_page(post, 'bbs', ttk.Frame(post))
        self._bbs_status = BBSStatusView(tab_bbs, on_select=self._open_bbs, on_action=self._bbs_action, height=12)
        self._bbs_status.pack(fill='both', expand=True)
        # Box mail list (DEV-GUI 22.12., WinSTOP idea): passive list of a foreign box
        self._boxmail = BoxMailView(post, self._root_class, self._getTabStr, height=8)
        self._add_page(post, 'boxmail', self._boxmail)
        # APRS messages (DEV-APRS, KOORDINATION>APRS-31 / GUI-98): list like the BBS tab, opens the message window
        self._aprs_msgs = APRSMsgSideView(post, self._root_class, self._getTabStr, height=8)
        self._add_page(post, 'aprs', self._aprs_msgs)
        tab_prp         = self._add_page(nb, 'prp', ttk.Frame(nb))
        if plot_frame:
            self.side_plot = self._side_frame(plot_frame)
            self._add_page(nb, 'plot', self.side_plot)                  # B10: full name 'stat_bw_tab' as tooltip
        elif path_frame:
            self.side_plot = self._side_frame(path_frame)
            self._add_page(nb, 'plot', self.side_plot, text='Pacman')
        self._tab_tip = TabTip(nb, self._page_full_text)
        nb.bind('<Button-3>', self._tab_menu, add='+')
        for inner in self._sub_nbs.values():
            inner.tip = TabTip(inner, self._page_full_text)
            inner.bind('<Button-3>', self._tab_menu, add='+')
        # the saved codes of the pages (get_tab_index / set_tab_index, gui_cfg_rtab_index)
        self._routing_tab_index = code_of('routing')
        self._bbs_tab_index     = code_of('bbs')
        self._schema_tab_index  = code_of('schema')
        self._boxmail_tab_index = code_of('boxmail')
        self._prp_tab_index     = code_of('prp')

        self._tabControl.pack(expand=1, fill="both")
        ################################################
        self._prp_control = PRP_ControlFrame(
            tab_prp,
            main_gui=self._root_class,
            get_conn=self._root_class.get_conn,
            frame_title='PRP',
            polling_fallback=True,
        )
        self._prp_control.pack(fill='both', expand=True)
        ################################################
        #tab6_monitor.pack(expand=True, fill='both')
        ##############################################################
        # Kanal: one view laid out like the branch dev (user decision N149), side_kanal.py
        build_kanal(tab1_kanal, self)
        #######################################################################
        # MH ##########################
        # TREE
        columns = (
            'mh_last_seen',
            'mh_call',
            'mh_dist',
            'mh_port',
            'mh_nPackets',
            'mh_route',
        )

        # the buttons are packed first at the bottom: with a small window (1280x720, wider fonts such as DejaVu
        # Sans, KOORDINATION 22.12.) the list gives way - before, the buttons were cut off by 22 px
        btn_frame = ttk.Frame(tab2_mh)
        btn_frame.pack(side='bottom', pady=5)
        self._tree = ttk.Treeview(tab2_mh, columns=columns, show='headings', height=7)
        self._tree.pack(fill='both', expand=True)

        self._tree.heading('mh_last_seen', text='Time')
        self._tree.heading('mh_call', text='Call')
        self._tree.heading('mh_dist', text='km')
        self._tree.heading('mh_port', text='Port')
        self._tree.heading('mh_nPackets', text='PACK')
        self._tree.heading('mh_route', text='Route')
        self._tree.column("mh_last_seen",   anchor='w',      stretch=tk.NO, width=75)
        self._tree.column("mh_call",        anchor='w',      stretch=tk.NO, width=90)
        self._tree.column("mh_dist",        anchor='center', stretch=tk.NO, width=60)
        self._tree.column("mh_port",        anchor='center', stretch=tk.NO, width=50)
        self._tree.column("mh_nPackets",    anchor='w',      stretch=tk.NO, width=60)
        self._tree.column("mh_route",       anchor='w',      stretch=tk.YES, width=180)
        self._tree.tag_configure("dx_alarm", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')

        self._tree.bind('<<TreeviewSelect>>', self._entry_selected)
        # RM2: right-click menu without selecting (selecting a row opens the connect dialog)
        self._mh_menu = RowMenu(self._tree, (
            ('copy', 'rm_copy_call', 'mh_call'), ('copy', 'rm_copy_route', 'mh_route'),
            ('copy_rows', 'rm_copy_rows'), ('sep',), self._rm_userdb('mh_call'),
            station_monitor_entry(self._root_class, 'mh_call')), self._getTabStr)

        ttk.Button(btn_frame,
                  text="MH",
                  command=self._open_mh
                  ).pack(side='left', )

        ttk.Button(btn_frame,
                  # text="Statistik",
                  text=self._getTabStr('statistic'),
                  command=self._open_PortStat
                  ).pack(side='left', )

        #############################################################################
        # Global: quick switches in three groups (sketch accepted by the user 22.12.), side_global.py
        self._global = GlobalTab(tab4_settings, self, self._root_class)
        ############
        # CH ECHO
        # self._chk_btn_default_clr = self._autotracer_chk_btn.cget('bg')
        # self._ch_echo_vars = {}
        #################
        ###################################################################################
        # Monitor Frame
        ###################################################################################
        # user rule 21.12. (the main frame does not scroll): both boxes one below the other were ~510 px high,
        # +110 px more than the side panel has at 1280x720 - now two inner tabs, the fields stay as they were
        mon_nb = ttk.Notebook(tab6_monitor)
        mon_nb.pack(padx=2, pady=0, anchor='nw')
        pid = PIDByte()  # TODO CONST PIDByte().pac_types
        pid_vals = []
        for x in list(dict(pid.pac_types).keys()):
            pid.pac_types[int(x)]()
            pid_vals.append(f"{str(hex(int(x))).upper()}>{pid.flag}")
        port_vals = [str(x) for x in list(port_handler.get_all_ports().keys())] or ['0']
        # TX (UI) in three rows (was placed down to y~140), side_monitor.py
        build_mon_tx(mon_nb, self, pid_vals, port_vals)
        # =============================================
        # Monitor Filter
        # =============================================
        # 'Options/Filter' is now two inner tabs 'Display' and 'Filter' (sketch GUI-2>GUI-18 accepted), side_monitor.py
        build_mon_options(mon_nb, self, sorted(self._root_class.mon_port_on_vars))   # also ports not open now

        ######################################################################################
        # TRACER
        # TREE
        tab7_tracer.columnconfigure(0, minsize=150, weight=1)
        tab7_tracer.columnconfigure(1, minsize=150, weight=1)
        tab7_tracer.rowconfigure(0, minsize=100, weight=1)
        tab7_tracer.rowconfigure(1, minsize=50, weight=0)

        tracer_columns = (
            'rx_time',
            'call',
            'port',
            'distance',
            'path',
        )

        self._trace_tree = ttk.Treeview(tab7_tracer, columns=tracer_columns, show='headings')
        self._trace_tree.grid(row=0, column=0, columnspan=2, sticky='nsew')

        self._trace_tree.heading('rx_time',     text='Time')
        self._trace_tree.heading('call',        text='Call')
        self._trace_tree.heading('port',        text='Port')
        self._trace_tree.heading('distance',    text='km')
        self._trace_tree.heading('path',        text='Path')
        self._trace_tree.column("rx_time",  anchor='center', stretch=tk.NO, width=75)
        self._trace_tree.column("call",                      stretch=tk.NO, width=90)
        self._trace_tree.column("port",     anchor='center', stretch=tk.NO, width=50)
        self._trace_tree.column("distance",                  stretch=tk.NO, width=60)
        self._trace_tree.column("path",     anchor='center', stretch=tk.YES, width=180)
        self._trace_tree.bind('<<TreeviewSelect>>', self._trace_entry_selected)
        self._trace_menu = RowMenu(self._trace_tree, (
            ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_path', 'path'), ('copy_rows', 'rm_copy_rows'),
            ('sep',), self._rm_userdb('call'), station_monitor_entry(self._root_class, 'call')), self._getTabStr)

        btn_frame_tr = ttk.Frame(tab7_tracer)
        btn_frame_tr.grid(row=1, column=0, columnspan=2)
        ttk.Button(btn_frame_tr,
                  text="SEND",
                  command=self._tracer_send
                  ).pack(side='left')
        #ttk.Button(btn_frame_tr,
        #          text="Tracer",
        #          command=self._open_tracer
        #          ).pack(side='left', padx=20)
        """
        tk.Button(btn_frame_tr,
                  text=self._getTabStr('delete'),
                  command=self._delete_tracer
                  ).pack(side='left', padx=20)
        """
        #################################
        self._init_connects_tab(tab_connects)
        #################################
        # Tasker
        self._tasker_dict = {
            'kanal': self._update_rtt,
            'connects': self._update_connects,
            'mh': self._update_side_mh,
            'tracer': self._update_side_trace,
            'global': self._global.sync,
            'monitor': lambda: sync_mon_pause(self),
        }

        self._chk_mon_port()
        # self._update_ch_echo()
        self._update_side_mh()
        self._update_side_trace()

    def _init_connects_tab(self, root_frame: ttk.Frame):
        # TREE
        main_f = ttk.Frame(root_frame)
        main_f.pack(fill='both', expand=True)
        ######################################
        pw = ttk.Panedwindow(main_f, orient='vertical')
        pw.pack(fill='both', expand=True)
        ############
        cur_conn_tab_f = ttk.Frame(pw)
        his_conn_tab_f = ttk.Frame(pw)
        cur_conn_tab_f.pack(fill='both', expand=True)
        his_conn_tab_f.pack(fill='both', expand=True)
        ############
        pw.add(cur_conn_tab_f, weight=0)
        pw.add(his_conn_tab_f, weight=0)
        ######################################
        # Connected Tab
        columns = (
            'channel',
            'call',
            'own_call',
            'port',
            'typ',
            'dauer',
        )

        self._connects_tree = ttk.Treeview(cur_conn_tab_f, columns=columns, show='tree headings', height=5)

        self._connects_tree.heading('channel',  text='CH')
        self._connects_tree.heading('call',     text='To')
        self._connects_tree.heading('own_call', text='Station')
        self._connects_tree.heading('port',     text='Port')
        self._connects_tree.heading('typ',      text='Typ')
        self._connects_tree.heading('dauer',    text='Time')
        self._connects_tree.column("#0",        anchor='w',      stretch=tk.NO,  width=35)
        self._connects_tree.column("channel",   anchor='w',      stretch=tk.NO,  width=40)
        self._connects_tree.column("call",      anchor='w',      stretch=tk.NO,  width=90)
        self._connects_tree.column("own_call",  anchor='w',      stretch=tk.NO,  width=90)
        self._connects_tree.column("port",      anchor='center', stretch=tk.NO,  width=50)
        self._connects_tree.column("typ",       anchor='w',      stretch=tk.NO,  width=90)
        self._connects_tree.column("dauer",     anchor='w',      stretch=tk.YES, width=110)

        self._connects_tree.tag_configure("bell", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        self._connects_tree.bind('<<TreeviewSelect>>', self._connects_entry_selected)
        self._connects_menu = RowMenu(self._connects_tree, (
            ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_station', 'own_call'), ('copy_rows', 'rm_copy_rows'),
            ('sep',), ('action', 'rm_goto_channel', self._rm_goto_channel, 'channel'),
            self._rm_userdb('call'), station_monitor_entry(self._root_class, 'call')), self._getTabStr)
        self._connects_tree.pack(fill='both', expand=True)
        ######################################
        # Connect History Tab
        columns = (
            'channel',
            'call',
            'own_call',
            'port',
            'dist',
            'typ',
            'dauer',
            'time',
        )

        self._conn_his_tab = ttk.Treeview(his_conn_tab_f, columns=columns, show='tree headings', height=5)

        self._conn_his_tab.heading('channel',   text='CH')
        self._conn_his_tab.heading('call',      text='To')
        self._conn_his_tab.heading('own_call',  text='Station')
        self._conn_his_tab.heading('port',      text='Port')
        self._conn_his_tab.heading('dist',       text='km')
        self._conn_his_tab.heading('typ',       text='Typ')
        self._conn_his_tab.heading('dauer',     text='Duration')
        self._conn_his_tab.heading('time',      text='Time')

        self._conn_his_tab.column("#0",         anchor='w',      stretch=tk.NO,  width=45)
        self._conn_his_tab.column("channel",    anchor='center', stretch=tk.NO,  width=40)
        self._conn_his_tab.column("call",       anchor='w',      stretch=tk.NO,  width=90)
        self._conn_his_tab.column("own_call",   anchor='w',      stretch=tk.NO,  width=90)
        self._conn_his_tab.column("port",       anchor='center', stretch=tk.NO,  width=50)
        self._conn_his_tab.column("dist",       anchor='w',      stretch=tk.NO,  width=50)
        self._conn_his_tab.column("typ",        anchor='w',      stretch=tk.NO,  width=110)
        self._conn_his_tab.column("dauer",      anchor='center', stretch=tk.NO,  width=90)
        self._conn_his_tab.column("time",       anchor='w',      stretch=tk.YES, width=110)

        #self._conn_his_tab.tag_configure("bell", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        #self._connects_tree.bind('<<TreeviewSelect>>', self._connects_entry_selected)
        self._conn_his_tab.pack(fill='both', expand=True)
        self._conn_his_rows = BoundedTree(self._conn_his_tab, SIDE_MAX_ROWS)
        self._conn_his_menu = RowMenu(self._conn_his_tab, (
            ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_station', 'own_call'), ('copy_rows', 'rm_copy_rows'),
            ('sep',), self._rm_userdb('call'), station_monitor_entry(self._root_class, 'call')), self._getTabStr)
        ######################################
        # Btn Frame
        btn_frame3 = ttk.Frame(main_f)
        btn_frame3.pack()
        ttk.Button(btn_frame3,
                  text=self._getTabStr('disconnect_all'),
                  command=self._disco_all
                  ).pack()


    def _set_rx_echo(self, event=None):
        core_call(self._root_class, 'monitor.rx_echo', on=bool(self._root_class.setting_rx_echo.get()))
        self._root_class.set_rxEcho_icon(self._root_class.setting_rx_echo.get())

    def set_auto_tracer_state(self):
        bool_state = self._root_class.get_tracer() or not self._root_class.get_dx_alarm()
        state = {
            True: 'disabled',
            False: 'normal'
        }.get(bool_state, 'disabled')
        self._autotracer_chk_btn.configure(state=state)

    def _chk_sound(self):
        if self._root_class.setting_sound.get():
            SOUND.master_sound_on = True
            if not SOUND.player_available():        # gap audit R42 L21: say it, alarms would stay silent
                self._root_class.hint_silent('Sound', 'sound_no_player')
        else:
            SOUND.master_sound_on = False

    def _chk_tracer(self):
        self._root_class.set_tracer()

    def _chk_beacon(self):
        gui_cfg_merge(self._root_class, 'gui_main_parm', {
            'gui_cfg_beacon': bool(self._root_class.setting_bake.get())
        })
        self._root_class.set_Beacon_icon(self._root_class.setting_bake.get())

    def _chk_auto_tracer(self):
        self._root_class.set_auto_tracer()

    def _chk_rnr(self):
        # S2: command chan.set_rnr (only with a connection on the channel, as before)
        ch_id = self._root_class.channel_index
        if channel_row(self._root_class, ch_id) is not None:
            core_call(self._root_class, 'chan.set_rnr', ch_id=int(ch_id), on=bool(self._rnr_var.get()))

    def _ch_with_link(self):
        """ S2: the channel of the window if it has a connection (the setters below did nothing without), else 0 """
        ch_id = int(self._root_class.channel_index or 0)
        return ch_id if ch_id and channel_row(self._root_class, ch_id) is not None else 0

    def _chk_link_holder(self):
        ch_id = self._ch_with_link()
        if ch_id:
            # chan.linkholder: on -> the first text goes out at once (timer 0), as here before
            core_call(self._root_class, 'chan.linkholder', ch_id=ch_id, on=bool(self._root_class.link_holder_var.get()))
            self._root_class.on_channel_status_change()

    def _chk_cliRemote(self):
        ch_id = self._ch_with_link()
        if not ch_id:
            self._cliRemote_var.set(True)
            self._cliRemote.configure(state='disabled')
            return
        core_call(self._root_class, 'chan.cli_remote', ch_id=ch_id, on=bool(self._cliRemote_var.get()))

    def _chk_t2auto(self):
        # S2: chan.set_t2; the field shows the T2 in use again with the next status round (on_ch_stat_change)
        ch_id = self._ch_with_link()
        if ch_id:
            if self._t2_auto_var.get():
                core_call(self._root_class, 'chan.set_t2', ch_id=ch_id, auto=True)
                self._t2.configure(state='disabled')
            else:
                try:
                    ms = int(self._t2_var.get())        # the value in use (the field shows it)
                except ValueError:
                    ms = 500
                core_call(self._root_class, 'chan.set_t2', ch_id=ch_id, auto=False, ms=ms)
                self._t2.configure(state='normal')

    def _chk_sprech_on(self):
        self._root_class.chk_master_sprech_on()

    def _chk_mon_port(self, event=None):
        port_handler = self._root_class.get_PH_mainGUI()
        port_id = int(self._root_class.mon_port_var.get())
        vals = port_handler.api.get_stat_calls_fm_port(port_id)
        if vals:
            self._root_class.mon_call_var.set(vals[0])
        self._mon_call_ent.configure(values=vals)

    """
    def _chk_mon_port_filter(self):
        port_handler = self._root_class.get_PH_mainGUI()
        all_ports = port_handler.ax25_ports
        for port_id in all_ports:
            all_ports[port_id].monitor_out = self._root_class.mon_port_on_vars[port_id].get()
    """

    def update_mon_filter_info(self):
        """G4: show the monitor filter state (after load, dialog, toggle)."""
        mon_filter = getattr(self._root_class, 'mon_filter', None)
        if mon_filter is None or not hasattr(self, '_mon_filter_info_var'):
            return
        self._mon_filter_on_var.set(bool(mon_filter.cfg['enabled']))
        text = describe(mon_filter, self._getTabStr)
        self._mon_filter_info_var.set(text if len(text) <= 24 else text[:23] + '\u2026')
        self._mon_filter_tip.set_text(text)

    def _on_mon_filter_toggle(self):
        cfg = self._root_class.mon_filter.to_config()
        cfg['enabled'] = bool(self._mon_filter_on_var.get())
        self._root_class.set_mon_filter(cfg)

    def update_mon_port_id(self):
        port_handler = self._root_class.get_PH_mainGUI()
        if port_handler.get_all_ports().keys():
            vals = [str(x) for x in list(port_handler.get_all_ports().keys())]
            self._mon_call_ent.configure(values=vals)

    def _set_t2(self, event):
        ch_id = self._ch_with_link()
        if ch_id:
            try:
                ms = int(self._t2_var.get())
            except ValueError:
                # no whole number: not silently ignored - the bell; the next status round shows the value in use
                # again (Cleanup hunt r42)
                self._root_class.main_win.bell()
                return
            # the connection keeps it within 10..5000 ms; the field shows what is used with the next status round
            core_call(self._root_class, 'chan.set_t2', ch_id=ch_id, auto=False, ms=ms)

    def tasker(self):
        boxmail_tick(self._root_class)          # box mail: a finished 'R n' is kept also with the tab hidden
        page = self._page_now()
        if page is None:
            return False
        if page == 'prp':
            return self._prp_control.tasker()
        if page == 'routing':
            return self._update_routing_status()
        if page == 'bbs':
            return self._update_bbs_status()
        if page == 'schema':
            return self._schema.tasker()
        if page == 'boxmail':
            return self._boxmail.tasker()
        if page == 'aprs':
            return self._update_aprs_msgs()
        if page in self._tasker_dict:
            self._tasker_dict[page]()
            return True
        return False

    def _update_aprs_msgs(self):
        """ APRS tab shown: its list is seen, so the APRS mail alarm sign goes off (as with the message window) """
        ret = self._aprs_msgs.tasker()
        alarm = getattr(getattr(self._root_class, 'Alarm_Frame', None), 'is_aprsMail_alarm', None)
        if callable(alarm) and alarm() and hasattr(self._root_class, 'reset_aprsMail_alarm'):
            self._root_class.reset_aprsMail_alarm()
        return ret

    def _update_routing_status(self):
        """Routing tab: published engine snapshot, no lock in the Tk thread."""
        if has_query('routing.status'):
            # S2 (area module of DEV-NetRom): the last published parts as plain data; None: not yet (or no engine)
            snap = core_query(self._root_class, 'routing.status')
            if snap is not None:
                self._routing_status.update_snapshot(snap)
            return False
        engine = self._root_class.get_PH_mainGUI().get_routing_engine()
        if engine is None:
            self._routing_status.update_snapshot(None)
            return False
        engine.want_snapshot('status', 'peers', 'circuits', 'ip', 'traffic')
        snap = engine.latest_snapshot()
        if snap is None or not {'status', 'peers'} <= snap['parts']:
            return False
        self._routing_status.update_snapshot(snap)
        return False

    def _get_bbs(self):
        get_bbs = getattr(self._root_class.get_PH_mainGUI(), 'get_bbs', None)
        return get_bbs() if callable(get_bbs) else None

    def _update_bbs_status(self):
        """BBS tab: BBS.get_status_snapshot() reads memory only (cached 1 s), no DB in the Tk thread."""
        if has_query('bbs.state'):
            # S2 (area module of DEV-BBS): snapshot bbs.state, {'on': False} when the BBS is off
            snap = snapshot(self._root_class, 'bbs.state')
            if snap is not None:        # None: no answer (no client, refused) - keep the view
                self._bbs_status.update_snapshot(snap if snap.get('on') else None)
            return False
        bbs = self._get_bbs()
        self._bbs_status.update_snapshot(bbs.get_status_snapshot() if bbs is not None else None)
        return False

    def _bbs_action(self, action: str, call: str):
        """Right-click on a partner: forward now / block / release (as the FWD queue window does)."""
        if has_query('bbs.state'):
            # S2: command bbs.action, the view follows when the core ran it
            core_call_then(self._root_class, 'bbs.action', lambda _ok, _err: self._update_bbs_status(),
                           action=action, call=call)
            return
        if bbs_run_action(self._get_bbs(), action, call):
            self._update_bbs_status()

    def _open_bbs(self, area: str, key: str):
        """Click on a line: new mail and hold -> message center at that folder (PRIO 86), partner -> FWD queue
        window (its actions come to the center with DEV-BBS' write facade)."""
        folder = {'new': 'pms_in', 'hold': 'hold'}.get(area)
        if folder and hasattr(self._toplevelMng, 'open_msg_center'):
            self._toplevelMng.open_msg_center(folder)
            return
        self._toplevelMng.open_window('pms_msg_center' if area == 'new' else 'pms_fwq_q')

    def _open_routing(self, area: str, key: str):
        from gui.routing.status_model import AREA_TARGETS
        target = AREA_TARGETS.get(area, ('operation', 'overview'))
        self._toplevelMng.open_RoutingTab_win(*target, select=key)

    def _entry_selected(self, event):
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            record = item['values']
            # show a message
            call = record[1]
            vias = record[5]
            vias = vias.split(' ')
            vias.reverse()
            vias = ' '.join(vias)
            port = record[3]
            if type(port) is str:
                port = int(port.split('-')[0])

            if vias:
                call = f'{call} {vias}'
            if not self._toplevelMng.new_conn_win:
                self._toplevelMng.open_new_conn_win()
            if self._toplevelMng.new_conn_win:
                self._toplevelMng.new_conn_win.preset_ent(call, port)

    # RM2 menu actions (open / switch only)
    def _rm_userdb(self, column: str):
        return 'action', 'rm_open_userdb', lambda call: open_userdb(self._root_class, call), column

    def _rm_goto_channel(self, ch_text: str):
        try:
            ch_id = int(ch_text)
        except (TypeError, ValueError):
            return
        if ch_id > 0:
            self._root_class.switch_channel(ch_id)

    def _connects_entry_selected(self, event=None):
        selected_items = self._connects_tree.selection()
        if not selected_items:
            self._selected_ch_id = 0
            return
        item = self._connects_tree.item(selected_items[0])
        ch_id = int(item['values'][0])
        if ch_id > 0:                   # channel 0 is no channel (CORE-53), like the row menu
            self._root_class.switch_channel(ch_id)

    def _trace_entry_selected(self, event=None):
        pass
        # self._main_win.open_be_tracer_win()

    def _tracer_send(self):
        ais = self._root_class.get_PH_mainGUI().get_aprs_ais()
        if ais is None:         # APRS init failed (DEV-Core STARTREIHENFOLGE P4): nothing to send
            return
        ais.tracer_sendit()

    # MH

    def _update_rtt(self):
        best = ''
        worst = ''
        avg = ''
        last = ''
        status_text = ''
        duration = f"{self._getTabStr('time_connected')}: --:--:--"
        tx_buff = 'TX-Buffer: --- kb'
        tx_count = 'TX: --- kb'
        rx_count = 'RX: --- kb'
        # S2: the state row of the snapshot channel_states
        station = channel_state(self._root_class, int(self._root_class.channel_index or 0))
        if station is not None:
            if station['rtt_best'] == 999.0:
                best = "Best: -1"
            else:
                best = "Best: {:.1f}".format(station['rtt_best'])
            worst = "Worst: {:.1f}".format(station['rtt_worst'])
            avg = "AVG: {:.1f}".format(station['rtt_avg'])
            last = "Last: {:.1f}".format(station['rtt_last'])
            if station['conn_start'] is not None:
                start = datetime.fromtimestamp(station['conn_start'])
                duration = f"{self._getTabStr('time_connected')}: {get_time_delta(start)}"
            tx_buff = 'TX-Buffer: ' + get_kb_str_fm_bytes(station['tx_buff'])
            tx_count = 'TX: ' + get_kb_str_fm_bytes(station['tx_bytes'])
            rx_count = 'RX: ' + get_kb_str_fm_bytes(station['rx_bytes'])
            if station['link']:
                status_text = 'Link'
            elif station['pipe']:
                status_text = 'Pipe'
            elif station['ft_dir']:
                if station['ft_dir'] == 'TX':
                    status_text = 'Sending File'
                else:
                    status_text = 'Receiving File'
        if duration != self._conn_duration_var.get():
            self._status_label_var.set(status_text)
            self._rtt_best_var.set(best)
            self._rtt_worst_var.set(worst)
            self._rtt_avg_var.set(avg)
            self._rtt_last_var.set(last)
            self._conn_duration_var.set(duration)
            self._tx_buff_var.set(tx_buff)
            self._tx_count_var.set(tx_count)
            self._rx_count_var.set(rx_count)

    ##########################################################
    # Connects
    def _update_connects(self):
        self._update_conn_his()
        port_handler = self._root_class.get_PH_mainGUI()
        rows = connection_rows(port_handler)    # CORE-53: every connection on channel 0, not just one of them
        connects = dict(rows)
        current_chids = set(connects.keys())  # Set für schnelle Checks

        # Entferne Einträge, die nicht mehr existieren
        for ch_id in list(self._connects_iid_map.keys()):
            if ch_id not in current_chids:
                self._connects_tree.delete(self._connects_iid_map[ch_id])
                del self._connects_iid_map[ch_id]

        # Update oder füge neue Einträge hinzu (sortiert)
        ch_list = [key for key, _conn in rows]
        for ch_id in ch_list:
            conn        = connects[ch_id]
            timer       = datetime.now() - conn.time_start
            timer       = str(timer).split('.')[0]
            typ         = conn.cli_type
            bell        = conn.noty_bell
            ent_call    = str(conn.to_call_str)
            if typ == CLI_TYP_BOX:
                if POPT_CFG.get_BBS_FWD_cfg(ent_call.split('-')[0]):
                    typ = CLI_TYP_TASK_FWD

            is_digi = False
            if conn.is_link:
                is_digi = True
                if hasattr(conn.LINK_Connection, 'to_call_str'):
                    typ = f'DIGI {conn.LINK_Connection.to_call_str}'
                else:
                    typ = CLI_TYP_DIGI
            if conn.pipe:
                typ = CLI_TYP_PIPE
            ent = [
                int(conn.ch_index),
                ent_call,
                str(conn.my_call_str),
                int(conn.port_id),
                str(typ),
                timer,
            ]
            if is_digi:
                typ = CLI_TYP_DIGI
            image = self._conn_typ_icon_tab.get(conn_icons.side_icon_key(typ, conn), None)   # GUI-91
            tags  = ('bell',) if bell else ()

            if ch_id in self._connects_iid_map:
                # Bestehenden Eintrag aktualisieren (nur nötige Daten: typ, timer, aber für Konsistenz alle)
                iid = self._connects_iid_map[ch_id]
                if image:
                    self._connects_tree.item(iid, values=ent, tags=tags, image=image)
                else:
                    self._connects_tree.item(iid, values=ent, tags=tags)
            else:
                # Neuen Eintrag hinzufügen
                if image:
                    iid = self._connects_tree.insert('', 'end', values=ent, tags=tags, image=image)
                else:
                    iid = self._connects_tree.insert('', 'end', values=ent, tags=tags)

                self._connects_iid_map[ch_id] = iid

    def _update_conn_his(self):
        rebuild, entries = self._conn_hist_feed.poll(self._get_mh())
        rows = feed_rows(entries, side_row, self._conn_typ_icon_tab, image_key)
        if rebuild:
            self._conn_his_rows.fill(rows)
            return
        for values, image, tags in rows:
            self._conn_his_rows.add(values, image, tags)

    ################################################
    # MH
    def _update_tree(self):
        for i in self._tree.get_children():
            self._tree.delete(i)
        mh = self._get_mh()
        for ret_ent in self._tree_data:
            if ret_ent[1] and mh.dx_alarm_trigger:
                self._tree.insert('', 'end', values=ret_ent[0], tags=('dx_alarm',))
            else:
                self._tree.insert('', 'end', values=ret_ent[0], )

    def _format_tree_ent(self):
        self._tree_data = []
        mh = self._get_mh()
        for k in self._last_mh_ent:
            # ent: MyHeard
            ent = k
            route = ent.route
            dx_alarm = mh.is_dx_alarm_f_call(ent.own_call)

            self._tree_data.append(
                ((
                     f"{conv_time_DE_str(ent.last_seen).split(' ')[1]}",
                     f'{ent.own_call}',
                     f'{ent.distance}',
                     f'{ent.port}',
                     f'{ent.pac_n}',
                     ' '.join(route),
                 ), dx_alarm)
            )

    def _update_side_mh(self):
        mh = self._get_mh()
        mh_ent = list(mh.output_sort_entr(20))
        key = side_mh_key(mh_ent)
        if key != self._last_mh_key:
            self._last_mh_key = key
            self._last_mh_ent = mh_ent
            self._format_tree_ent()
            self._update_tree()

    def reset_dx_alarm(self):
        mh = self._get_mh()
        mh_ent = list(mh.output_sort_entr(20))
        self._last_mh_ent = mh_ent
        self._format_tree_ent()
        self._update_tree()

    ############################################################
    # Tracer
    def _update_side_trace(self):
        self._format_trace_tree_data()
        # self._update_trace_tree()

    def _format_trace_tree_data(self):
        if has_query('aprs.traces'):
            # S2 (area module of DEV-APRS): the newest trace per station, newest first
            snap = snapshot(self._root_class, 'aprs.traces')
            if snap is None:            # no answer (no client, refused): keep the table, as without APRS
                return
            rows = trace_rows(snap)
            if rows != self._trace_tree_data:
                self._trace_tree_data = rows
                self._update_trace_tree()
            return
        ais = self._root_class.get_PH_mainGUI().get_aprs_ais()
        if ais is None:         # APRS init failed (DEV-Core STARTREIHENFOLGE P4): no traces
            return
        traces: dict = dict(ais.tracer_traces_get())
        change_key = traces_change_key(traces)
        if self._trace_tree_data_old != change_key:
            self._trace_tree_data_old = change_key
            self._trace_tree_data = []
            for k in traces.keys():
                pack: dict = traces[k][-1]
                rx_time = pack.get('rx_time', datetime.now())
                delta = datetime.now() - rx_time
                if not delta.days:
                    if rx_time:
                        rx_time = rx_time.strftime('%H:%M:%S')
                    path = pack.get('path', [])
                    call = pack.get('call', '')
                    if call:
                        path = ', '.join(path)
                        port_id = pack.get('port_id', -1)
                        # rtt = pack.get('rtt', 0)
                        # loc = pack.get('locator', '')
                        dist = pack.get('distance', 0)

                        self._trace_tree_data.append((
                            rx_time,
                            call,
                            port_id,
                            dist,
                            path,
                        ))
            self._update_trace_tree()

    def _update_trace_tree(self):
        for i in self._trace_tree.get_children():
            self._trace_tree.delete(i)
        for ret_ent in self._trace_tree_data:
            self._trace_tree.insert('', 'end', values=ret_ent)

    def _side_frame(self, frame_or_factory):
        if isinstance(frame_or_factory, tk.Misc):
            return frame_or_factory
        return frame_or_factory(self._tabControl)

    def on_ch_stat_change(self, event=None):
        page = self._page_now()
        if page is None:
            return False
        if page == 'prp':
            if hasattr(self, '_prp_control'):
                self._prp_control.refresh(sync_vars=True)
            return True
        if page != 'kanal':
            return False
        ret = False

        # S2: the state row of the snapshot 'channel_states' (read again only when its version changed)
        ch_id = int(self._root_class.channel_index or 0)
        conn = channel_state(self._root_class, ch_id)
        if conn:
            if self._ch_is_disc:
                self._ch_is_disc = False
                self._max_frame.configure(state='normal')
                self._pac_len.configure(state='normal')
                self._rnr.configure(state='normal')
                self._cliRemote.configure(state='normal')
                self._link_holder.configure(state='normal')
                self._t2_auto.configure(state='normal')

            self._max_frame_var.set(str(conn['max_frame']))
            self._pac_len_var.set(conn['pac_len'])
            self._rnr_var.set(conn['rnr'])
            self._root_class.link_holder_var.set(conn['link_holder'])
            self._cliRemote_var.set(conn['cli_remote'])    # TODO CLI permissions
            self._tx_buff_var.set('TX-Buffer: ' + get_kb_str_fm_bytes(conn['tx_buff']))
            self._t2_var.set(str(conn['t2_set_ms']))            # the value set by hand, also shown with auto
            self._t2_auto_var.set(conn['t2_auto'])
            if self._t2_auto_var.get():
                self._t2.configure(state='disabled')
            else:
                self._t2.configure(state='normal')
            ret = True
        else:
            if not self._ch_is_disc:
                self._ch_is_disc = True
                self._max_frame.configure(state='disabled')
                self._pac_len.configure(state='disabled')
                self._rnr_var.set(False)
                # self.rnr.deselect()
                self._rnr.configure(state='disabled')
                self._t2_auto_var.set(False)
                # self.t2_auto.deselect()
                self._t2_auto.configure(state='disabled')
                self._t2.configure(state='disabled')
                self._root_class.link_holder_var.set(False)
                self._link_holder.configure(state='disabled')
                self._cliRemote.configure(state='disabled')
                self._tx_buff_var.set('TX-Buffer: --- kb')
                self._tx_count_var.set('TX: --- kb')
                self._rx_count_var.set('RX: --- kb')
                ret = True

        if self._t2speech_var.get() != self._root_class.get_ch_var().t2speech:
            self._t2speech_var.set(self._root_class.get_ch_var().t2speech)
            ret = True
        if self._autoscroll_var.get() != bool(self._root_class.get_ch_var().autoscroll):
            self._autoscroll_var.set(bool(self._root_class.get_ch_var().autoscroll))
            ret = True
        if self.show_channel_checks():      # the other side frame may have switched them
            ret = True
        return ret
        # self._update_ch_echo()

    def _set_max_frame(self):
        ch_id = self._ch_with_link()
        if ch_id:
            core_call(self._root_class, 'chan.set_maxframe', ch_id=ch_id, max_frame=int(self._max_frame_var.get()))

    def _set_pac_len(self, event):
        ch_id = self._ch_with_link()
        if ch_id:
            # kept within 1..256 and T2 calculated again in the core; the T2 field follows with the status round
            core_call(self._root_class, 'chan.set_paclen', ch_id=ch_id, pac_len=int(self._pac_len_var.get()))

    def _chk_t2speech(self):
        self._root_class.get_ch_var().t2speech = bool(self._t2speech_var.get())

    def show_channel_checks(self):
        """ channel change / start: RX-BEEP, ANSI and time from the channel's options (ChVars); off on channel 0 """
        on = bool(self._root_class.channel_index)
        ch_vars = self._root_class.get_ch_var()
        ansi = on and bool(getattr(ch_vars, 'ansi_opt', False))
        stamp = on and bool(getattr(ch_vars, 'timestamp_opt', False))
        beep = on and bool(getattr(ch_vars, 'rx_beep_opt', False))
        changed = (self._ansi_var.get(), self._ts_var.get(), self._rx_beep_var.get()) != (ansi, stamp, beep)
        self._ansi_var.set(ansi)
        self._ts_var.set(stamp)
        self._rx_beep_var.set(beep)
        for box in (getattr(self, '_ansi_box', None), getattr(self, '_ts_box', None),
                    getattr(self, '_rx_beep_box', None)):
            if box is not None:
                box.state(['!disabled'] if on else ['disabled'])
        return changed

    def _chk_rx_beep(self):
        """ a beep on RX of this channel (not on the monitor channel 0) """
        if not self._root_class.channel_index:
            self._rx_beep_var.set(False)
            return
        self._root_class.get_ch_var().rx_beep_opt = bool(self._rx_beep_var.get())

    def _chk_ansi(self):
        if not self._root_class.channel_index:
            self._ansi_var.set(False)
            return
        self._root_class.get_ch_var().ansi_opt = bool(self._ansi_var.get())
        qso_frame = getattr(self._root_class, 'qso_frame', None)
        if qso_frame is not None and hasattr(qso_frame, 'reset_ansi'):
            qso_frame.reset_ansi(self._root_class.channel_index)       # no half sequence from before

    def _chk_timestamp(self):
        """ time stamps before the QSO lines of this channel (not on the monitor channel 0) """
        if not self._root_class.channel_index:
            self._ts_var.set(False)
            return
        ch_vars = self._root_class.get_ch_var()
        ch_vars.timestamp_opt = bool(self._ts_var.get())
        qso_frame = getattr(self._root_class, 'qso_frame', None)
        if ch_vars.timestamp_opt and qso_frame is not None and hasattr(qso_frame, 'stamper'):
            qso_frame.stamper.reset(self._root_class.channel_index)

    def _chk_autoscroll(self):
        self._root_class.get_ch_var().autoscroll = bool(self._autoscroll_var.get())
        if bool(self._autoscroll_var.get()):
            self._root_class.see_end_qso_win()

    #def _open_tracer(self):
    #    self._main_win.open_be_tracer_win()
    """
    def _delete_tracer(self):
        pass
    """

    def _open_mh(self):
        self._toplevelMng.open_MH_win()

    def _open_PortStat(self):
        self._toplevelMng.open_window('PortStat')

    def _disco_all(self):
        if messagebox.askokcancel(title=self._getTabStr('disconnect_all'),
                                  message=self._getTabStr('disconnect_all_ask'), parent=self._root_class.main_win):
            core_call(self._root_class, 'chan.disconnect_all')

    # ================================ pages (side_pages.py)
    _FULL_KEY = {'kanal': 'channel', 'routing': 'rt_side_tab', 'schema': 'sy_side_tab', 'bbs': 'bbs_side_tab',
                 'boxmail': 'bxm_side_tab', 'prp': 'prp_settings', 'plot': 'stat_bw_tab', 'aprs': 'aprs_side_tab_tip'}
    _FULL_TEXT = {'global': 'Global', 'connects': 'Connects', 'mh': 'MH', 'tracer': 'Tracer', 'monitor': 'Monitor'}

    def _full_text(self, page: str) -> str:
        if page == 'plot' and getattr(self, '_plot_text', None):
            return self._plot_text
        key = self._FULL_KEY.get(page)
        return self._getTabStr(key) if key else self._FULL_TEXT.get(page, page)

    def _page_full_text(self, widget) -> str:
        for group, inner in self._sub_nbs.items():
            if inner is widget:
                return self._getTabStr(GROUP_KEY[group])
        for page, frame in self._pages.items():
            if frame is widget:
                return self._full_text(page)
        return ''

    def _add_group(self, notebook, group: str):
        inner = ttk.Notebook(notebook, style=TAB_STYLE)
        inner.bind('<<NotebookTabChanged>>', self.on_ch_stat_change, add='+')
        notebook.add(inner, text=GROUP_SHORT[group])
        self._sub_nbs[group] = inner
        return inner

    def _notebook_of(self, page: str):
        group = group_of(page)
        return self._sub_nbs.get(group, self._tabControl) if group else self._tabControl

    def _add_page(self, notebook, page: str, frame, text: str = None):
        if text is not None:
            self._plot_text = text      # Pacman: its own name, no short text
        notebook.add(frame, text=text or SHORT[page])
        self._pages[page] = frame
        return frame

    def _page_now(self):
        """ the page shown """
        try:
            widget = self._tabControl.nametowidget(self._tabControl.select()) if self._tabControl.select() else None
            for inner in getattr(self, '_sub_nbs', {}).values():
                if widget is inner:
                    widget = inner.nametowidget(inner.select()) if inner.select() else None
                    break
        except (TclError, KeyError):
            return None
        for page, frame in getattr(self, '_pages', {}).items():
            if frame is widget:
                return page
        return None

    def select_page(self, page: str) -> bool:
        frame = getattr(self, '_pages', {}).get(page)
        if frame is None or page in self._hidden:
            return False
        try:
            inner = self._notebook_of(page)
            if inner is not self._tabControl:
                self._tabControl.select(inner)
            inner.select(frame)
        except TclError:
            return False
        return True

    # ---------------------------------------------------------------- tabs shown (right click on the tab row)
    def hidden_pages(self) -> list:
        """ for gui_cfg_rtab_hidden """
        return list(self._hidden)

    def set_hidden_pages(self, raw):
        for page in hidden_pages(raw):
            self.show_page(page, False)

    def show_page(self, page: str, on: bool):
        """ show / hide one tab; 'kanal' always stays; hiding the page shown goes to 'kanal' """
        frame = self._pages.get(page)
        if frame is None or page in FIXED or on == (page not in self._hidden):
            return
        notebook = self._notebook_of(page)
        group = group_of(page)
        try:
            if on:
                if group:
                    self._tabControl.add(notebook)  # the group comes back too
                notebook.add(frame)                 # a hidden tab comes back at its place
                self._hidden.remove(page)
            else:
                was = self._page_now() == page
                notebook.hide(frame)
                self._hidden.append(page)
                if group and all(p in self._hidden for p in self._pages if group_of(p) == group):
                    self._tabControl.hide(notebook)     # a group without a shown page
                if was:
                    self.select_page(FIXED[0])
        except TclError:
            pass

    def _tab_menu(self, event):
        """ N5: only shows / hides tabs (nothing is sent) """
        menu = tk.Menu(self._tabControl, tearoff=False)
        last_group = None
        for page in PAGES:
            if page not in self._pages:
                continue
            if group_of(page) != last_group and menu.index('end') is not None:
                menu.add_separator()
            last_group = group_of(page)
            var = tk.BooleanVar(menu, value=page not in self._hidden)
            own = page == 'plot' and getattr(self, '_plot_text', None)          # Pacman: no short text
            label = self._full_text(page) if own else f"{SHORT[page]} – {self._full_text(page)}"
            if group_of(page):
                label = f"{GROUP_SHORT[group_of(page)]} › {label}"
            menu.add_checkbutton(label=label, variable=var, state='disabled' if page in FIXED else 'normal',
                                 command=lambda p=page, v=var: self.show_page(p, v.get()))
        self._add_bars_menu(menu)
        self._tab_menu_vars = menu          # keeps the BooleanVars alive while the menu is open
        popup_menu(menu, event.x_root, event.y_root)
        return 'break'

    def _add_bars_menu(self, menu):
        """ the status bars of the channels (from the Global tab, user 22.12. GUI-103): a submenu below the pages """
        root = self._root_class
        if not hasattr(root, 'setting_stat_bar_top'):
            return None
        bars = tk.Menu(menu, tearoff=False)
        bars.add_checkbutton(label=self._getTabStr('sbar_top'), variable=root.setting_stat_bar_top,
                             command=root.apply_status_bars)
        bars.add_checkbutton(label=self._getTabStr('sbar_bottom'), variable=root.setting_stat_bar_bottom,
                             command=root.apply_status_bars)
        bars.add_checkbutton(label=self._getTabStr('gtab_ax25d_switch'), variable=root.setting_ax25_details,
                             command=root.apply_ax25_details)
        menu.add_separator()
        menu.add_cascade(label=self._getTabStr('gtab_glb_bars'), menu=bars)
        return bars

    def get_tab_index(self):
        """ the saved value of the page shown (side_pages.code_of), None when unknown """
        page = self._page_now()
        return code_of(page) if page is not None else None

    def set_tab_index(self, tab_id):
        """ a saved value: a page code, or the flat index of before R41 (side_pages.page_of) """
        page = page_of(tab_id)
        if page is not None:
            self.select_page(shown_page(page, self._hidden))

    def _get_mh(self):
        try:
            port_handler = self._root_class.get_PH_mainGUI()
            return port_handler.get_MH
        except Exception as ex:
            logger.error(ex)
            return None