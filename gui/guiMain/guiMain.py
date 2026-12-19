import time
import tkinter as tk
from tkinter import ttk, messagebox
import threading
from core.popt_core import PoPTCore
from cfg.logger_config import logger, tk_report_callback_exception
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import format_number, conv_timestamp_delta, get_kb_str_fm_bytes, get_strTab

from gui.guiMain.frames.guiMain_AX25StatusFrame import AX25StatusFrame
from gui.guiMain.frames.guiMain_BwPlotFrame import BwPlotFrame
from gui.guiMain.frames.guiMain_ChBtnFrame import ChBtnFrame
from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from gui.guiMain.remote_mon_buffer import RemoteMonBuffers
from gui.guiMain.mon_filter_model import MonitorFilter, normalize_ports_off
from gui.guiMain.guiMain_ViewMode import ViewMode
from gui.guiMain.mon_color_model import MonitorColors, CFG_KEY as MON_COLORS_CFG_KEY
from gui.guiMain.frames.guiMain_MonTreeFrame import MonitorTreeFrame
from gui.guiMain.frames.guiMain_PreTxtFrame import PreTxtFrame
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.guiMain_ChVars import GUIChannels
from gui.guiMain.guiMain_Icons import GuiIcons
from gui.guiMain.guiMain_Tasker import GuiTasker
from gui.guiMain.guiMain_Utilities import GuiUtilities
from gui.guiMain.guiMain_ToplevelManager import ToplevelManager

from cfg.constant import VER, SERVICE_CH_START, COLOR_MAP, STYLES_AWTHEMES_PATH, STYLES_AWTHEMES, \
    GUI_TASKER_NOT_BURN_DELAY
from fnc.os_fnc import get_root_dir
from fnc.gui_fnc import get_all_tags
from sound.popt_sound import SOUND
from gui.plots.guiLiveConnPath import LiveConnPath



