import time
import datetime
import tkinter as tk
from tkinter import ttk, messagebox
import threading
from types import SimpleNamespace
from cfg.logger_config import logger, setup_logging, tk_report_callback_exception
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import format_number, conv_timestamp_delta, get_kb_str_fm_bytes, get_strTab

from gui import mpl_tk  # noqa: F401 - matplotlib TkAgg backend before the first window (S0)
from gui.guiMain import incoming_mode
from gui.guiMain.frames.guiMain_AX25StatusFrame import AX25StatusFrame
from gui.guiToplevelBase import apply_theme_background
from gui.guiMain.frames.guiMain_BwPlotFrame import BwPlotFrame
from gui.guiMain.frames.guiMain_ChBtnFrame import ChBtnFrame
from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from gui.guiMain.frames.side_monitor import draw_mon_ports
from gui.guiMain.remote_mon_buffer import RemoteMonBuffers
from gui.guiMain.mon_freeze import MonitorFreeze
from gui.guiMain.mon_history import MonHistory, frame_filter, replay_plan

MON_REDRAW_DELAY_MS = 150       # PRIO 111: switches changed together draw the monitor history once
from gui.guiMain.mon_filter_model import MonitorFilter, normalize_ports_off
from gui.guiMain.mon_filter_host_model import KEYS as MON_FBAR_KEYS
from gui.guiSplash import SplashController, StartSplash
from gui.popt_logo import set_window_icon
from gui.new_conn_lists import ConnLists
from gui.guiMain.guiMain_ViewMode import ViewMode
from gui.guiMain.guiMain_AlarmMixin import GuiAlarmMixin
from gui.guiMain.mon_color_model import MonitorColors, CFG_KEY as MON_COLORS_CFG_KEY
from gui.guiMain.frames.guiMain_MonTreeFrame import MonitorTreeFrame
from gui.guiMain.frames.guiMain_PreTxtFrame import PreTxtFrame
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.frames import side_pane_guard
from gui.guiMain.guiMain_ChVars import GUIChannels
from gui.guiMain.guiMain_Icons import GuiIcons
from gui.guiMain.guiMain_Tasker import GuiTasker
from gui.guiMain.guiMain_Utilities import GuiUtilities
from gui.guiMain.guiMain_ToplevelManager import ToplevelManager

from cfg.constant import VER, SERVICE_CH_START, COLOR_MAP, STYLES_AWTHEMES_PATH, STYLES_AWTHEMES, \
    GUI_TASKER_NOT_BURN_DELAY, MON_BATCH_TO_PROCESS, PARAM_MAX_MON_TREE_ITEMS
from fnc.os_fnc import get_root_dir
from fnc.gui_fnc import get_all_tags
from gui.guiMain import sound_access
from gui.guiMain.sound_access import ENGINE_GTTS, ENGINE_LOCAL
from gui.plots.guiLiveConnPath import LiveConnPath
from gui.guiMain.frames.ax25_details import DETAILS_ENABLED_KEY
from gui.xft_emoji_guard import apply as xft_guard
from gui.guiMain.core_boot import CoreBoot
from gui.guiMain.chan_refusal import chan_call
from gui.guiMain.ui_access import conn_ref
from gui.guiMain.ui_access import busy_channels, channel_snap, channel_state, core_call, core_call_then, core_query, \
    gui_cfg_set, mirror_of, note_main_client


def _askyesno(title, text, parent):
    from tkinter import messagebox
    return messagebox.askyesno(title=title, message=text, parent=parent)