class PoPT_GUI_Main:
    def __init__(self, popt_handler: PoPTCore):
        ######################################
        # GUI Stuff
        self._logTag = 'GUI-Main: '
        logger.info(self._logTag + 'start..')
        ###########################################
        self.main_win   = tk.Tk()
        self.main_win.report_callback_exception = tk_report_callback_exception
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
        #################################################################
        self.main_win.title(f"P.ython o.ther P.acket T.erminal {VER}")
        guiCfg = POPT_CFG.load_guiPARM_main()
        self.main_win.geometry(f"{guiCfg.get('gui_parm_main_width', 1400)}x{guiCfg.get('gui_parm_main_height', 850)}")
        # self.main_win.attributes('-topmost', 0)
        try:
            self.main_win.iconbitmap("favicon.ico")
        except Exception as ex:
            # .ico is not supported on every platform (Linux): expected, popt.png follows
            logger.debug(self._logTag + f"favicon.ico not loaded ({ex}), using popt.png")
            try:
                self.main_win.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except Exception as ex:
                logger.warning(self._logTag + f"Couldn't load popt.png: {ex}")
        self.main_win.protocol("WM_DELETE_WINDOW", self._destroy_win)
        ######################################
        ######################################
        self._popt_handler = popt_handler
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._get_colorMap = lambda : COLOR_MAP.get(self.style_name, ('#000000',  '#d9d9d9'))
        ######################################
        # Init Vars
        self._mh        = self._popt_handler.get_MH
        self.text_size  = POPT_CFG.load_guiPARM_main().get('gui_parm_text_size', 13)
        ###############################
        self._root_dir  = get_root_dir()
        self._root_dir  = self._root_dir.replace('/', '//')
        ###############################
        # Icons
        self.guiIcon    = GuiIcons()
        #####################
        # Buffer
        self.connect_history        = POPT_CFG.load_guiPARM_main().get('gui_parm_connect_history', {})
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
        self.mon_dec_dist_var       = tk.BooleanVar(self.main_win)
        self.mon_dec_nr_var         = tk.BooleanVar(self.main_win)
        self.mon_dec_hex_var        = tk.BooleanVar(self.main_win)
        self.mon_prp_dec_var        = tk.StringVar(self.main_win)
        self.mon_port_on_vars       = {}
        all_ports = self._popt_handler.port_manager.ax25_ports
        for port_id in all_ports:
            self.mon_port_on_vars[port_id] = tk.BooleanVar(self.main_win)
            self.mon_port_on_vars[port_id].set(True)
        self.mon_filter             = MonitorFilter()   # G4: replaced from cfg in _init_GUI_vars_fm_CFG
        self.mon_colors             = MonitorColors()   # G6b: replaced from cfg in _init_GUI_vars_fm_CFG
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
        self.BwPlot             = BwPlotFrame(self, self.main_win)
        self.Pacman             = LiveConnPath(self, self.main_win)
        self.tabbed_sideFrame   = SideTabbedFrame(self, tabbedF_upper_frame, path_frame=self.Pacman)
        self.tabbed_sideFrame2  = SideTabbedFrame(self, tabbedF_lower_frame, plot_frame=self.BwPlot)

        ######################################################################
        # GUI Utility Stuff
        # G6: full screen / menu bar on-off (F11, Ctrl+F11, menu "Settings")
        self.view_mode = ViewMode(self.main_win, lambda: getattr(getattr(self, '_guiUtils', None), 'menubar', None))
        self._guiUtils = GuiUtilities(self)
        self._guiUtils.init_menubar()       # MenuBär
        self._guiUtils.init_r_click_men()   # R-Click Menu
        self._guiUtils.set_binds()          # Global Key-Bindings
        self._guiUtils.set_keybinds()       # Key-Bindings
        self.view_mode.bind_keys()          # G6: F11, Ctrl+F11

        # ===============================
        # GUI Tasker
        self._GuiTasker = GuiTasker(self, )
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
        self.monFrame.monitor_start_msg()
        ############################
        self.Pacman.update_plot_f_ch()
        ##########################################
        # Menubar fix if app starts in fullscreen
        geom = self.main_win.winfo_geometry()
        self.main_win.geometry(geom)
        self._load_pw_pos()

        #################################
        self.switch_channel(self.channel_index)

        #################################
        # set GUI Var to Port Handler
        self._popt_handler.set_gui(self)
        #######################
        # LOOP LOOP LOOP
        self.main_win.after(GUI_TASKER_NOT_BURN_DELAY, self._GuiTasker.tasker)
        logger.info(self._logTag + 'Init Done')
        logger.info(self._logTag + "Unblocking Ports")
        self._popt_handler.port_manager.unblock_all_ports()
        logger.info(self._logTag + 'Start Tasker')
        self.main_win.mainloop()

    ##############################################################
    def quit_popt(self):
        self._destroy_win()

    def _destroy_win(self):
        if self._quit:
            return
        self.set_port_blocking(1)
        self._popt_handler.connection_manager.disco_all_Conn()
        self._quit = True
        self._GuiTasker.quit = True
        self._popt_handler.close_sound_PH()
        self.add_thread_gc(SOUND.get_sound_thread())
        self.monFrame.sysMsg_to_monitor_task(self._getTabStr('mon_end_msg1'))
        self._popt_handler.connection_manager.disco_all_Conn()
        """"""
        self.toplevel_manager.destroy_win()
        """"""
        logger.info('GUI: Closing GUI: Save GUI Vars & Parameter.')
        self.save_all_data()
        logger.info('GUI: Closing GUI: Closing Ports.')
        self.monFrame.sysMsg_to_monitor_task('Closing Ports.')
        threading.Thread(target=self._popt_handler.close_popt).start()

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
        guiCfg['gui_cfg_dx_alarm']          = bool(self.setting_dx_alarm.get())
        guiCfg['gui_cfg_noty_bell']         = bool(self.setting_noty_bell.get())
        guiCfg['gui_cfg_sprech']            = bool(self.setting_sprech.get())
        guiCfg['gui_cfg_mon_encoding']      = str(self.setting_mon_encoding.get())
        guiCfg['gui_cfg_mon_scroll']        = bool(self.mon_scroll_var.get())
        guiCfg['gui_cfg_mon_dec_aprs']      = bool(self.mon_dec_aprs_var.get())
        guiCfg['gui_cfg_mon_dec_nr']        = bool(self.mon_dec_nr_var.get())
        guiCfg['gui_cfg_mon_dec_hex']       = bool(self.mon_dec_hex_var.get())
        guiCfg['gui_cfg_mon_prp_dec']       = str(self.mon_prp_dec_var.get())
        guiCfg['gui_cfg_mon_dec_distance']  = bool(self.mon_dec_dist_var.get())
        guiCfg['gui_cfg_mon_ports_off']     = [p for p, var in self.mon_port_on_vars.items() if not var.get()]
        guiCfg['gui_cfg_mon_filter']        = self.mon_filter.to_config()
        if hasattr(self, 'view_mode'):
            self.view_mode.save(guiCfg)     # G6: gui_cfg_fullscreen, gui_cfg_menubar
        try:
            guiCfg['gui_cfg_rtab_index'] = int(self.tabbed_sideFrame.get_tab_index()), int(self.tabbed_sideFrame2.get_tab_index())
        except (ValueError, tk.TclError):
            pass
        guiCfg['gui_parm_channel_index']    = int(self.channel_index)
        guiCfg['gui_parm_text_size']        = int(self.text_size)
        guiCfg['gui_parm_connect_history']  = dict(self.connect_history)
        # guiCfg['gui_cfg_locator'] = str(self.own_loc)
        # guiCfg['gui_cfg_qth'] = str(self.own_qth)
        POPT_CFG.save_guiPARM_main(guiCfg)

    def save_all_data(self):
        self.monFrame.sysMsg_to_monitor_task('Autosave')
        #self.Pacman.save_path_data()
        self._save_GUIvars()
        self._save_pw_pos()
        self.guiChannels.save_Channel_Vars()
        #self._popt_handler.save_popt_data()

    def add_save_all_data_task(self):
        if self._quit:
            return
        self._GuiTasker.add_tasker_q(self.save_all_data, None, False)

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
        self._popt_handler.port_manager.rx_echo_on = bool(self.setting_rx_echo.get())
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
        self.setting_dx_alarm.set(guiCfg.get('gui_cfg_dx_alarm', True))
        self.setting_noty_bell.set(guiCfg.get('gui_cfg_noty_bell', False))
        self.setting_mon_encoding.set(guiCfg.get('gui_cfg_mon_encoding', 'Auto'))
        self.mon_scroll_var.set(guiCfg.get('gui_cfg_mon_scroll', True))
        self.mon_dec_hex_var.set(guiCfg.get('gui_cfg_mon_dec_hex', False))
        self.mon_prp_dec_var.set(guiCfg.get('gui_cfg_mon_prp_dec', 'short'))
        self.mon_dec_nr_var.set(guiCfg.get('gui_cfg_mon_dec_nr', True))
        self.mon_dec_dist_var.set(guiCfg.get('gui_cfg_mon_dec_distance', True))
        self.mon_dec_aprs_var.set(guiCfg.get('gui_cfg_mon_dec_aprs', True))
        # G4: monitor port on/off and filter (stored since G4; before: all ports on after a restart)
        for port_id in normalize_ports_off(guiCfg.get('gui_cfg_mon_ports_off', []), self.mon_port_on_vars):
            self.mon_port_on_vars[port_id].set(False)
        self.mon_filter = MonitorFilter(guiCfg.get('gui_cfg_mon_filter', {}))
        if hasattr(self, 'view_mode'):
            self.view_mode.load(guiCfg)     # G6
        self.load_mon_colors(guiCfg)        # G6b (written by the settings window, not by _save_GUIvars)
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if hasattr(side, 'update_mon_filter_info'):
                side.update_mon_filter_info()
        # OWN Loc and QTH
        #self.own_loc = guiCfg.get('gui_cfg_locator', '')
        #self.own_qth = guiCfg.get('gui_cfg_qth', '')
        """ Tab Index / Side Frame Tabs """
        tab1_index, tab2_index = guiCfg.get('gui_cfg_rtab_index', (None, None))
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
                if ratio is not None:
                    self._mon_pw.sashpos(0, int(ratio * mon_h))
                else:
                    old = guiCfg.get('gui_parm_mon_pw_pos', 200)
                    old_h = guiCfg.get('gui_parm_main_height', max(mon_h, 850))
                    self._mon_pw.sashpos(0, int(old * mon_h / old_h) if old_h > 0 else 200)

    def _save_pw_pos(self):
        guiCfg = POPT_CFG.load_guiPARM_main()
        main_w = self.main_win.winfo_width()
        main_h = self.main_win.winfo_height()

        if main_w > 0:
            guiCfg['gui_parm_main_pan_ratio'] = self._main_pw.sashpos(0) / main_w

        side_h = self._side_pw.winfo_height()
        if side_h > 0:
            guiCfg['gui_parm_side_pan_ratio'] = self._side_pw.sashpos(0) / side_h

        if not self._mon_mode:
            pw_h = self._pw.winfo_height()
            if pw_h > 0:
                text_ratios = []
                for pan_id in range(2):
                    text_ratios.append(self._pw.sashpos(pan_id) / pw_h)
                guiCfg['gui_parm_text_pan_ratio'] = tuple(text_ratios)

        guiCfg['gui_parm_main_height'] = main_h
        guiCfg['gui_parm_main_width']  = main_w

        if hasattr(self._mon_pw, 'sashpos'):
            mon_h = self._mon_pw.winfo_height()
            if mon_h > 0:
                guiCfg['gui_parm_mon_pw_ratio'] = self._mon_pw.sashpos(0) / mon_h
            guiCfg['gui_parm_mon_pw_pos'] = int(self._mon_pw.sashpos(0))

        POPT_CFG.save_guiPARM_main(guiCfg)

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

        self._mon_pw.add(self.monFrame, weight=1)
        self._mon_pw.add(self.mon_tree_frame, weight=0)

        self.mon_txt         = self.monFrame.get_mon_txt()

    # Text Tags
    def set_text_tags(self):
        self.qso_frame.set_tags()
        self.monFrame.set_tags()
        self._pre_txt_frame.set_tags()

    # END Init Stuff
    ######################################################################
    ######################################################################
    # Sound TODO !!!
    def _kanal_switch(self):
        """ Triggered on CH BTN Click """
        #threading.Thread(target=self._kanal_switch_sprech_th).start()
        self._kanal_switch_sprech_th()

    def _kanal_switch_sprech_th(self):
        conn = self.get_conn(self.channel_index)
        ch_vars = self.get_ch_var(ch_index=self.channel_index)
        if conn is not None:
            if ch_vars.t2speech \
                    and ch_vars.t2speech_buf:
                # to_speech = 'Kanal {} .'.format(self.channel_index)
                # to_speech += '{} .'.format(conn.to_call_str)
                to_speech = str(ch_vars.t2speech_buf)
                if SOUND.sprech(to_speech):
                    ch_vars.t2speech_buf = ''

            else:
                ch_vars.t2speech_buf = ''
                SOUND.sprech('{} {} . {} .'.format(self._getTabStr('channel'),
                                                   self.channel_index,
                                                   conn.to_call_str), wait=False)

        else:
            if not ch_vars.t2speech:
                ch_vars.t2speech_buf = ''
                SOUND.sprech('{} {} .'.format(self._getTabStr('channel'), self.channel_index), wait=False)
            elif ch_vars.t2speech_buf:
                if SOUND.sprech(ch_vars.t2speech_buf):
                    ch_vars.t2speech_buf = ''
                else:
                    SOUND.sprech('{} {} .'.format(self._getTabStr('channel'), self.channel_index), wait=False)
            else:
                SOUND.sprech('{} {} .'.format(self._getTabStr('channel'), self.channel_index), wait=False)

    def check_sprech_ch_buf(self):
        conn = self.get_conn(self.channel_index)
        ch_vars = self.get_ch_var(ch_index=self.channel_index)
        if conn is not None:
            if ch_vars.t2speech and ch_vars.t2speech_buf:
                to_speech = str(ch_vars.t2speech_buf)
                if SOUND.master_sprech_on and SOUND.master_sound_on:
                    if SOUND.sprech(to_speech):
                        ch_vars.t2speech_buf = ''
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
                            SOUND.rx_beep_sound()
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
        bg      = self._get_colorMap()[1]
        ch_vars.new_data_tr = False
        ch_vars.rx_beep_tr  = False

        # self.main_class: gui.guiMainNew.TkMainWin
        if ch_vars.rx_beep_opt and self.channel_index:
            self.AX25StatusBar.rx_beep_var.set(1)
            self.AX25StatusBar.rx_beep_box.configure(bg='green')
        else:
            self.AX25StatusBar.rx_beep_var.set(0)
            self.AX25StatusBar.rx_beep_box.configure(bg=bg)

        if ch_vars.timestamp_opt and self.channel_index:
            self.AX25StatusBar.ts_box_var.set(True)
            #self._ts_box_box.configure(bg='green')
        else:
            self.AX25StatusBar.ts_box_var.set(False)
            #self._ts_box_box.configure(bg=bg)

    def sysMsg_to_qso(self, data: str, ch_index):
        self._GuiTasker.add_tasker_q(self.qso_frame.sysMsg_to_qso_task, (data, ch_index))

    def see_end_qso_win(self):
        self.qso_frame.see_end_qso_win()
    # END QSO WIN
    ###############################################################

    ###############################################################
    # Monitor WIN
    def sysMsg_to_monitor(self, var: str):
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
        # Update Remote Mon GUI if open
        if hasattr(self.toplevel_manager.prp_remote_win, 'prp_connection_init'):
            self.toplevel_manager.prp_remote_win.prp_connection_init(uid)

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
        if hasattr(self, 'mon_tree_frame'):
            self.mon_tree_frame.rebuild()
        for side in (getattr(self, 'tabbed_sideFrame', None), getattr(self, 'tabbed_sideFrame2', None)):
            if hasattr(side, 'update_mon_filter_info'):
                side.update_mon_filter_info()

    def load_mon_colors(self, gui_cfg=None):
        """G6b: monitor colours by category from gui_main_parm; call again after the settings changed them."""
        if gui_cfg is None:
            gui_cfg = POPT_CFG.load_guiPARM_main()
        self.mon_colors = MonitorColors(gui_cfg.get(MON_COLORS_CFG_KEY, {}),
                                        pms_calls=(POPT_CFG.get_BBS_cfg().get('user', ''),))
        if hasattr(self, 'monFrame'):
            self.monFrame.set_category_tags()

    def get_remote_monitor_pack_buffer(self):
        return self._remote_mon_pack_buff.as_dict()

    #######################################################################
    #######################################################################
    # DISCO
    def disco_conn(self):
        conn = self.get_conn(self.channel_index)
        if conn is not None:
            conn.conn_disco()

    def disco_all(self):
        if messagebox.askokcancel(title=self._getTabStr('disconnect_all'),
                                  message=self._getTabStr('disconnect_all_ask'),
                                  parent=self.main_win):
            self._popt_handler.connection_manager.disco_all_Conn()

    # DISCO ENDE
    def kaffee(self):
        self.monFrame.sysMsg_to_monitor_task('Hinweis: Hier gibt es nur Muckefuck !')
        SOUND.sprech('Gluck gluck gluck blubber blubber')
        #self.open_RoutingTab_win()

    def do_priv(self, event=None):
        conn = self.get_conn()
        if conn is not None:
            if conn.user_db_ent:
                if conn.user_db_ent.sys_pw:
                    conn.cli.start_baycom_login()
                else:
                    self.toplevel_manager.open_settings_window('priv_win')

    #######################################################################
    #######################################################################
    # SEND TEXT
    def snd_text(self, event=None):
        self._pre_txt_frame.snd_text()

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
        self._GuiTasker.add_tasker_q(self.conn_btn_update_task)

    def conn_btn_update_task(self):
        conn = self.get_conn(self.channel_index)
        if conn:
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
                self._pw.remove(self._TXT_upper_frame)

            elif txtWin_pos_cfg == (1, 2, 0):
                self._pw.remove(self._TXT_lower_frame)
            else:
                self._pw.remove(self._TXT_mid_frame)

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
        old_ch_vars = self.get_ch_var(ch_index=int(self.channel_index))
        old_ch_vars.input_win       = self.inp_txt.get('1.0', tk.END)
        old_ch_vars.input_win_tags  = get_all_tags(self.inp_txt)
        self.qso_frame.sync_output_win(old_ch_vars)
        old_ch_vars.output_win_tags = get_all_tags(self.qso_txt)
        old_ch_vars.input_win_cursor_index = self.inp_txt.index(tk.INSERT)
        self.channel_index = int(ind)
        self.update_qso_Vars()
        self.ch_status_update()
        self.conn_btn_update()
        self._reset_noty_bell()
        self.Pacman.update_plot_f_ch(self.channel_index)
        self._kanal_switch()  # Sprech

    # =====================================
    def ch_status_update(self):
        """ Triggerd when Connection Status has changed (Conn-accept, -end, -resset)"""
        self._GuiTasker.add_tasker_q(self.ch_status_update_task)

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
        conn = self.get_conn()
        if conn:
            if conn.ft_obj:
                ft_obj = conn.ft_obj
                percentage_completion, data_len, data_sendet, time_spend, time_remaining, baud_rate = ft_obj.get_ft_infos()
                prog_val = percentage_completion
                prog_var = f"{percentage_completion} %"
                data_len = get_kb_str_fm_bytes(data_len)
                data_sendet = get_kb_str_fm_bytes(data_sendet)
                size_var = f'Size: {data_sendet} / {data_len}'
                t_spend = conv_timestamp_delta(time_spend)
                t_remaining = conv_timestamp_delta(time_remaining)
                dur_var = f'Time: {t_spend} / {t_remaining}'
                bps_var = f"BPS: {format_number(baud_rate)}"
                if ft_obj.param_wait:
                    n_tx = ft_obj.last_tx - time.time()
                    next_tx = f'TX in: {max(round(n_tx), 0)} s'

        if self.ft_duration_var.get() != dur_var:
            self.tabbed_sideFrame.ft_progress['value'] = prog_val
            self.tabbed_sideFrame2.ft_progress['value'] = prog_val
            self.ft_progress_var.set(prog_var)
            self.ft_size_var.set(size_var)
            self.ft_duration_var.set(dur_var)
            self.ft_bps_var.set(bps_var)
            self.ft_next_tx_var.set(next_tx)

    #########################################
    def set_tracer(self, state=None):
        ais_obj = self._popt_handler.get_aprs_ais()
        if ais_obj is not None:
            ais_obj.set_be_tracer_active(bool(self.setting_tracer.get()))
        else:
            self.setting_tracer.set(False)
        self.set_auto_tracer()
        # FIXME
        # self.tabbed_sideFrame.set_auto_tracer_state()
        # self.tabbed_sideFrame.set_auto_tracer_state()
        # self.set_tracer_icon()

    def get_tracer(self):
        ais_obj = self._popt_handler.get_aprs_ais()
        if ais_obj is not None:
            return bool(ais_obj.get_be_tracer_active)
        return False

    def set_tracer_fm_aprs(self):
        ais_obj = self._popt_handler.get_aprs_ais()
        if ais_obj is not None:
            self.setting_tracer.set(ais_obj.get_be_tracer_active)
        else:
            self.setting_tracer.set(False)
        self.tabbed_sideFrame.set_auto_tracer_state()
        self.tabbed_sideFrame2.set_auto_tracer_state()

    def set_auto_tracer(self, event=None):
        ais_obj = self._popt_handler.get_aprs_ais()
        set_to = False
        if ais_obj is not None:
            self.set_tracer_fm_aprs()
            if self.setting_tracer.get():
                set_to = False
            else:
                set_to = bool(self.setting_auto_tracer.get())
            ais_obj.tracer_auto_tracer_set(set_to)
        self.setting_auto_tracer.set(set_to)
        self.tabbed_sideFrame.set_auto_tracer_state()
        self.tabbed_sideFrame2.set_auto_tracer_state()
        # self.set_tracer_icon()

    def set_auto_tracer_duration(self, dur):
        ais_obj = self._popt_handler.get_aprs_ais()
        if ais_obj is not None:
            if type(dur) is int:
                ais_obj.tracer_auto_tracer_duration_set(dur)
                self.set_auto_tracer()

    ########
    def set_dx_alarm(self, event=None):
        dx_alarm = bool(self.setting_dx_alarm.get())
        if not dx_alarm:
            self.setting_auto_tracer.set(False)
        self.set_auto_tracer()
        if self.Alarm_Frame:
            self.Alarm_Frame.set_dxAlarm_active(dx_alarm)

    def get_dx_alarm(self):
        return bool(self.setting_dx_alarm.get())

    ######################################################################
    # Alarm/Icon Frame
    def set_aprsMail_alarm(self):
        if self.toplevel_manager.aprs_pn_msg_win:
            self._GuiTasker.add_tasker_q(self.reset_aprsMail_alarm_task)
        else:
            self._GuiTasker.add_tasker_q(self.set_aprsMail_alarm_task)

    def set_aprsMail_alarm_task(self):
        self.Alarm_Frame.set_aprsMail_alarm(True)
        SOUND.new_aprs_mail_sound()

    def reset_aprsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_aprsMail_alarm_task)

    def reset_aprsMail_alarm_task(self):
        self.Alarm_Frame.set_aprsMail_alarm(False)

    def dx_alarm(self):
        self._GuiTasker.add_tasker_q(self.dx_alarm_task)

    def dx_alarm_task(self):
        """ Alarm when new User in MH List """
        if self.setting_dx_alarm.get():
            self.Alarm_Frame.set_dxAlarm(True)

    def tracer_alarm(self):
        self._GuiTasker.add_tasker_q(self.tracer_alarm_task)

    def tracer_alarm_task(self):
        """ Tracer Alarm """
        self._tracer_alarm = True
        self.Alarm_Frame.set_tracerAlarm(True)

    def reset_tracer_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_tracer_alarm_task)

    def reset_tracer_alarm_task(self):
        """ Tracer Alarm """
        if self._tracer_alarm:
            self.Alarm_Frame.set_tracerAlarm(False)
            self._tracer_alarm = False

    def reset_dx_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_dx_alarm_task)

    def reset_dx_alarm_task(self):
        dx_alarm = bool(self.setting_dx_alarm.get())
        self.Alarm_Frame.set_dxAlarm_active(dx_alarm)
        self.tabbed_sideFrame.reset_dx_alarm()
        self.tabbed_sideFrame2.reset_dx_alarm()

    def pmsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.pmsMail_alarm_task)

    def pmsMail_alarm_task(self):
        if self.toplevel_manager.MSG_Center_win:
            return
        self.Alarm_Frame.set_pmsMailAlarm(True)
        SOUND.new_bbs_mail_sound()

    def reset_pmsMail_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_pmsMail_alarm_task)

    def reset_pmsMail_alarm_task(self):
        self.Alarm_Frame.set_pmsMailAlarm(False)

    def pmsFwd_alarm(self):
        self._GuiTasker.add_tasker_q(self.pmsFwd_alarm_task)

    def pmsFwd_alarm_task(self):
        self.Alarm_Frame.set_pms_fwd_alarm(True)

    def reset_pmsFwd_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_pmsFwd_alarm_task)

    def reset_pmsFwd_alarm_task(self):
        self.Alarm_Frame.set_pms_fwd_alarm(False)
        if self.toplevel_manager.MSG_Center_win:
            self.toplevel_manager.MSG_Center_win.tree_update_task()

    def set_diesel(self):
        self._GuiTasker.add_tasker_q(self.set_diesel_task)

    def set_diesel_task(self):
        self.Alarm_Frame.set_diesel(True)
        self._init_state = 0

    def reset_diesel(self):
        self._GuiTasker.add_tasker_q(self.reset_diesel_task)

    def reset_diesel_task(self):
        self.Alarm_Frame.set_diesel(False)

    def set_rxEcho_icon(self, alarm_set=True):
        self._GuiTasker.add_tasker_q(self.set_rxEcho_icon_task, alarm_set)

    def set_rxEcho_icon_task(self, alarm_set=True):
        self.Alarm_Frame.set_rxEcho_icon(alarm_set=alarm_set)

    def set_Beacon_icon(self, alarm_set=True):
        self._GuiTasker.add_tasker_q(self.set_Beacon_icon_task, alarm_set)

    def set_Beacon_icon_task(self, alarm_set=True):
        self.Alarm_Frame.set_beacon_icon(alarm_set=alarm_set)

    def set_port_block_warning(self):
        self._GuiTasker.add_tasker_q(self.set_port_block_warning_task)

    def set_port_block_warning_task(self):
        self.Alarm_Frame.set_PortBlocking_warning()

    def _reset_noty_bell(self):
        conn = self.get_conn(self.channel_index)
        if not conn:
            return
        if conn.noty_bell:
            conn.noty_bell = False
            self._popt_handler.api.reset_noty_bell_PH()

    def reset_noty_bell_alarm(self):
        self._GuiTasker.add_tasker_q(self.reset_noty_bell_alarm_task)

    def reset_noty_bell_alarm_task(self):
        self.Alarm_Frame.set_Bell_alarm(False)
        self.Alarm_Frame.set_Bell_active(self.setting_noty_bell.get())

    def set_noty_bell(self, ch_id, msg=''):
        self._GuiTasker.add_tasker_q(self.set_noty_bell_task, (ch_id, msg))

    def set_noty_bell_task(self, arg: tuple):
        ch_id, msg = arg
        conn = self.get_conn(ch_id)
        if not conn:
            return
        self.Alarm_Frame.set_Bell_alarm()

        if self.setting_noty_bell.get():
            if self.setting_sound.get():
                SOUND.bell_sound()
            # Tk is not thread-safe: the dialog used to run in its own thread. As its own
            # after() callback it does not block the GUI tasker either: the modal dialog
            # runs a nested event loop in which the tasker keeps being scheduled.
            self.main_win.after(0, self._noty_bell, ch_id, msg)

    def _noty_bell(self, ch_id, msg=''):
        if self._quit:
            return
        conn = self.get_conn(ch_id)
        if not conn:
            return
        if not msg:
            msg = f"{conn.to_call_str} {self._getTabStr('cmd_bell_gui_msg')}"
        if messagebox.askokcancel(f"Bell {self._getTabStr('channel')} {ch_id}",
                                  msg, parent=self.main_win):
            if not self._quit:
                self.switch_channel(ch_id)

    def set_noty_bell_active(self):
        self._GuiTasker.add_tasker_q(self.set_noty_bell_active_task)

    def set_noty_bell_active_task(self):
        self.Alarm_Frame.set_Bell_active(self.setting_noty_bell.get())

    #####################################
    def chk_master_sprech_on(self):
        if self.setting_sprech.get():
            SOUND.master_sprech_on = True
            self.tabbed_sideFrame.t2speech.configure(state='normal')
            self.tabbed_sideFrame2.t2speech.configure(state='normal')
        else:
            SOUND.master_sprech_on = False
            self.tabbed_sideFrame.t2speech.configure(state='disabled')
            self.tabbed_sideFrame2.t2speech.configure(state='disabled')
        self.guiChannels.set_var_to_all_ch_param()

    #####################################
    def set_port_blocking(self, state=0):
        if hasattr(self._popt_handler, 'port_manager'):
            if hasattr(self._popt_handler.port_manager, 'block_all_ports'):
                self._popt_handler.port_manager.block_all_ports(state)

    # =====================================
    def get_conn(self, con_ind: int = 0):
        # TODO Call just if necessary
        # TODO current Chanel.connection to var, prevent unnecessary calls
        if not con_ind:
            con_ind = int(self.channel_index)
        all_conn = self._popt_handler.get_all_connections()
        if con_ind in all_conn.keys():
            return all_conn[con_ind]
        return None

    # Channel Vars
    def get_ch_var(self, ch_index=0):
        return self.guiChannels.get_ch_var(ch_index=ch_index)

    # =====================================
    def get_PH_mainGUI(self):
        return self._popt_handler

    def get_AIS_mainGUI(self):
        if hasattr(self._popt_handler, 'get_aprs_ais'):
            return self._popt_handler.get_aprs_ais()
        logger.error("AttributeError: hasattr(self._port_handler, 'get_aprs_ais')")
        raise AttributeError

    def get_ais_mon_gui(self):
        return self.toplevel_manager.aprs_mon_win

    def get_MH(self):
        return self._mh