class PoPT_GUI_Main(GuiAlarmMixin):
    # R83 (user bug): the connect dialog's lists - read fresh, a change written at once (gui/new_conn_lists.py)
    @property
    def connect_favs(self) -> list:
        return self.conn_lists.favs()

    @connect_favs.setter
    def connect_favs(self, favs):
        self.conn_lists.set_favs(favs)

    @property
    def connect_history(self) -> dict:
        return self.conn_lists.history()

    @connect_history.setter
    def connect_history(self, hist):
        self.conn_lists.set_history(hist)

    def __init__(self, popt_handler, stop_request=None, core_boot=None, gui_only=None):
        setup_logging('gui')       # CONFIG-86 safety net: nothing when the start path did it (it should)
        # core.headless.ShutdownRequest (signals SIGTERM/SIGHUP/SIGINT, Windows console events) or None
        self._stop_request = stop_request
        # R81 'close GUI only' (PLAN-HEADLESS>GUI-18): None = no menu entry (remote GUI), 'ok' = active, else the
        # reason it is greyed ('no_console', 'no_prompt'); after the return gui_only_closed says how it ended
        self.gui_only = gui_only
        self.gui_only_closed = False
        self._gui_only_closing = False
        self._core_boot_given = core_boot  # R71: RemoteBoot of a window on a station far away, else None
        try:
            self._init_and_run(popt_handler)
        except BaseException:
            self._show_main_win_after_error()      # GUI-71 / review R17b: never leave the main window hidden
            raise

    def _show_main_win_after_error(self):
        for fn in (lambda: self._start_splash.close(), lambda: self.main_win.deiconify()):
            try:
                fn()
            except Exception as ex:
                logger.debug(f"GUI-Main: show main window after error: {ex!r}")

    def _init_and_run(self, popt_handler):
        ######################################
        # GUI Stuff
        self._logTag = 'GUI-Main: '
        logger.info(self._logTag + 'start..')
        ###########################################
        xft_guard()                 # R53: old libXft and colour emoji (no-op when PoPT.main did it)
        self.main_win   = tk.Tk()
        # R83 Mac-C: Tk on aqua took SIGINT/SIGTERM over just now (Tcl_Exit, abort) - PoPT's handlers again
        if self._stop_request is not None and hasattr(self._stop_request, 'install_signals'):
            self._stop_request.install_signals()
        self.main_win.report_callback_exception = tk_report_callback_exception
        # GUI-92: Cut/Copy/Paste/Select all on every text field and entry line (all windows)
        from gui.gui_classes import guiCL_text_menu
        guiCL_text_menu.install(self.main_win)
        from gui.gui_classes import guiCL_row_menu
        guiCL_row_menu.install(self.main_win)       # PRIO 67: copy cell / row(s) on every table
        from gui import fonts
        fonts.init(self.main_win)                   # GUI-2-69: packet text (TkFixedFont) in a Unicode monospace font
        ###########################################
        self.style_name = POPT_CFG.get_guiCFG_style_name()
        logger.info(self._logTag + f'loading Style: {self.style_name}')
        self.style = ttk.Style(self.main_win)

        if self.style_name in STYLES_AWTHEMES:
            try:
                self.style.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
                self.style.tk.call('package', 'require', 'awthemes')
                self.style.tk.call('::themeutils::setHighlightColor', self.style_name, '#007000') # TODO
                self.style.tk.call('package', 'require', self.style_name)
                self.style.theme_use(self.style_name)
            except tk.TclError:
                logger.warning(self._logTag + 'awthemes-10.4.0 not found in folder data')
                logger.warning(self._logTag + '  1. If you want to use awthemes, download:')
                logger.warning(self._logTag + '     https://sourceforge.net/projects/tcl-awthemes/')
                logger.warning(self._logTag + '  2. Extract the contents of the file awthemes-10.4.0.zip')
                logger.warning(self._logTag + '     into the data/ folder')
                logger.warning(self._logTag + '')
                self.style_name = 'default'
                self.style.theme_use(self.style_name)
        else:
            try:
                self.style.theme_use(self.style_name)
            except tk.TclError:
                logger.warning(self._logTag + f'TclError Style{self.style_name}')
                self.style_name = 'default'
                self.style.theme_use(self.style_name)

        logger.info(self._logTag + f'Using style_name: {self.style_name}')
        apply_theme_background(self.main_win)     # GUI-64: no light borders around the ttk widgets
        # GUI-71: the main window shows up when it is complete; until then a small start window
        self.main_win.withdraw()
        self._start_splash = StartSplash(self.main_win, f'Version {VER}')
        #################################################################
        self.main_win.title(f"P.ython o.ther P.acket T.erminal {VER}")
        guiCfg = POPT_CFG.load_guiPARM_main()
        self.main_win.geometry(f"{guiCfg.get('gui_parm_main_width', 1400)}x{guiCfg.get('gui_parm_main_height', 850)}")
        # self.main_win.attributes('-topmost', 0)
        # B30 (gap audit, PRIO 136 c): the logo as the DEFAULT icon of this root - every later Toplevel, dialog and
        # message box gets it too (before: a window-only icon, and ~38 of 81 windows showed none)
        set_window_icon(self.main_win, default=True)
        self.main_win.protocol("WM_DELETE_WINDOW", self.quit_popt)    # R68: asks first (quit_ask)
        from gui.guiMain.quit_ask import bind_mac_quit
        bind_mac_quit(self.main_win, self.quit_popt)                     # GUI-309: Cmd-Q on macOS the same way
        ######################################
        ######################################
        # S2 (GUI-177 B6): the live core only in core_boot - start, tasker drive, UI event bus, end
        # R71: or the stand-in on a network client of a station far away (gui/remote_connect/remote_boot.py)
        given = getattr(self, '_core_boot_given', None)
        self.core_boot = given if given is not None else CoreBoot(popt_handler)
        # Fern-GUI S2 (Auftrag 3): queries and commands only over the UiClient, config through the mirror - first,
        # the window's build already sends commands (RX echo)
        self.ui_client, self.cfg_mirror = self._make_ui_client()
        note_main_client(self.ui_client)                # has_query: what this client may ask (remote: its login)
        # R68 (WARTESTELLEN_R67 #6): the frames read snapshots while they are built, before the collector below -
        # their versions in one round trip too; handed over (detached) once the collector has its own
        from gui.guiMain.ui_snap_versions import SnapVersions
        self.snap_versions_early = SnapVersions()
        from gui.settings.cfg_write import register_main
        register_main(self)     # R67: a settings window without a way to it no longer writes core areas locally
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._get_colorMap = lambda : COLOR_MAP.get(self.style_name, ('#000000',  '#d9d9d9'))
        ######################################
        # Init Vars
        self.text_size  = POPT_CFG.load_guiPARM_main().get('gui_parm_text_size', 13)
        ###############################
        self._root_dir  = get_root_dir()
        self._root_dir  = self._root_dir.replace('/', '//')
        ###############################
        # Icons
        self._start_splash.step('splash_start_icons')
        self.guiIcon    = GuiIcons()
        self._start_splash.step('splash_start_win')
        #####################
        # Buffer
        # PRIO 142 F3 / R83 (user bug): the connect dialog's favourites and history are the station's - locally
        # the core's config, in the remote GUI the remote station's (connect_favs / connect_history below)
        self.conn_lists             = ConnLists(self)
        self._remote_mon_pack_buff  = RemoteMonBuffers()   # G3: bounded per UID and in UIDs
        #####################
        # GUI VARS
        # GLb Setting Vars
        self.setting_sound          = tk.BooleanVar(self.main_win)
        self.setting_sprech         = tk.BooleanVar(self.main_win)
        self.setting_bake           = tk.BooleanVar(self.main_win)
        self.setting_rx_echo        = tk.BooleanVar(self.main_win)
        self.setting_tracer         = tk.BooleanVar(self.main_win)
        self.setting_auto_tracer    = tk.BooleanVar(self.main_win)
        self.setting_dx_alarm       = tk.BooleanVar(self.main_win)
        self.setting_noty_bell      = tk.BooleanVar(self.main_win)
        self.setting_stat_bar_top   = tk.BooleanVar(self.main_win, value=True)     # GUI-79: AX25StatusFrame
        self.setting_ax25_details   = tk.BooleanVar(self.main_win, value=True)     # user 22.12.: extended top bar
        self.setting_sprech_gtts    = tk.BooleanVar(self.main_win)     # B-0195: Google voice (online) instead of local
        self.setting_stat_bar_bottom = tk.BooleanVar(self.main_win, value=True)    # GUI-79: ConnStatusBar
        self.setting_mon_encoding   = tk.StringVar( self.main_win)
        ###################
        # Stat INFO (Name,QTH usw)
        self.stat_info_encoding_var = tk.StringVar(self.main_win)
        # Tabbed SideFrame FT
        self.ft_progress_var        = tk.StringVar(self.main_win)
        self.ft_size_var            = tk.StringVar(self.main_win)
        self.ft_duration_var        = tk.StringVar(self.main_win)
        self.ft_bps_var             = tk.StringVar(self.main_win)
        self.ft_next_tx_var         = tk.StringVar(self.main_win)
        # Tabbed SideFrame Channel
        self.link_holder_var        = tk.BooleanVar(self.main_win)
        # Tabbed SideFrame Monitor
        self.mon_to_add_var         = tk.StringVar(self.main_win)
        self.mon_cmd_var            = tk.BooleanVar(self.main_win)
        self.mon_poll_var           = tk.BooleanVar(self.main_win)
        self.mon_port_var           = tk.StringVar(self.main_win)
        self.mon_call_var           = tk.StringVar(self.main_win)
        self.mon_scroll_var         = tk.BooleanVar(self.main_win)
        self.mon_pid_var            = tk.StringVar(self.main_win)
        self.mon_dec_aprs_var       = tk.BooleanVar(self.main_win)
        self.mon_aprs_sym_var       = tk.BooleanVar(self.main_win, value=True)    # GUI-103: APRS symbols
        self.mon_dec_dist_var       = tk.BooleanVar(self.main_win)
        self.mon_dec_nr_var         = tk.BooleanVar(self.main_win)
        self.mon_dec_hex_var        = tk.BooleanVar(self.main_win)
        self.mon_prp_dec_var        = tk.StringVar(self.main_win)
        self.mon_port_on_vars       = {}
        self.mon_locked             = False     # A12: this remote login has no monitor (monitor_locked)
        self._mon_ports_off         = set()     # GCV-21: the stored 'monitor off', also of ports not known yet
        self.mon_history            = MonHistory()      # PRIO 111: raw frames + system lines, text and table
        self._mon_redraw_after      = None
        # the configured ports, also those that did not open at the start (device unplugged): their stored
        # 'monitor off' was dropped on load and lost on the next save (bug hunt 22.12.). S2 (GUI-177): a port opened
        # later gets its variable on first use (mon_port_on_var); the core's ports are not asked during the build
        for port_id in sorted(set(mirror_of(self).get_port_CFGs())):
            self.mon_port_on_var(port_id)
        self.mon_filter             = MonitorFilter()   # G4: replaced from cfg in _init_GUI_vars_fm_CFG
        self.mon_freeze             = MonitorFreeze()   # GUI-103: monitor pause without loss (not saved)
        self.setting_mon_freeze     = tk.BooleanVar(self.main_win, value=False)
        self.mon_colors             = MonitorColors()   # G6b: replaced from cfg in _init_GUI_vars_fm_CFG
        # PRIO 111: a decoder switch changes how the whole history reads - drawn again (the ports: mon_port_on_var)
        for var in (self.mon_dec_aprs_var, self.mon_aprs_sym_var, self.mon_dec_dist_var, self.mon_dec_nr_var,
                    self.mon_dec_hex_var, self.mon_prp_dec_var, self.setting_mon_encoding):
            var.trace_add('write', lambda *_a: self.request_mon_redraw())
        self.mon_port_var.set('0')
        ################################################
        # Controlling
        self.channel_index  = 1
        self._mon_mode      = 0
        self._tracer_alarm  = False
        ####################
        self._quit          = False
        self._init_state    = 0
        # GUI PARAM
        self._parm_rx_beep_cooldown             = 2  # s
        ########################################
        ########################################
        # Toplevel Win Manager
        self.toplevel_manager = ToplevelManager(self)

        ######################################
        ######################################
        # L/R PW
        self._main_pw       = ttk.PanedWindow(self.main_win, orient='horizontal')
        self._main_pw.pack(fill='both', expand=True)

        l_frame             = ttk.Frame(self._main_pw)
        self._r_frame       = ttk.Frame(self._main_pw)
        r_pack_frame        = ttk.Frame(self._r_frame)
        self._r_frame.pack(fill='both', expand=True)
        r_pack_frame.pack( fill='both', expand=True)

        self._main_pw.add(l_frame,       weight=1)
        self._main_pw.add(self._r_frame, weight=0)

        ###########################################
        ###########################################
        # Channel Buttons
        self.chBtn_frame = ChBtnFrame(self, l_frame)
        self.chBtn_frame.pack(side='bottom', fill='x', expand=False)

        ###########################################
        ###########################################
        # Input Output TXT Frames and Status Bar
        self._pw = ttk.PanedWindow(l_frame, orient='vertical', )
        self._pw.pack(side='bottom', expand=1, fill='both')
        # =====================================
        # Upper
        self._TXT_upper_frame   = ttk.Frame(self._pw, borderwidth=0, height=20)
        # Mid
        self._TXT_mid_frame     = ttk.Frame(self._pw, borderwidth=0, )
        # Lower
        self._TXT_lower_frame   = ttk.Frame(self._pw, borderwidth=0, )
        # =====================================
        self._TXT_upper_frame.pack(side='bottom', expand=1, fill='both')
        self._TXT_mid_frame.pack(  side='bottom', expand=1, fill='both')
        self._TXT_lower_frame.pack(side='bottom', expand=1, fill='both')
        self._pw.add(self._TXT_upper_frame, weight=1)
        self._pw.add(self._TXT_mid_frame,   weight=1)
        self._pw.add(self._TXT_lower_frame, weight=1)
        # =====================================
        winPos_cfgTab = {
            0: self._TXT_upper_frame,
            1: self._TXT_mid_frame,
            2: self._TXT_lower_frame,
        }
        txtWin_pos_cfg  = POPT_CFG.get_guiCFG_textWin_pos()
        # =====================================
        # AX25 Status Bar / Connection Status Bar
        qso_frame           = winPos_cfgTab[txtWin_pos_cfg[1]]
        self.AX25StatusBar  = AX25StatusFrame(self, qso_frame)
        self.ConnStatusBar  = ConnStatusBar(  self, qso_frame)
        self.AX25StatusBar.pack(side='top', expand=False, fill='x')
        self.ConnStatusBar.pack( side='bottom', expand=False, fill='x')

        # =====================================
        # Text Frames (QSO/PreWrite/Monitor)
        self._init_prewrite_frame(winPos_cfgTab[txtWin_pos_cfg[0]])
        self._init_qso_frame(     winPos_cfgTab[txtWin_pos_cfg[1]])
        self._init_monitor_frame( winPos_cfgTab[txtWin_pos_cfg[2]])

        ######################################################################
        ######################################################################
        # RIGHT Pane
        self.Alarm_Frame = AlarmIconFrame(r_pack_frame, self)

        ######################################################################
        # GUI Buttons
        conn_btn_frame = ttk.Frame(r_pack_frame, )
        conn_btn_frame.pack(expand=False, pady=5, fill='x')
        self._init_btn(conn_btn_frame)

        ######################################################################
        # Channel Vars / GUI Channels
        self.guiChannels  = GUIChannels(self)
        self.channel_vars = self.guiChannels.channel_vars

        ######################################################################
        # Pane Tabbed Frame
        self._side_pw = ttk.PanedWindow(r_pack_frame, orient='vertical', )
        self._side_pw.pack(expand=True, pady=5, fill='both')
        #
        tabbedF_upper_frame = ttk.Frame(self._side_pw)
        tabbedF_lower_frame = ttk.Frame(self._side_pw)
        tabbedF_upper_frame.pack()
        tabbedF_lower_frame.pack()
        self._side_pw.add(tabbedF_upper_frame, weight=1)
        self._side_pw.add(tabbedF_lower_frame, weight=1)
        # ================================================
        # tabbed Frame
        # B11 (PRIO 30): both plot frames are children of their side notebook, not of the main window
        self.tabbed_sideFrame   = SideTabbedFrame(self, tabbedF_upper_frame,
                                                  path_frame=lambda nb: LiveConnPath(self, nb))
        self.Pacman             = self.tabbed_sideFrame.side_plot
        self.tabbed_sideFrame2  = SideTabbedFrame(self, tabbedF_lower_frame,
                                                  plot_frame=lambda nb: BwPlotFrame(self, nb))
        self.BwPlot             = self.tabbed_sideFrame2.side_plot
        # R65 F3: the upper side frame (178 px at 1280x720): Set and Mon are taller on purpose (user N149, GUI-2-49:
        # the user moves the divider, nothing scrolls); the fit report marks their height 'known', width stays a finding
        self.tabbed_sideFrame.mark_fit_known(('settings', 'monitor'), 'N149/GUI-2-49')
        self._side_guard        = side_pane_guard.install(self._side_pw)     # user report 22.12.: tabs twice

        ######################################################################
        # GUI Utility Stuff
        # G6: full screen / menu bar on-off (F11, Ctrl+F11, menu "Settings")
        self.view_mode = ViewMode(self.main_win, lambda: getattr(getattr(self, '_guiUtils', None), 'menubar', None),
                                  notify=lambda: self.sysMsg_to_monitor(self._getTabStr('menubar_hidden_hint')))
        self._guiUtils = GuiUtilities(self)
        self._guiUtils.init_menubar()       # MenuBär
        self.apply_module_views()           # N131: side pages / alarm icons of hidden GUI modules
        self._guiUtils.init_r_click_men()   # R-Click Menu
        self._guiUtils.set_binds()          # Global Key-Bindings
        self._guiUtils.set_keybinds()       # Key-Bindings
        # R73 (user): the cursor back into the input field (a window closed or left, after copy, channel switch)
        from gui.guiMain.input_focus import InputFocus
        self.input_focus = InputFocus(self.main_win, self.inp_txt, (self.qso_txt, self.mon_txt))
        self.view_mode.bind_keys()          # G6: F11, Ctrl+F11
        for key in MON_FBAR_KEYS:           # GUI-79: Ctrl+Shift+F opens/closes the monitor quick filter
            self.main_win.bind(key, lambda _e: self.monFrame.filter_host.toggle())

        # ===============================
        # GUI-71: splash at exit and port reinit (listener on the core's shutdown coordinator)
        self.splash = SplashController(self.main_win, self.core_boot.shutdown_coordinator(), owner=self)
        # ===============================
        # GUI Tasker
        self._GuiTasker = GuiTasker(self, )
        self._GuiTasker.start_tk_gc()      # PRIO 28: Tk objects are freed only in the Tk thread
        self._GuiTasker.quit = self._quit
        ####################################################################
        # set Ch Btn Color
        self.ch_status_update()
        # Init Vars fm CFG
        self._init_GUI_vars_fm_CFG()
        self._set_CFG()
        # Text Tags
        self.set_text_tags()
        # .....
        self.update_qso_Vars()
        ############################
        self.Pacman.update_plot_f_ch()
        ##########################################
        # GUI-71: built - show the main window again before anything measures it (geometry, pane positions)
        self._start_splash.close()
        self.main_win.deiconify()
        self.main_win.update_idletasks()
        ##########################################
        # Menubar fix if app starts in fullscreen
        geom = self.main_win.winfo_geometry()
        self.main_win.geometry(geom)
        self._load_pw_pos()

        #################################
        self.switch_channel(self.channel_index)

        #################################
        # S1 U8 (R51): the window collects the core's UI events itself, in the Tk thread (subscribed before
        # set_gui, so nothing published in between is lost); the core keeps this subscription (save_all, close)
        self.ui_collector = self._make_ui_collector()
        early, self.snap_versions_early = self.snap_versions_early, None
        early.detach()                  # R68 (#6): the collector's versions from here on (one subscription)
        self.ui_event_sub = self.ui_collector.sub if self.ui_collector is not None else None
        # S2 (order 3): QSO and monitor as streams of the UI client, read on the collector's qso_new / mon_new
        from gui.guiMain.ui_streams_tk import StreamReader
        self.ui_streams = StreamReader(self)
        # A12 / PRIO 169 b: the pre-write text of a channel is shared through the core (pre.get / pre.set)
        from gui.guiMain.pre_share import PreShare
        self.pre_share = PreShare(self)
        # set GUI Var to Port Handler
        self.core_boot.attach(self)
        # R71: a window on a station far away shows that connection in the status line (None for the local core)
        from gui.remote_connect.remote_link import link_window
        self.remote_link = link_window(self)
        # S2: set_gui builds the snapshots (prime); the monitor's port colours and its start lines come from the
        # snapshot ports
        self.monFrame.set_tags()
        self.monFrame.monitor_start_msg()
        # audit R42 U-4: first start after an update packed old log files before pruning - say where they are
        from cfg.logger_config import upgrade_archive_note
        upgrade_note = upgrade_archive_note(POPT_CFG.get_guiCFG_language())
        if upgrade_note:
            self.sysMsg_to_monitor(upgrade_note)
        # L5: a user DB file that could not be read at start (empty DB, no saving) is shown, not only logged -
        # asked in the first tasker round (userdb.state; no core round has run yet)
        self._GuiTasker.add_tasker_q(self._userdb_start_notice, prio=False)
        #######################
        # LOOP LOOP LOOP
        self.main_win.after(GUI_TASKER_NOT_BURN_DELAY, self._GuiTasker.tasker)
        logger.info(self._logTag + 'Init Done')
        if getattr(self.core_boot, 'closes_station', True):
            logger.info(self._logTag + "Unblocking Ports")
            core_call(self, 'port.unblock_all')             # S2: runs in the first core round
        else:
            # GCV-4 (KOORDINATION>CORE-270): a remote window never releases the station's ports by itself (nor the
            # start block of --start-blocked) - that stays the station's (console --release-ports, its own GUI)
            logger.info(self._logTag + "Remote window: ports of the station left as they are")
        logger.info(self._logTag + 'Start Tasker')
        self.main_win.mainloop()

    ##############################################################
    def _userdb_start_notice(self) -> bool:
        from gui.UserDB.userdb_notice import show_startup_notice
        state = core_query(self, 'userdb.state') or {}
        return show_startup_notice(self, SimpleNamespace(save_blocked=state.get('save_blocked') is True),
                                   POPT_CFG.get_guiCFG_language())

    def quit_popt(self):
        """ the window's X, the menu Quit and its shortcuts: asks first (R68, gui/guiMain/quit_ask.py); the stop
        signal (check_stop_request) closes without asking """
        from gui.guiMain.quit_ask import confirm_quit
        if not confirm_quit(self):
            return
        self._destroy_win()

    def close_gui_only(self, ask=None) -> bool:
        """ R81 (PLAN-HEADLESS>GUI-18): the window goes, the core runs on - no port block, no close_popt, no end
        of the sound. Asks first (ask(title, text, parent) -> bool, default askyesno); the windows close, the GUI
        state is saved; the GUI tasker ends, hands the core over (core_boot.hand_core_over -> gui_detached, before
        the Tk root goes)
        and destroys Tk; PoPT_GUI_Main() returns with gui_only_closed True. True: closing started """
        if self._quit or self.gui_only != 'ok':
            return False
        lang = POPT_CFG.get_guiCFG_language()
        ask = ask or _askyesno
        if not ask(get_strTab('gui_only_ask_title', lang), get_strTab('gui_only_ask_text', lang), self.main_win):
            return False
        logger.info(self._logTag + 'close GUI only: the window goes, the core runs on')
        self._gui_only_closing = True
        self.gui_only_closed = True
        self._quit = True
        self._GuiTasker.quit = True
        for step in (lambda: self.dw_monitor.stop() if getattr(self, 'dw_monitor', None) is not None else None,
                     self.toplevel_manager.destroy_win,
                     # the splash listens to the core's shutdown coordinator: off, else the core keeps the window
                     lambda: self.splash.close() if getattr(self, 'splash', None) is not None else None,
                     self.save_all_data):           # the core runs on: the config is saved now as by the autosave
            try:
                step()
            except Exception:
                logger.exception('GUI: close GUI only: a closing step failed, closing anyway')
        return True

    def check_stop_request(self) -> bool:
        """ GUI tasker, Tk thread: a stop signal arrived (systemctl stop, reboot, logoff, Ctrl+C) -> close PoPT
        like 'close window', without a question. The signal handler itself only sets the request (it may run
        inside any Tk callback); this runs at the start of a tasker round. True = closing started. """
        req = getattr(self, '_stop_request', None)
        if req is None or self._quit or not req.is_set():
            return False
        logger.info(self._logTag + f"stop requested ({req.reason}), closing PoPT without asking")
        self._destroy_win()
        return True

    def _make_ui_client(self):
        """ (LocalClient, CfgMirror): the only way of the window to the core (S2); (None, mirror) if the core
        has no UI port (the mirror still writes the GUI's own areas) """
        from cfg.cfg_mirror import CfgMirror
        try:
            client = self.core_boot.make_client()
        except (ImportError, AttributeError, TypeError, ValueError) as ex:
            logger.warning(self._logTag + f"no UI client for the core ({ex!r}), commands are not sent")
            client = None
        return client, CfgMirror(client=client)

    def get_ui_client(self):
        """ the one UiClient of the GUI (KOORDINATION>GUI-162): every window reaches the core through it -
        query(), call(), subscribe(); None if the core has no UI port. Events of a window: its own
        get_ui_client().subscribe(handler, kinds=...) in the Tk thread, drained in its tasker """
        return getattr(self, 'ui_client', None)

    def close_ui_client(self):
        """ the client id and its subscriptions go away (quit) """
        client, self.ui_client = getattr(self, 'ui_client', None), None
        note_main_client(None)
        close = getattr(getattr(self, 'cfg_mirror', None), 'close', None)
        if callable(close):
            close()                                     # PRIO 172: a remote GUI's config loader stops
        if client is not None:
            client.close()

    def _make_ui_collector(self):
        events = self.core_boot.ui_events()
        if events is None:
            return None
        from gui.guiMain.ui_events_tk import TkUiCollector
        return TkUiCollector(self, events)

    def _destroy_win(self):
        if self._quit:
            return
        # closing: hold the ports closed for the rest of the run - port.block_all on the port manager, NOT the
        # security center (a closing state must not become the stored incoming mode, R43)
        if getattr(self.core_boot, 'closes_station', True):
            self._block_ports_for_closing()     # R71: never for a window on a station far away
        # PRIO 34: no disconnect here - close_popt() runs the shutdown step 'disconnect_all'
        # (soft disconnect within the time limit, then hard); the exit splash shows its progress
        self._quit = True
        self._GuiTasker.quit = True
        self._splash_exit_start()               # GUI-71, never raises
        self.core_boot.close_sound()            # R63 S2: the core waits for its own sound thread
        # R65 (GUI-2): a step that raises does not stop the shutdown - saving and close_core always follow
        for step in (lambda: self.dw_monitor.stop() if getattr(self, 'dw_monitor', None) is not None else None,
                     lambda: self.monFrame.sysMsg_to_monitor_task(self._getTabStr('mon_end_msg1')),
                     self.toplevel_manager.destroy_win):
            try:
                step()          # dw_monitor.stop (R40: no more polls of the program manager), end line, windows
            except Exception:
                logger.exception('GUI: Closing GUI: a closing step failed, closing anyway')
        logger.info('GUI: Closing GUI: Save GUI Vars & Parameter.')
        try:
            self.save_all_data(save_cfg=False)  # close_popt() saves the config once
        except Exception:                       # R65 (GUI-2): PoPT closes and saves the config in any case
            logger.exception('GUI: Closing GUI: saving the GUI state failed, closing anyway')
        logger.info('GUI: Closing GUI: Closing Ports.')
        try:
            self.monFrame.sysMsg_to_monitor_task('Closing Ports.')
        except Exception:
            pass                                # only a monitor line
        self.core_boot.close_core()             # close_popt() in its own thread

    def _save_GUIvars(self):
        #########################
        # GUI-Vars to cfg
        guiCfg = POPT_CFG.load_guiPARM_main()
        # guiCfg['gui_lang'] = int(self.language)
        guiCfg['gui_cfg_sound']             = bool(self.setting_sound.get())
        guiCfg['gui_cfg_beacon']            = bool(self.setting_bake.get())
        guiCfg['gui_cfg_rx_echo']           = bool(self.setting_rx_echo.get())
        # guiCfg['gui_cfg_tracer']          = bool(self.setting_tracer.get())
        guiCfg['gui_cfg_tracer']            = False
        guiCfg['gui_cfg_auto_tracer']       = bool(self.setting_auto_tracer.get())
        # PRIO 170: the DX alarm switch is the core's (mh_cfg.parm_dx_alarm_on); gui_cfg_dx_alarm stays as it is
        guiCfg['gui_cfg_noty_bell']         = bool(self.setting_noty_bell.get())
        guiCfg['gui_cfg_stat_bar_top']      = bool(self.setting_stat_bar_top.get())
        guiCfg['gui_cfg_stat_bar_bottom']   = bool(self.setting_stat_bar_bottom.get())
        guiCfg['gui_cfg_sprech']            = bool(self.setting_sprech.get())
        sound = sound_access.state(self)        # R63 S2: sound.state of the core
        if sound['gtts_ok']:        # B-0195; without gTTS the stored choice stays (the sound falls back itself)
            guiCfg['gui_cfg_sprech_engine'] = sound['engine']
        guiCfg['gui_cfg_mon_encoding']      = str(self.setting_mon_encoding.get())
        guiCfg['gui_cfg_mon_scroll']        = bool(self.mon_scroll_var.get())
        guiCfg['gui_cfg_mon_dec_aprs']      = bool(self.mon_dec_aprs_var.get())
        guiCfg['gui_cfg_mon_aprs_sym']      = bool(self.mon_aprs_sym_var.get())
        guiCfg['gui_cfg_mon_dec_nr']        = bool(self.mon_dec_nr_var.get())
        guiCfg['gui_cfg_mon_dec_hex']       = bool(self.mon_dec_hex_var.get())
        guiCfg['gui_cfg_mon_prp_dec']       = str(self.mon_prp_dec_var.get())
        guiCfg['gui_cfg_mon_dec_distance']  = bool(self.mon_dec_dist_var.get())
        guiCfg['gui_cfg_mon_ports_off']     = self._mon_ports_off_now()
        guiCfg['gui_cfg_mon_filter']        = self.mon_filter.to_config()
        if hasattr(getattr(self, 'monFrame', None), 'filter_host'):
            self.monFrame.filter_host.save(guiCfg)      # GUI-79: quick filter open/closed
        if hasattr(self, 'view_mode'):
            self.view_mode.save(guiCfg)     # G6: gui_cfg_fullscreen, gui_cfg_menubar
        if getattr(self, 'dw_monitor', None) is not None:
            self.dw_monitor.save(guiCfg)    # R40: pane open/height, chosen instance
        try:
            guiCfg['gui_cfg_rtab_index'] = int(self.tabbed_sideFrame.get_tab_index()), int(self.tabbed_sideFrame2.get_tab_index())
        except (ValueError, TypeError, tk.TclError):
            pass
        # user 22.12.: the tabs hidden per side frame (right click on the tab row)
        guiCfg['gui_cfg_rtab_hidden'] = [list(getattr(side, 'hidden_pages', lambda: [])())
                                         for side in (self.tabbed_sideFrame, self.tabbed_sideFrame2)]
        bw_plot = getattr(self, 'BwPlot', None)     # B29: the ports switched off in the BW plot legend
        if bw_plot is not None and hasattr(bw_plot, 'hidden_ports'):
            guiCfg['gui_cfg_bw_plot_hidden'] = bw_plot.hidden_ports()
        guiCfg['gui_parm_channel_index']    = int(self.channel_index)
        guiCfg['gui_parm_text_size']        = int(self.text_size)
        guiCfg['gui_parm_ax25_details_open'] = bool(getattr(self.AX25StatusBar, 'details_open', False))
        guiCfg[DETAILS_ENABLED_KEY] = bool(self.setting_ax25_details.get())
        # gui_parm_connect_history / _favs (cleanup 13g, PRIO 142): R83 written at each change (conn_lists), never
        # here - in the remote GUI they are the remote station's and must not go into this computer's config
        # guiCfg['gui_cfg_locator'] = str(self.own_loc)
        # guiCfg['gui_cfg_qth'] = str(self.own_qth)
        gui_cfg_set(self, 'gui_main_parm', guiCfg)

    def _save_pacman(self):
        """ the live paths of the Pacman tab: the GUI's own area gui_pacman (the core no longer writes it, CORE-104;
        the tab took over what the core stored before, gui/plots/pacman_store) """
        pacman = getattr(self, 'Pacman', None)
        paths = pacman.path_config() if callable(getattr(pacman, 'path_config', None)) else None
        if paths is not None:
            gui_cfg_set(self, 'gui_pacman', paths)

    def save_all_data(self, save_cfg=True):
        """ GUI state into the config; save_cfg: then hand the main config to the background
        writer. False at shutdown: close_popt() saves it once (CONFIG-24, no double pickling). """
        try:
            self.monFrame.sysMsg_to_monitor_task('Autosave')
        except Exception:
            pass                                # only a monitor line, the saving follows
        # R65 (GUI-2): each part on its own - one that fails (a Tk error at shutdown) does not cost the others,
        # and never the shutdown itself (_destroy_win goes on to close_core)
        for part in (self._save_pacman, self._save_GUIvars, self._save_pw_pos, self.guiChannels.save_Channel_Vars):
            try:
                part()
            except Exception:
                logger.exception(f'GUI: saving {getattr(part, "__name__", part)} failed, the rest is saved')
        # K2 part C (CONFIG>GUI-8, B5): write the GUI state now, not only with the next autosave;
        # non-blocking, the writer keeps only the newest snapshot per file
        if save_cfg:
            core_call(self, 'cfg.save')

    def add_save_all_data_task(self) -> bool:
        """ Autosave: queue the GUI part. True = save_all_data() requests the config save after the
        GUI state, so the core does not pickle it a second time (CONFIG-24). """
        if self._quit:
            return False
        self._GuiTasker.add_tasker_q(self.save_all_data, None, False)
        return True

    ####################
    # Init Stuff
    def _init_GUI_vars_fm_CFG(self):
        #########################
        # GUI-Vars fm cfg
        guiCfg = POPT_CFG.load_guiPARM_main()
        self.setting_sound.set(guiCfg.get('gui_cfg_sound', False))
        self.setting_bake.set(guiCfg.get('gui_cfg_beacon', False))
        self.setting_rx_echo.set(guiCfg.get('gui_cfg_rx_echo', False))
        self.set_rxEcho_icon(self.setting_rx_echo.get())
        core_call(self, 'monitor.rx_echo', on=bool(self.setting_rx_echo.get()))
        """
        if is_linux() and not is_macos():
            self.setting_sprech.set(guiCfg.get('gui_cfg_sprech', False))
        else:
            self.setting_sprech.set(False)
        """
        self.setting_sprech.set(guiCfg.get('gui_cfg_sprech', False))
        """"""
        self.setting_tracer.set(guiCfg.get('gui_cfg_tracer', False))
        self.setting_auto_tracer.set(guiCfg.get('gui_cfg_auto_tracer', False))
        # PRIO 170: the station's switch (core); the old GUI value until the copy can be read (sync_dx_alarm)
        from gui.guiMain import dx_alarm_switch
        stored = dx_alarm_switch.read(self)
        self.setting_dx_alarm.set(stored if stored is not None else guiCfg.get('gui_cfg_dx_alarm', True))
        self.setting_noty_bell.set(guiCfg.get('gui_cfg_noty_bell', False))
        # B-0195; R63 S2: the engine of sound.state, the stored choice while the snapshot is not there yet
        self.setting_sprech_gtts.set(
            sound_access.engine(self, guiCfg.get('gui_cfg_sprech_engine', ENGINE_LOCAL)) == ENGINE_GTTS)
        self.setting_stat_bar_top.set(bool(guiCfg.get('gui_cfg_stat_bar_top', True)))
        self.setting_ax25_details.set(bool(guiCfg.get(DETAILS_ENABLED_KEY, True)))
        self.setting_stat_bar_bottom.set(bool(guiCfg.get('gui_cfg_stat_bar_bottom', True)))
        self.apply_status_bars()
        self.setting_mon_encoding.set(guiCfg.get('gui_cfg_mon_encoding', 'Auto'))
        self.mon_scroll_var.set(guiCfg.get('gui_cfg_mon_scroll', True))
        self.mon_dec_hex_var.set(guiCfg.get('gui_cfg_mon_dec_hex', False))
        self.mon_prp_dec_var.set(guiCfg.get('gui_cfg_mon_prp_dec', 'short'))
        self.mon_dec_nr_var.set(guiCfg.get('gui_cfg_mon_dec_nr', True))
        self.mon_dec_dist_var.set(guiCfg.get('gui_cfg_mon_dec_distance', True))
        self.mon_dec_aprs_var.set(guiCfg.get('gui_cfg_mon_dec_aprs', True))
        self.mon_aprs_sym_var.set(guiCfg.get('gui_cfg_mon_aprs_sym', True) is not False)
        # G4: monitor port on/off and filter (stored since G4; before: all ports on after a restart)
        # GCV-21: kept also for ports not known yet (remote GUI before the port mirror came): their variable is made
        # 'off' when the port comes (mon_port_on_var)
        self._mon_ports_off = set(normalize_ports_off(guiCfg.get('gui_cfg_mon_ports_off', [])))
        for port_id in self._mon_ports_off & set(self.mon_port_on_vars):
            self.mon_port_on_vars[port_id].set(False)
        self.mon_filter = MonitorFilter(guiCfg.get('gui_cfg_mon_filter', {}))
        if hasattr(self, 'view_mode'):
            self.view_mode.load(guiCfg)     # G6
        self.load_mon_colors(guiCfg)        # G6b (written by the settings window, not by _save_GUIvars)
        self._update_mon_filter_views()
        # OWN Loc and QTH
        #self.own_loc = guiCfg.get('gui_cfg_locator', '')
        #self.own_qth = guiCfg.get('gui_cfg_qth', '')
        """ Tab Index / Side Frame Tabs """
        tab1_index, tab2_index = guiCfg.get('gui_cfg_rtab_index', (None, None))
        hidden = guiCfg.get('gui_cfg_rtab_hidden') or ((), ())
        for side, raw in zip((self.tabbed_sideFrame, self.tabbed_sideFrame2), tuple(hidden) + ((), ())):
            if hasattr(side, 'set_hidden_pages'):
                side.set_hidden_pages(raw)
        self.tabbed_sideFrame.set_tab_index(tab1_index)
        self.tabbed_sideFrame2.set_tab_index(tab2_index)
        self.channel_index = guiCfg.get('gui_parm_channel_index', 1)
        #self.switch_channel(guiCfg.get('gui_parm_channel_index', 1))

    def _set_CFG(self):
        self.set_tracer()
        self.set_auto_tracer()
        self.set_dx_alarm()
        self.set_noty_bell_active()
        self.set_Beacon_icon(self.setting_bake.get())
        self.chk_master_sprech_on()

    ###############################################################
    # Panned Win size load/save
    def _load_pw_pos(self):
        guiCfg = POPT_CFG.load_guiPARM_main()

        # Hierarchie: main_pw → side_pw → pw → mon_pw.
        # Nach jeder sashpos-Änderung update_idletasks() damit die
        # nächste Ebene die neue Geometrie messen kann.
        main_w = self.main_win.winfo_width()
        main_h = self.main_win.winfo_height()

        # _main_pw (horizontal)
        if main_w > 1:
            ratio = guiCfg.get('gui_parm_main_pan_ratio')
            if ratio is not None:
                self._main_pw.sashpos(0, int(ratio * main_w))
            else:
                old_w = guiCfg.get('gui_parm_main_width', main_w)
                old = guiCfg.get('gui_parm_main_pan_pos', 100)
                self._main_pw.sashpos(0, int(old * main_w / old_w) if old_w > 0 else 100)
            self.main_win.update_idletasks()

        # _side_pw (vertical) – Höhe nach _main_pw-Layout messen
        side_h = self._side_pw.winfo_height()
        if side_h > 1:
            ratio = guiCfg.get('gui_parm_side_pan_ratio')
            if ratio is not None:
                self._side_pw.sashpos(0, int(ratio * side_h))
            else:
                old_h = guiCfg.get('gui_parm_main_height', main_h)
                old = guiCfg.get('gui_parm_side_pan_pos', int(main_h / 2))
                self._side_pw.sashpos(0, int(old * side_h / old_h) if old_h > 0 else int(side_h / 2))
            self._side_guard()
            self.main_win.update_idletasks()

        # _pw (vertical) – Höhe nach _side_pw-Layout messen
        pw_h = self._pw.winfo_height()
        if pw_h > 1:
            text_ratios = guiCfg.get('gui_parm_text_pan_ratio')
            if text_ratios is not None:
                for i in range(2):
                    if i < len(text_ratios):
                        self._pw.sashpos(i, int(text_ratios[i] * pw_h))
            else:
                text_pos = guiCfg.get('gui_parm_text_pan_pos', [300, 300])
                old_h = guiCfg.get('gui_parm_main_height', main_h)
                for i, pan_pos in enumerate(text_pos):
                    if i < 2:
                        self._pw.sashpos(i, int(pan_pos * pw_h / old_h) if old_h > 0 else 300)
            self.main_win.update_idletasks()

        # _mon_pw (vertical) – Höhe NACH _pw-Layout messen (kritisch!)
        if hasattr(self._mon_pw, 'sashpos'):
            mon_h = self._mon_pw.winfo_height()
            if mon_h > 1:
                ratio = guiCfg.get('gui_parm_mon_pw_ratio')
                # the sash above the table monitor: the last one (R40: the Direwolf pane may sit before it)
                tree_sash = max(0, len(self._mon_pw.panes()) - 2)
                if ratio is not None:
                    self._mon_pw.sashpos(tree_sash, int(ratio * mon_h))
                else:
                    old = guiCfg.get('gui_parm_mon_pw_pos', 200)
                    old_h = guiCfg.get('gui_parm_main_height', max(mon_h, 850))
                    self._mon_pw.sashpos(tree_sash, int(old * mon_h / old_h) if old_h > 0 else 200)
                if getattr(self, 'dw_monitor', None) is not None:
                    self.dw_monitor.refit()     # R40: the folding pane takes its height from the text above
                if getattr(self, '_mon_guard', None) is not None:
                    self._mon_guard()           # user 22.12.: a saved layout does not hide the text monitor

    def _save_pw_pos(self):
        guiCfg = POPT_CFG.load_guiPARM_main()
        main_w = self.main_win.winfo_width()
        main_h = self.main_win.winfo_height()

        if main_w > 0:
            guiCfg['gui_parm_main_pan_ratio'] = self._main_pw.sashpos(0) / main_w

        side_h = self._side_pw.winfo_height()
        if side_h > 0:
            guiCfg['gui_parm_side_pan_ratio'] = self._side_pw.sashpos(0) / side_h

        # R65 (GUI-2): only with all three text panes (two sashes); a pane missing (monitor mode left unevenly)
        # keeps the stored ratios instead of raising on quit
        if not self._mon_mode and len(self._pw.panes()) >= 3:
            pw_h = self._pw.winfo_height()
            if pw_h > 0:
                try:
                    guiCfg['gui_parm_text_pan_ratio'] = tuple(self._pw.sashpos(pan_id) / pw_h for pan_id in range(2))
                except tk.TclError:
                    logger.warning('GUI: text pane positions not read, the stored ones are kept')

        guiCfg['gui_parm_main_height'] = main_h
        guiCfg['gui_parm_main_width']  = main_w

        if hasattr(self._mon_pw, 'sashpos'):
            mon_h = self._mon_pw.winfo_height()
            tree_sash = max(0, len(self._mon_pw.panes()) - 2)      # R40: above the table monitor
            if mon_h > 0:
                guiCfg['gui_parm_mon_pw_ratio'] = self._mon_pw.sashpos(tree_sash) / mon_h
            guiCfg['gui_parm_mon_pw_pos'] = int(self._mon_pw.sashpos(tree_sash))

        gui_cfg_set(self, 'gui_main_parm', guiCfg)

    ###############################################################
    # GUI Init Stuff
    def _init_btn(self, frame):
        self._conn_btn = tk.Button(frame,
                                   text="Connect",
                                   bg="green",
                                   width=8,
                                   command=self.toplevel_manager.open_new_conn_win,
                                   relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                                   highlightthickness=0,
                                   )
        self._conn_btn.pack(side='left')

        self._mon_btn = tk.Button(frame,
                                  text="Monitor",
                                  bg="yellow",
                                  width=8,
                                  command=lambda: self.switch_channel(0),
                                  relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                                  highlightthickness=0,
                                  )
        self._mon_btn.pack(side='left', padx=2)

    def _init_prewrite_frame(self, parent_frame: ttk.Frame):
        self._pre_txt_frame = PreTxtFrame(self, parent_frame)
        self.inp_txt        = self._pre_txt_frame.get_inp_txt()

    def _init_qso_frame(self, parent_frame: ttk.Frame):
        self.qso_frame  = QsoFrame(self, parent_frame)
        self.qso_txt    = self.qso_frame.get_qso_txt()

    def _init_monitor_frame(self, parent_frame: ttk.Frame):
        self._mon_pw = ttk.PanedWindow(parent_frame, orient='vertical')
        self._mon_pw.pack(fill='both', expand=True)

        self.monFrame       = MonitorFrame(self, self._mon_pw)
        self.mon_tree_frame = MonitorTreeFrame(self, self._mon_pw)

        self.monFrame.pack(fill='both', expand=True)
        self.mon_tree_frame.pack(fill='both', expand=True)
        self.apply_text_wrap()      # PRIO 184 (rest a): the line wrap switches of this GUI
        self.apply_date_fmt()       # PRIO 184 (rest d): the date format of the GUI
        from gui.guiMain import sysop_active
        self.sysop_active = sysop_active.attach(self)   # PRIO 184 (rest b2): key/mouse -> text.sysop_active (AFK)

        self._mon_pw.add(self.monFrame, weight=1)
        self._mon_pw.add(self.mon_tree_frame, weight=0)

        self.mon_txt         = self.monFrame.get_mon_txt()
        # R40 Direwolf monitor (variant B): a folding pane between text and table monitor, only while a port
        # uses a managed program; None without the view (DEV-Direwolf)
        from gui.guiMain.frames import guiMain_DwMonitor
        self.dw_monitor = guiMain_DwMonitor.build(self, self._mon_pw, self.mon_txt, POPT_CFG.load_guiPARM_main(),
                                                  self._getTabStr)
        # user 22.12.: the text monitor stays visible, the table monitor is the extra and gives way
        from gui.guiMain.frames import mon_pane_guard
        self._mon_guard = mon_pane_guard.install(self._mon_pw, self.mon_txt)

    def cfg_reloaded(self, areas) -> bool:
        """ GUI-285 (via GUI-281's tasker): the remote GUI built the main window while the station's stations or
        ports were not read yet (factory copy) - the QSO and monitor colours of the station now. -> False: side bars
        and tabs may still hold values of the build time, the main window keeps holding the factory mark (GUI-44).
        True only when the whole main window was drawn again: either of its two views answering True releases it """
        if {'stat_cfgs', 'port_cfgs'} & set(areas):
            self.set_text_tags()
        if 'port_cfgs' in areas:
            self.mon_ports_changed()
        return False

    def mon_ports_changed(self):
        """ GCV-21 (Testwache, remote GUI): the port mirror came or changed - every configured port has its monitor
        on/off variable (a stored 'off' kept) and the port check boxes of the monitor filter are drawn again """
        for port_id in sorted(set(mirror_of(self).get_port_CFGs())):
            self.mon_port_on_var(port_id)
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if side is not None and hasattr(side, '_mon_port_box'):
                draw_mon_ports(side, sorted(self.mon_port_on_vars))

    def _mon_ports_off_now(self) -> list:
        """ the ports with monitor off, to be stored. GCV-21: without the port mirror (remote GUI, not read yet) a
        stored 'off' of a port without a variable is written back as it was, never dropped; with it as before: the
        configured ports (a deleted port loses its entry) """
        off = {port_id for port_id, var in self.mon_port_on_vars.items() if not var.get()}
        unread = getattr(mirror_of(self), 'unread', None)          # a stand-in config of a test may lack it
        if callable(unread) and unread(['port_cfgs']):
            off |= self._mon_ports_off - set(self.mon_port_on_vars)
        self._mon_ports_off = off
        return sorted(off)

    # Text Tags
    def set_text_tags(self):
        self.qso_frame.set_tags()
        self.monFrame.set_tags()
        self._pre_txt_frame.set_tags()
        if getattr(self, 'dw_monitor', None) is not None:
            self.dw_monitor.set_tags()
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            gpio = getattr(side, 'gpio_status', None)
            if gpio is not None:
                gpio.set_tags()             # P182: state colours for the theme now

    def open_gpio_status(self) -> bool:
        """ P182: the side tab GPIO (upper side frame, else the lower one); False when both hide it """
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if side is not None and side.select_page('gpio'):
                return True
        return False

    # END Init Stuff
    ######################################################################
    ######################################################################
    # Sound TODO !!!
    def _kanal_switch(self):
        """ Triggered on CH BTN Click """
        #threading.Thread(target=self._kanal_switch_sprech_th).start()
        self._kanal_switch_sprech_th()

    def _speak_channel(self, wait=False):
        sound_access.speak(self, '{} {} .'.format(self._getTabStr('channel'), self.channel_index), wait=wait)

    @staticmethod
    def _spoken(ch_vars, text: str):
        """ R63 S2: done of sound.speak for a channel's speech buffer - the core took the text: it leaves the
            buffer; text that came in while the command ran stays (before: SOUND.sprech() answered at once) """
        def done(queued):
            if queued and ch_vars.t2speech_buf.startswith(text):
                ch_vars.t2speech_buf = ch_vars.t2speech_buf[len(text):]
        return done

    def _kanal_switch_sprech_th(self):
        """ R63 S2: the texts go to the core as sound.speak (sound_access). R68 (WARTESTELLEN_R67 #14): the row of
        the snapshot 'channels' (calls), no query per channel switch """
        ch_vars = self.get_ch_var(ch_index=self.channel_index)
        row = channel_snap(self, self.channel_index)
        if row is not None:
            if ch_vars.t2speech \
                    and ch_vars.t2speech_buf:
                to_speech = str(ch_vars.t2speech_buf)
                sound_access.speak(self, to_speech, done=self._spoken(ch_vars, to_speech))

            else:
                # GUI-190: the call from the channel row (conn was the live object before S2, unset since)
                ch_vars.t2speech_buf = ''
                sound_access.speak(self, '{} {} . {} .'.format(self._getTabStr('channel'),
                                                               self.channel_index,
                                                               row.get('to_call', '')), wait=False)

        else:
            if not ch_vars.t2speech:
                ch_vars.t2speech_buf = ''
                self._speak_channel()
            elif ch_vars.t2speech_buf:
                to_speech = str(ch_vars.t2speech_buf)
                spoken = self._spoken(ch_vars, to_speech)

                def done(queued):
                    spoken(queued)
                    if not queued:
                        self._speak_channel()
                if not sound_access.speak(self, to_speech, done=done):
                    self._speak_channel()
            else:
                self._speak_channel()

    def check_sprech_ch_buf(self):
        ch_vars = self.get_ch_var(ch_index=self.channel_index)
        if int(self.channel_index) in busy_channels(self):            # every round: the snapshot
            if ch_vars.t2speech and ch_vars.t2speech_buf:
                to_speech = str(ch_vars.t2speech_buf)
                if sound_access.speech_on(self):
                    # R63 S2: one text at a time - the buffer grows while the core answers
                    if not sound_access.speaking(self):
                        sound_access.speak(self, to_speech, done=self._spoken(ch_vars, to_speech))
                else:
                    ch_vars.t2speech_buf = ''

            elif not ch_vars.t2speech:
                ch_vars.t2speech_buf = ''
        else:
            ch_vars.t2speech_buf = ''

    def rx_beep_sound(self):
        for k in self.channel_vars.keys():
            if 0 < k < SERVICE_CH_START:
                ch_vars = self.get_ch_var(ch_index=k)
                if ch_vars.rx_beep_cooldown < time.time():
                    ch_vars.rx_beep_cooldown = time.time() + self._parm_rx_beep_cooldown
                    if ch_vars.rx_beep_opt:
                        if ch_vars.rx_beep_tr:
                            ch_vars.rx_beep_tr = False
                            sound_access.cue(self, sound_access.CUE_RX_BEEP)
    # Sound
    ######################################################################
    ######################################################################
    # GC
    def add_thread_gc(self, thread: threading.Thread):
        self._GuiTasker.add_thread_gc(thread)

    def add_win_gc(self, trash_win):
        self._GuiTasker.add_win_gc(trash_win)

    ######################################################################
    ######################################################################
    def update_aprs_msg_win(self, aprs_pack):
        self._GuiTasker.add_tasker_q(self.toplevel_manager.update_aprs_msg_win_task, aprs_pack)

    #######################################################################
    ###############################################################
    # QSO WIN
    def update_qso_Vars(self):
        self.qso_frame.update_qso_Vars()
        self._pre_txt_frame.update_qso_Vars()

        ch_vars = self.get_ch_var(ch_index=self.channel_index)
        ch_vars.new_data_tr = False
        ch_vars.rx_beep_tr  = False

        # self.main_class: gui.guiMainNew.TkMainWin
        # user 22.12.: RX-BEEP, ANSI and time of the channel in the side frames' channel tab (channel change, start)
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if hasattr(side, 'show_channel_checks'):
                side.show_channel_checks()

    def sysMsg_to_qso(self, data: str, ch_index):
        self._GuiTasker.add_tasker_q(self.qso_frame.sysMsg_to_qso_task, (data, ch_index))

    text_variant_seq = 0        # PRIO 184 (rest b1): counts the events text_variant (side_global asks again)

    # A12 / PRIO 169 b: hooks of gui/guiMain/pre_share.PreShare (the field: frames/guiMain_PreTxtFrame.py)
    def pre_text(self, ch_id):
        return self._pre_txt_frame.pre_text(ch_id)

    def pre_apply(self, ch_id, text, sent):
        self._pre_txt_frame.pre_apply(ch_id, text, sent)

    def pre_hint(self, ch_id, by):
        self._pre_txt_frame.pre_hint(ch_id, by)

    def pre_note(self, ch_id, length):
        self._pre_txt_frame.pre_note(ch_id, length)

    def pre_note_wanted(self) -> bool:
        """ R83-1 C16: the 'too long to share' line only where sharing is on (service_states.pre_note_wanted) """
        from gui.guiMain.service_states import pre_note_wanted
        alarm = getattr(self, 'Alarm_Frame', None)
        local = getattr(alarm, '_rgui_local_win', True)
        return pre_note_wanted(local, getattr(alarm, '_rgui', None))

    def pre_note_refresh(self):
        """ R83-1 C16: the remote GUI access went on or off - the lines of the channel shown again """
        frame = getattr(self, '_pre_txt_frame', None)
        if frame is not None:
            frame.show_hint_of(self.channel_index)

    def pre_focused(self, ch_id) -> bool:
        return self._pre_txt_frame.pre_focused(ch_id)

    def pre_local_channels(self) -> list:
        """ channels whose own copy (gui_channel_vars) still has a text from before A12 """
        return [ch for ch, ch_var in dict(self.channel_vars).items()
                if ch and str(getattr(ch_var, 'input_win', '') or '').strip()]

    def qso_from_core(self):
        """ A12: the stream reader got the core's history index - the QSO windows start empty """
        self.qso_frame.qso_from_core()

    def pre_changed(self, ch_id=None, rev=0, by=''):
        """ UI event pre_changed: another GUI wrote the channel's pre-write text """
        share = getattr(self, 'pre_share', None)
        if share is not None:
            share.changed(ch_id, rev, by)

    def text_variant_changed(self, _call=''):
        """ UI event text_variant: the global tab of the side frame asks text.variants again in its next round """
        self.text_variant_seq += 1

    def charset_auto(self, call='', enc=''):
        """ GCV-55: UI event charset_auto - a short note in the lower status bar (ConnStatusBar), no dialog """
        bar = getattr(self, 'ConnStatusBar', None)
        if bar is not None and call and enc:
            self._GuiTasker.add_tasker_q(bar.show_charset_note, (str(call), str(enc)))

    def set_peer_ansi(self, ch_id=None, uid='', gen=None):
        """ R82 (CORE>GUI-2-14, cli_station_ident_login.md 2.5): UI event peer_ansi - the peer of the channel shows
        ANSI (A in its {..}, user DB 'yes'): the channel's ANSI display goes on, once per connection. Only while
        uid / gen still name the connection on the channel (P151; a snapshot without the connection yet does not
        refuse - the RX path checks the uid, QsoFrame._ansi_segments). The sysop may switch it off again; a new
        connection starts off. True when switched on. """
        try:
            ch_id = int(ch_id or 0)
        except (TypeError, ValueError):
            return False
        uid = str(uid or '')
        if not ch_id or not uid:
            return False
        ref = conn_ref(self, ch_id)
        if ref.get('uid') and ref['uid'] != uid:
            return False
        try:
            if gen is not None and ref.get('gen') and int(gen) != int(ref['gen']):
                return False
        except (TypeError, ValueError):
            return False
        ch_vars = self.get_ch_var(ch_index=ch_id)
        if getattr(ch_vars, 'ansi_uid', '') == uid:
            return False                            # this connection had it already (switched off by hand: off)
        ch_vars.ansi_opt, ch_vars.ansi_uid = True, uid
        qso = getattr(self, 'qso_frame', None)
        if qso is not None and hasattr(qso, 'reset_ansi'):
            qso.reset_ansi(ch_id)
        if int(self.channel_index or 0) == ch_id:
            for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
                if hasattr(side, 'show_channel_checks'):
                    side.show_channel_checks()
        return True

    def see_end_qso_win(self):
        self.qso_frame.see_end_qso_win()
    # END QSO WIN
    ###############################################################

    ###############################################################
    # Monitor WIN
    def _splash_exit_start(self):
        """ Review R17b: the splash must never keep PoPT from closing (close_popt must run) """
        try:
            if getattr(self, 'splash', None) is not None:
                self.splash.start_exit()
                self.splash.add_line(self._getTabStr('mon_end_msg1'))
        except Exception as ex:
            logger.error(self._logTag + f"exit splash failed: {ex!r}", exc_info=True)

    def splash_line(self, text: str):
        """ A line for the exit splash (any thread); never raises """
        try:
            if getattr(self, 'splash', None) is not None:
                self.splash.add_line(text)
        except Exception as ex:
            logger.error(self._logTag + f"splash line failed: {ex!r}", exc_info=True)

    def set_mon_frozen(self, on: bool, reason: str = ''):
        """ monitor pause (Global switch, GUI-103): text and table monitor stop showing new frames, they are held;
            on resume all of them are shown in order. reason 'full': a monitor limit was reached (hint) """
        on = bool(on)
        if on == self.mon_freeze.frozen:
            self.setting_mon_freeze.set(on)
            return
        if on:
            hist = getattr(self, 'mon_history', None)
            self.mon_freeze.freeze(hist.mark() if hist is not None else 0)     # PRIO 111: only the mark
            self.setting_mon_freeze.set(True)
            self.sysMsg_to_monitor(self._getTabStr('glb_mon_pause_on'))
            return
        mark, rows, _lines = self.mon_freeze.thaw()
        self.setting_mon_freeze.set(False)
        if reason == 'full':
            self.sysMsg_to_monitor(self._getTabStr('glb_mon_pause_full').format(rows))
        # PRIO 111: what came during the pause, from the history with the filter as it is now
        hist = getattr(self, 'mon_history', None)
        if hist is not None:
            plan, _shown, _seen = replay_plan(hist.entries()[max(0, mark - hist.dropped):],
                                              frame_filter(self.mon_port_on_vars, self.mon_filter),
                                              PARAM_MAX_MON_TREE_ITEMS, MON_BATCH_TO_PROCESS)
            table = [f for kind, part in plan if kind == 'frames' for f in part]
            if table:
                self.monitor_tree_update(table)
        self._GuiTasker.add_tasker_q(self.monFrame.monitor_resume_task, mark, False)

    def monitor_locked(self, locked: bool):
        """ A12 (GUI-2-178, the GUI tasker when it changes): this remote login has no monitor (operator / viewer) -
            one monitor line, the side tab's filter line, every station monitor's status line; open again: they go """
        self.mon_locked = bool(locked)
        lang = POPT_CFG.get_guiCFG_language()
        if locked:
            self.sysMsg_to_monitor(get_strTab('mon_admin_only', lang))
        self._update_mon_filter_views()
        tm = getattr(self, 'toplevel_manager', None)
        for win in list(getattr(tm, 'station_monitors', {}).values()):
            fnc = getattr(win, 'show_monitor_locked', None)
            if callable(fnc):
                fnc(self.mon_locked)

    def monitor_lost(self, count: int):
        """ A12: entries the core's monitor ring dropped (it was full) - one line, no error """
        self.sysMsg_to_monitor(get_strTab('mon_ring_lost', POPT_CFG.get_guiCFG_language()).format(int(count)))

    def sysMsg_to_monitor(self, var: str):
        self.splash_line(var)                   # GUI-71: shown while the exit splash is open
        self._GuiTasker.add_tasker_q(self.monFrame.sysMsg_to_monitor_task, var)

    # END Monitor WIN
    ###############################################################
    ###############################################################
    # Monitor Tree
    def monitor_tree_update(self, ax25pack_batch: list):
        self._GuiTasker.add_tasker_q(self.mon_tree_frame.monitor_tree_update_task, ax25pack_batch, prio=False)

    ###############################################################
    # Remote Monitor
    # === Init
    def init_popt_remote(self, uid: str):
        """ Init fm Connection """
        self._GuiTasker.add_tasker_q(self.init_popt_remote_task, uid, prio=False)

    def init_popt_remote_task(self, uid: str):
        self._remote_mon_pack_buff.init_uid(uid)

    # === TX Cmds
    """
    def send_rem_mon_start(self, cfg: dict, uid: str):
        conn = self._port_handler.get_connections_by_uid(uid)
        if not hasattr(conn, 'get_remote_mon'):
            logger.error(f"Can't find Connection UID ({uid})")
            return
        remote_mon = conn.get_remote_mon()
        remote_mon.cmd_start_gui_remote_mon(cfg)

    def send_rem_mon_stop(self, uid: str):
        conn = self._port_handler.get_connections_by_uid(uid)
        if not hasattr(conn, 'get_remote_mon'):
            logger.error(f"Can't find Connection UID ({uid})")
            return
        remote_mon = conn.get_remote_mon()
        remote_mon.cmd_stop_gui_remote_mon()
    """
    # === RX
    def prp_response_update(self, resp: str, remote_uid: str):
        self._GuiTasker.add_tasker_q(self.toplevel_manager.prp_response_update_task, (resp, remote_uid), prio=False)

    def remote_monitor_update_gui(self, ax25pack: dict, remote_uid: str):
        self._GuiTasker.add_tasker_q(self.remote_monitor_update_task, (ax25pack, remote_uid), prio=False)

    def remote_monitor_update_task(self, arg: tuple):
        rem_mon_ax25conf, remote_uid = arg
        if not rem_mon_ax25conf:
            return

        # == Remote Monitor Buffer
        self._remote_mon_pack_buff.append(remote_uid, rem_mon_ax25conf)

        # == Update Remote Mon GUI if open
        self.toplevel_manager.prp_remote_update_mon(rem_mon_ax25conf, remote_uid)

    # === Getta
    def set_mon_filter(self, cfg: dict):
        """G4: new monitor filter (from the filter dialog); redraws the monitor table."""
        self.mon_filter = MonitorFilter(cfg)
        self.mon_redraw()                       # PRIO 111: text (the history) and table, filtered anew
        self._update_mon_filter_views()

    def set_google_voice(self):
        """ B-0195: quick settings 'Google voice (online)'. Switching on asks once (privacy: every spoken text
        goes to Google); the checkbox shows the engine the sound really uses. """
        want = bool(self.setting_sprech_gtts.get())
        if want and not sound_access.state(self)['gtts_ok']:      # R63 S2: sound.state of the core
            # gap audit R42 (K): without gTTS the box went back silently - now it says why
            self.setting_sprech_gtts.set(False)
            messagebox.showinfo(self._getTabStr('sprech_gtts'), self._getTabStr('sprech_gtts_missing'),
                                parent=self.main_win)
            return
        if want and not messagebox.askyesno(self._getTabStr('sprech_gtts'), self._getTabStr('sprech_gtts_hint'),
                                            default='no', parent=self.main_win):
            self.setting_sprech_gtts.set(False)
            return

        def done(state, error):
            if state is None:
                logger.warning(f"GUI: speech engine not switched: {error}")
                state = sound_access.state(self)
            self.setting_sprech_gtts.set(state['engine'] == ENGINE_GTTS)
        if not sound_access.set_flags(self, done, engine=ENGINE_GTTS if want else ENGINE_LOCAL):
            self.setting_sprech_gtts.set(sound_access.state(self)['engine'] == ENGINE_GTTS)

    def hint_silent(self, title: str, text_key: str):
        """ L21: sound or speech switched on, but nothing here can play it - the switch stays as chosen """
        try:
            messagebox.showinfo(title, self._getTabStr(text_key), parent=self.main_win)
        except tk.TclError as ex:
            logger.debug(f"GUI-Main: hint not shown: {ex}")

    def apply_stat_bar_size(self):
        """ user 22.12.: font size and padding of both status bars from the GUI settings, at once """
        for bar in (getattr(self, 'AX25StatusBar', None), getattr(self, 'ConnStatusBar', None)):
            if bar is None:
                continue
            try:
                bar.apply_size()
            except tk.TclError as ex:
                logger.warning(f"GUI-Main: status bar size: {ex}")

    def apply_ax25_details(self, on=None):
        """ user 22.12.: the extended upper status bar (arrow + protocol details) on/off - Global tab and
        GUI settings; off = the bar as before. on None: take the Global tab switch """
        if on is not None:
            self.setting_ax25_details.set(bool(on))
        bar = getattr(self, 'AX25StatusBar', None)
        if bar is not None and hasattr(bar, 'set_details_enabled'):
            bar.set_details_enabled(bool(self.setting_ax25_details.get()))

    def apply_date_fmt(self):
        """ PRIO 184 (rest d): the date format of the station's config (unit_cfg; a remote GUI: of the core it is
        logged in to, through its mirror) - what the GUI shows from now on """
        from cfg.units import get_unit_cfg
        import fnc.date_fmt as date_fmt
        from gui.guiMain.ui_access import mirror_of
        try:
            date_fmt.set_style(get_unit_cfg(mirror_of(self)).get('date_fmt'))
        except Exception as ex:     # noqa: BLE001 - unreadable: German, as before
            logger.warning(f'GUI-Main: date format not read ({type(ex).__name__})')
            date_fmt.set_style('de')

    def apply_text_wrap(self):
        """ PRIO 184 (rest a): QSO and monitor take the line wrap switches (start, settings saved); the menu shows
        them """
        from gui.guiMain.frames import text_wrap
        text_wrap.load(self)
        text_wrap.apply(self)
        follow = getattr(getattr(self, '_guiUtils', None), 'wrap_vars_follow', None)
        if follow is not None:
            follow()

    def apply_text_font(self):
        """ sketch 22.12.: the text windows take the font of the GUI settings at once """
        from gui import fonts
        fonts.init(self.main_win)                   # forgets the cached choice, TkFixedFont takes the new family
        try:
            self._guiUtils.set_textsize(self.text_size)
        except (tk.TclError, AttributeError) as ex:
            logger.warning(f"GUI-Main: text font: {ex}")
        qso = getattr(self, 'qso_frame', None)
        if qso is not None and hasattr(qso, 'font_changed'):
            qso.font_changed()              # ANSI bold / italic: built again in the new family (GUI-2-161)

    def stat_bar_limits(self) -> dict:
        """ {'top': n, 'bottom': n}: the largest font size each status bar takes in the window as it is now """
        out = {}
        for name, bar in (('top', getattr(self, 'AX25StatusBar', None)), ('bottom', getattr(self, 'ConnStatusBar', None))):
            limit = getattr(bar, 'size_limit', None)
            if limit is not None:
                out[name] = limit
        return out

    def apply_modules(self):
        """ N131 M1: the GUI modules shown changed (gui_cfg_modules): menu bar anew, without a restart; the side bars
        and alarm icons follow where they offer it. Windows open already stay open; the core is not touched. """
        try:
            self._guiUtils.init_menubar()
        except tk.TclError as ex:
            logger.warning(f"GUI-Main: modules: menu bar: {ex}")
        self.apply_module_views()
        # N131 M3 (GUI-2 NIT 186): an open settings window follows at once
        sett = getattr(getattr(self, 'toplevel_manager', None), 'settings_win', None)
        fnc = getattr(sett, 'apply_modules', None)
        if callable(fnc):
            try:
                fnc()
            except tk.TclError as ex:
                logger.warning(f"GUI-Main: modules: settings window: {ex}")

    def apply_module_views(self):
        """ N131 M1: side pages and alarm icons of hidden modules (also at start; 'all' hides nothing). The alarm
        icons follow through AlarmFrame.show_module_icons (N131 M4 a). """
        from gui import gui_modules
        cfg = self._guiUtils.modules_cfg()
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            fnc = getattr(side, 'set_module_pages_off', None)
            if callable(fnc):
                fnc(gui_modules.off_keys('side', cfg))
        alarms = getattr(self, 'Alarm_Frame', None)
        fnc = getattr(alarms, 'show_module_icons', None)
        if callable(fnc):
            fnc(gui_modules.off_keys('alarm', cfg))
        # N131 M4 e: the switches of the side tab Global (both side frames)
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            fnc = getattr(getattr(side, '_global', None), 'set_module_switches_off', None)
            if callable(fnc):
                fnc(gui_modules.off_keys('global', cfg))

    def apply_status_bars(self):
        """ GUI-79: show/hide the channel status bars (quick settings 'Global'), at once, for all channels.
        Shown again in their old place: top bar first, bottom bar at the bottom edge of the QSO frame. """
        for bar, var, side in ((getattr(self, 'AX25StatusBar', None), self.setting_stat_bar_top, 'top'),
                               (getattr(self, 'ConnStatusBar', None), self.setting_stat_bar_bottom, 'bottom')):
            if bar is None:
                continue
            try:
                shown = bool(bar.winfo_manager())
                if var.get() and not shown:
                    others = [w for w in bar.master.pack_slaves() if w is not bar]
                    if others:
                        bar.pack(side=side, expand=False, fill='x', before=others[0])
                    else:
                        bar.pack(side=side, expand=False, fill='x')
                elif not var.get() and shown:
                    bar.pack_forget()
            except tk.TclError as ex:
                logger.warning(f"GUI-Main: status bar on/off: {ex}")

    def _update_mon_filter_views(self):
        """ Side bars and the quick filter bar above the monitor show the current filter """
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if hasattr(side, 'update_mon_filter_info'):
                side.update_mon_filter_info()
        host = getattr(getattr(self, 'monFrame', None), 'filter_host', None)
        if host is not None:
            host.update_view()      # bar fields and the coloured symbol (GUI-79)

    def load_mon_colors(self, gui_cfg=None):
        """G6b: monitor colours by category from gui_main_parm; call again after the settings changed them."""
        if gui_cfg is None:
            gui_cfg = POPT_CFG.load_guiPARM_main()
        self.mon_colors = MonitorColors(gui_cfg.get(MON_COLORS_CFG_KEY, {}),
                                        pms_calls=(mirror_of(self).get_BBS_cfg().get('user', ''),),
                                        own_calls=mirror_of(self).get_stat_CFG_keys())
        if hasattr(self, 'monFrame'):
            self.monFrame.set_category_tags()

    def get_remote_monitor_pack_buffer(self):
        return self._remote_mon_pack_buff.as_dict()

    #######################################################################
    #######################################################################
    # DISCO
    def disco_conn(self):
        if channel_snap(self, self.channel_index) is not None:          # no connection: nothing, as before
            from gui.guiMain.chan_mine import chan_free
            if not chan_free(self, self.channel_index):     # PRIO 108 d: not an own channel of the net operator
                from gui.guiMain.chan_refusal import show_refusal
                show_refusal(self, 'chan.disconnect', int(self.channel_index), 'channel not readable')
                return
            chan_call(self, 'chan.disconnect', ch_id=int(self.channel_index))

    def disco_all(self):
        # PRIO 108 d (G6): the net operator disconnects only its own connections - the question says so
        from gui.guiMain.chan_mine import disco_all_keys
        title, ask = disco_all_keys(self)
        if messagebox.askokcancel(title=self._getTabStr(title),
                                  message=self._getTabStr(ask),
                                  parent=self.main_win):
            chan_call(self, 'chan.disconnect_all')

    def open_sysop_msg(self):
        """ PRIO 184 (a): the dialog 'Message to all channels' (one window; gui/guiMain/sysop_msg) """
        win = getattr(self, '_sysop_msg_win', None)
        if win is not None:
            try:
                win.lift()
                win.refresh()
                return win
            except tk.TclError:
                pass                    # gone with its parent
        from gui.guiMain.sysop_msg import SysopMsgDialog
        self._sysop_msg_win = SysopMsgDialog(self, self._getTabStr)
        return self._sysop_msg_win

    def sysop_msg_closed(self):
        self._sysop_msg_win = None

    def open_port_release(self):
        """ R83 GCV-4: the warning dialog 'Release ports (start block)' of a remote window (one window;
        gui/remote_connect/port_release) - nothing for a role without the release (the entry is grey then) """
        from gui.remote_connect.port_release import PortReleaseDialog, allowed
        win = getattr(self, '_port_release_win', None)
        if win is not None:
            try:
                win.lift()
                return win
            except tk.TclError:
                pass                    # gone with its parent
        if allowed(self) != (True, True):
            return None
        self._port_release_win = PortReleaseDialog(self, self._getTabStr)
        return self._port_release_win

    def port_release_closed(self):
        self._port_release_win = None

    # DISCO ENDE
    def kaffee(self):
        self.monFrame.sysMsg_to_monitor_task('Hinweis: Hier gibt es nur Muckefuck !')
        sound_access.speak(self, 'Gluck gluck gluck blubber blubber')
        #self.open_RoutingTab_win()

    def do_priv(self, event=None):
        # S2: query chan_priv (None without connection or UserDB entry); with a password the command
        # chan.priv_login (the stored values again) starts the login, without one the Priv window opens
        ch_id = int(self.channel_index or 0)
        priv = core_query(self, 'chan_priv', ch_id=ch_id) if ch_id else None
        if priv:
            if priv['sys_pw']:
                core_call(self, 'chan.priv_login', ch_id=ch_id, sys_pw=priv['sys_pw'], attempts=priv['attempts'],
                          fill=priv['fill'], login_cmd=priv['login_cmd'])
            else:
                self.toplevel_manager.open_settings_window('priv_win')

    #######################################################################
    #######################################################################
    # SEND TEXT
    def snd_text(self, event=None):
        self._pre_txt_frame.snd_text()

    def send_ctrl_z(self, event=None):
        """ GUI-307: Ctrl-Z in the input field - 0x1A to the channel's station; 'break' (no Tk <<Undo>>) """
        return self._pre_txt_frame.send_ctrl_z()

    # SEND TEXT
    #######################################################################
    #######################################################################
    # Conn Path Plot
    def add_LivePath_plot(self, node: str, ch_id: int, port_id: int, path=None):
        self._GuiTasker.add_tasker_q(self.Pacman.add_LivePath_plot_task, (node, ch_id, port_id, path))

    def resetHome_LivePath_plot(self, ch_id: int):
        self._GuiTasker.add_tasker_q(self.Pacman.resetHome_LivePath_plot_task, ch_id)

    # END Conn Path Plot
    #######################################################################
    # =====================================
    def conn_btn_update(self):
        """
        Called fm:
        self._ch_btn_clk
        self._port_handler.accept_new_connection
        self._port_handler.end_connection
        """
        tasker = getattr(self, '_GuiTasker', None)
        if tasker is not None:      # R73: an event may come before the window built its tasker
            tasker.add_tasker_q(self.conn_btn_update_task)

    def conn_btn_update_task(self):
        if channel_snap(self, self.channel_index) is not None:
            if self._conn_btn.cget('bg') != "red":
                self._conn_btn.configure(bg="red", text="Disconnect", command=self.disco_conn)
        elif self._conn_btn.cget('bg') != "green":
            self._conn_btn.configure(text="Connect", bg="green", command=self.toplevel_manager.open_new_conn_win)
        self.chBtn_frame.ch_btn_status_update()

    # =====================================
    def _switch_mon_mode(self):
        txtWin_pos_cfg = POPT_CFG.get_guiCFG_textWin_pos()
        if self._mon_mode:
            try:
                if txtWin_pos_cfg == (1, 0, 2):
                    self._pw.remove(self._TXT_lower_frame)
                    self._pw.remove(self._TXT_mid_frame)
                elif txtWin_pos_cfg == (1, 2, 0):
                    self._pw.remove(self._TXT_upper_frame)
                    self._pw.remove(self._TXT_mid_frame)
                else:
                    self._pw.remove(self._TXT_upper_frame)
                    self._pw.remove(self._TXT_lower_frame)
            except tk.TclError:
                pass
            self._pw.add(self._TXT_upper_frame, weight=1)
            self._pw.add(self._TXT_mid_frame,   weight=1)
            self._pw.add(self._TXT_lower_frame, weight=1)
            self.main_win.update_idletasks()
            self._load_pw_pos()

        else:
            self._save_pw_pos()
            if txtWin_pos_cfg == (1, 0, 2):
                frame = self._TXT_upper_frame
            elif txtWin_pos_cfg == (1, 2, 0):
                frame = self._TXT_lower_frame
            else:
                frame = self._TXT_mid_frame
            # R65 (GUI-2): a second call without monitor mode in between finds the pane gone already
            if str(frame) in [str(p) for p in self._pw.panes()]:
                self._pw.remove(frame)

    def _switch_monitor_mode(self):
        self._switch_mon_mode()
        if self._mon_mode:
            self._ch_btn_clk(int(self._mon_mode))
            self._mon_mode = 0
            self._mon_btn.configure(bg='yellow')
            self.ch_status_update()
            return

        self._mon_mode = int(self.channel_index)
        self._ch_btn_clk(0)
        self._mon_btn.configure(bg='green')
        self.ch_status_update()

    def switch_channel(self, ch_ind: int = 0):
        # Channel 0 = Monitor
        if not ch_ind:
            self._switch_monitor_mode()
        else:
            if self._mon_mode:
                self._mon_mode = int(ch_ind)
                self._switch_monitor_mode()
            else:
                self._ch_btn_clk(ch_ind)
        self.on_channel_status_change()

    def _ch_btn_clk(self, ind: int):
        share = getattr(self, 'pre_share', None)
        if share is not None:
            share.flush(int(self.channel_index or 0))   # A12 b: typed and not written yet: now, before the switch
        old_ch_vars = self.get_ch_var(ch_index=int(self.channel_index))
        old_ch_vars.input_win       = self.inp_txt.get('1.0', tk.END)
        old_ch_vars.input_win_tags  = get_all_tags(self.inp_txt)
        self.qso_frame.sync_output_win(old_ch_vars)
        old_ch_vars.output_win_tags = get_all_tags(self.qso_txt)
        old_ch_vars.input_win_cursor_index = self.inp_txt.index(tk.INSERT)
        self.channel_index = int(ind)
        self.update_qso_Vars()
        if share is not None:
            share.show(self.channel_index)              # A12 b: the channel's text of the core (another GUI)
            self._pre_txt_frame.show_hint_of(self.channel_index)
        self.ch_status_update()
        self.conn_btn_update()
        self._reset_noty_bell()
        self.Pacman.update_plot_f_ch(self.channel_index)
        self._kanal_switch()  # Sprech
        focus = getattr(self, 'input_focus', None)
        if focus is not None:       # R73: a channel button took the focus - back to the input, cursor kept
            focus.soon()

    # =====================================
    def snapshot_came(self, name: str):
        """ GCV-27 (ui_access, remote GUI): a snapshot fetched without waiting came with a new value - 'channels'
            draws the channel buttons and the status parts again (they read it at the status event, then the held
            old one). GCV-39 (CORE-502, x10): channel_states too - the button reads both; a late answer of it
            (disconnect: channels v4, channel_states v6) was drawn at the next connection event only. R83-1 B5
            (KOORDINATION>CORE-346): the connect button too - it reads 'channels' and stayed one state behind
            (Connect after a connect, Disconnect after the end) until the next event """
        if name in ('channels', 'channel_states'):
            self.ch_status_update()
        if name == 'channels':
            self.conn_btn_update()

    def ch_status_update(self):
        """ Triggerd when Connection Status has changed (Conn-accept, -end, -resset)"""
        tasker = getattr(self, '_GuiTasker', None)
        if tasker is not None:      # R73: as conn_btn_update
            tasker.add_tasker_q(self.ch_status_update_task)

    def ch_status_update_task(self):
        self.chBtn_frame.ch_btn_status_update()
        self.on_channel_status_change()

    def on_channel_status_change(self):
        """ Triggerd when Connection Status has changed + additional Trigger"""
        self._GuiTasker.add_tasker_q(self.on_channel_status_change_task)

    def on_channel_status_change_task(self):
        self.tabbed_sideFrame.on_ch_stat_change()
        self.tabbed_sideFrame2.on_ch_stat_change()
        self.ConnStatusBar.update_station_info()

    # =====================================
    def update_ft_info(self):
        prog_val = 0
        prog_var = '---.- %'
        size_var = 'Size: ---,- / ---,- kb'
        dur_var = 'Time: --:--:-- / --:--:--'
        bps_var = 'BPS: ---.---'
        next_tx = 'TX in: --- s'
        # S2: the running transfer of the channel - channel_states says whether one runs (snapshot), only then
        # the query channel_detail (its ft rows: the running one first)
        ft = self._ft_running_row()
        if ft is not None:
            prog_val = ft.get('pct', 0.0)
            prog_var = f"{prog_val} %"
            size_var = f"Size: {get_kb_str_fm_bytes(ft.get('done', 0))} / {get_kb_str_fm_bytes(ft.get('size', 0))}"
            left = ft.get('left')
            t_spend = conv_timestamp_delta(datetime.timedelta(seconds=ft.get('spent', 0) or 0))
            t_remaining = conv_timestamp_delta(datetime.timedelta(seconds=left) if left is not None else None)
            dur_var = f'Time: {t_spend} / {t_remaining}'
            bps_var = f"BPS: {format_number(ft.get('baud', 0))}"
            if ft.get('wait'):
                n_tx = (ft.get('last_tx') or time.time()) - time.time()
                next_tx = f'TX in: {max(round(n_tx), 0)} s'

        if self.ft_duration_var.get() != dur_var:
            self.tabbed_sideFrame.ft_progress['value'] = prog_val
            self.tabbed_sideFrame2.ft_progress['value'] = prog_val
            self.ft_progress_var.set(prog_var)
            self.ft_size_var.set(size_var)
            self.ft_duration_var.set(dur_var)
            self.ft_bps_var.set(bps_var)
            self.ft_next_tx_var.set(next_tx)

    def _ft_running_row(self):
        """ the ft row (ft_status.active_rows + last_tx) of the transfer running on this channel, or None """
        ch = int(self.channel_index or 0)
        state = channel_state(self, ch)
        if not state or not state.get('ft_dir'):
            return None
        detail = core_query(self, 'channel_detail', ch_id=ch) or {}
        rows = [row for row in detail.get('ft') or () if int(row.get('ch', ch)) == ch]
        return rows[0] if rows else None

    #########################################
    # Alarms, bell, DX alarm, tracer: gui/guiMain/guiMain_AlarmMixin.py (G7)

    #####################################
    def chk_master_sprech_on(self):
        on = bool(self.setting_sprech.get())

        def done(state, _error):        # R63 S2: sound.set of the core (before: SOUND.master_sprech_on)
            if on and state is not None and not state['speech_ok']:          # gap audit R42 L21
                self.hint_silent(self._getTabStr('gtab_glb_speech'), 'sprech_no_voice')
        sound_access.set_flags(self, done, speech_on=on)
        if on:
            self.tabbed_sideFrame.t2speech.configure(state='normal')
            self.tabbed_sideFrame2.t2speech.configure(state='normal')
        else:
            self.tabbed_sideFrame.t2speech.configure(state='disabled')
            self.tabbed_sideFrame2.t2speech.configure(state='disabled')
        self.guiChannels.set_var_to_all_ch_param()

    #####################################
    def set_incoming_mode(self, mode: str):
        """ menu 'Connections' and the Set > GL switch: the global incoming mode of the security center (stored,
            audited, put on the ports by the port manager; R43, SKIZZE_R43_EINGANGSMODUS 2.4) """
        def done(errors):
            if errors:
                self.sysMsg_to_monitor(self._getTabStr('incoming_mode_failed').format(errors[0][1]))
            self._GuiTasker.add_tasker_q(self._GuiTasker.check_port_blocking)
        sent = incoming_mode.set_mode(self, mode, done)
        if not sent:
            self.sysMsg_to_monitor(self._getTabStr('incoming_mode_failed').format('no core'))
        return sent

    def _block_ports_for_closing(self) -> bool:
        """ the ports held closed at once (command port.block_all): the tasker drives no core round while closing,
            so the last core rounds run here until its job_done came (capped, then on in any case). True = held """
        state = {'done': False}

        def done(_ok, _error):
            state['done'] = True

        if not core_call_then(self, 'port.block_all', done, state=1):
            return False
        collector = getattr(self, 'ui_collector', None)
        if collector is None:
            self.core_boot.last_rounds(lambda: False, rounds=1)     # no job_done without the collector: one round
        else:
            self.core_boot.last_rounds(lambda: state['done'], drain=collector.drain)
        return state['done']

    # =====================================
    # Channel Vars
    def get_ch_var(self, ch_index=0):
        return self.guiChannels.get_ch_var(ch_index=ch_index)

    # =====================================
    def mon_port_on_var(self, port_id: int):
        """ monitor on/off of a port; made on first use for a port set up or opened after the start (on, like
        every port at the start) - before, its frames were dropped with an ERROR each until a restart """
        var = self.mon_port_on_vars.get(port_id)
        if var is None:
            var = tk.BooleanVar(self.main_win, value=port_id not in getattr(self, '_mon_ports_off', ()))   # GCV-21
            var.trace_add('write', lambda *_a: self.request_mon_redraw())     # PRIO 111: the history too
            self.mon_port_on_vars[port_id] = var
        return var

    def request_mon_redraw(self):
        """ PRIO 111: text and table monitor drawn again from the history soon (several switches at once: once) """
        if getattr(self, '_mon_redraw_after', None) is not None or getattr(self, 'main_win', None) is None:
            return
        try:
            self._mon_redraw_after = self.main_win.after(MON_REDRAW_DELAY_MS, self.mon_redraw)
        except (tk.TclError, RuntimeError):
            self._mon_redraw_after = None       # the window is going

    def mon_redraw(self):
        """ PRIO 111: the history drawn again, filtered as now; a paused monitor up to its pause """
        pending = getattr(self, '_mon_redraw_after', None)
        self._mon_redraw_after = None
        if pending is not None:
            try:
                self.main_win.after_cancel(pending)
            except (tk.TclError, ValueError, AttributeError):
                pass                            # already ran or the window is gone: nothing to cancel
        freeze = getattr(self, 'mon_freeze', None)
        until = freeze.mark if freeze is not None and freeze.frozen else None
        if hasattr(self, 'monFrame'):
            self.monFrame.redraw_history(until=until, hint=True)
        if hasattr(self, 'mon_tree_frame'):
            self.mon_tree_frame.rebuild()

    def get_ais_mon_gui(self):
        return self.toplevel_manager.aprs_mon_win

