import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import lob_gen, get_strTab
from gui.settings.settings_nav import NavNotebook
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS import APRSaisSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import APRSbeaconSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Digi import APRSdigiSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_IGate import APRSigateSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Monitor import APRSmonitorSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Msg import APRSmsgSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Server import APRSserverSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store import APRSstoreSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Tracer import APRStracerSettings


class APRSSettingsMain(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        win_width       = 800
        win_height      = 690
        self._root_win  = root_win
        self.style      = root_win.style
        self.style_name = root_win.style_name
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.main_win.winfo_x()}+"
                      f"{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        # self.attributes("-topmost", True)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self._root_win.toplevel_manager.settings_win = self
        ###############################################################
        self._lang         = POPT_CFG.get_guiCFG_language()
        self._getTabStr    = lambda str_k: get_strTab(str_k, self._lang)
        self.icon_win      = None
        self.title("APRS-" + self._getTabStr('settings'))
        ###############################################################
        self._ais_cfg: dict     = POPT_CFG.get_CFG_aprs_ais()
        ###############################################################
        self._win_tab   = {
            'aprs_server'         : APRSaisSettings,
            'beacon_settings'     : APRSbeaconSettings,
            'igate_settings'      : APRSigateSettings,
            'aprs_digi_settings'  : APRSdigiSettings,
            'aprs_tracer_settings': APRStracerSettings,
            'aprs_msg_settings'   : APRSmsgSettings,          # gap audit R42 U6: message path, bulletins
            'aprs_store_settings' : APRSstoreSettings,        # gap audit R43: repeats, retention, tracer limits
            'aprs_monitor_settings': APRSmonitorSettings,      # PRIO 37 T4: telemetry limits
            'aprs_srv_settings'   : APRSserverSettings,       # PRIO 74: built-in APRS server
        }
        ###############################################################
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        ###########################################
        # Nix Tree
        # KOORDINATION>GUI-120 (user 22.12.): the left column of the settings window instead of side tabs
        self._tabControl = NavNotebook(main_f)
        # self._tabControl.bind('<<NotebookTabChanged>>', self._tab_change)
        self._tabControl.pack(expand=True, fill='both', padx=10, pady=10)
        ###########################################
        # Tab Vars
        self._tab_list = {}
        for strTab_name, frame in self._win_tab.items():
            tab = frame(self._tabControl.area, self)
            self._tab_list[strTab_name] = tab
            port_lable_text = self._getTabStr(strTab_name)
            self._tabControl.add(tab, text=port_lable_text)

        ###########################################
        # BTN
        btn_frame = ttk.Frame(main_f, height=50)
        btn_frame.pack(expand=False, fill='x', padx=10, pady=10)
        ok_btn = ttk.Button(btn_frame, text=self._getTabStr('OK'), command=self._ok_btn)
        ok_btn.pack(side='left')


        save_btn = ttk.Button(btn_frame, text=self._getTabStr('save'), command=self._save_btn)
        save_btn.pack(side='left')

        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        abort_btn.pack(side='right', anchor='e')

    ################################################

    ################################################
    @property
    def popt_handler(self):
        return self._root_win.get_PH_mainGUI()

    @property
    def popt_main_gui(self):
        return self._root_win

    ################################################
    def _save_cfg(self):
        try:
            ais = self._root_win.get_AIS_mainGUI()
            ais.save_conf_to_file()

        except Exception as ex:
            logger.error(ex)
            return

        reinit = False
        self._ais_cfg = POPT_CFG.get_CFG_aprs_ais()
        for strTab_name, tab in self._tab_list.items():
            if not (hasattr(tab, 'save_config')):
                continue
            if tab.save_config():
                reinit = True
                self._root_win.sysMsg_to_monitor(
                    self._getTabStr('setting_saved').format(self._getTabStr(strTab_name))
                )
        if  POPT_CFG.get_CFG_aprs_ais() != self._ais_cfg:
            POPT_CFG.set_CFG_aprs_ais(self._ais_cfg)
            POPT_CFG.request_save()     # background writer, the GUI does not wait for the disk (R28 S1)

        if reinit:
            try:
                ais = self._root_win.get_AIS_mainGUI()
                ais.reinit()
            except Exception as ex:
                logger.error(ex)

    """
    def del_beacon_cfg(self, cfg_key: str):
        if cfg_key in self._ais_cfg['aprs_beacons'].keys():
            #self._ais_cfg['aprs_beacons'][cfg_key] = None
            del self._ais_cfg['aprs_beacons'][cfg_key]
            #self._reinit_beacon_tabs()
    """

    def show_tab(self, key: str) -> bool:
        """ bring a tab to the front (PRIO 69 S4d: planner window 'Settings...'), like SettingsMain.show_tab """
        tab = self._tab_list.get(key)
        if tab is None:
            return False
        self._tabControl.select(tab)
        return True

    def set_beacon_cfg(self, cfg: dict):
        if 'NOCALL' in cfg:
            del cfg['NOCALL']
        self._ais_cfg['aprs_beacons'] = dict(cfg)

    ################################################
    def _ok_btn(self):
        self._root_win.sysMsg_to_monitor(self._getTabStr('hin1'))
        self._root_win.sysMsg_to_monitor(lob_gen(self._lang))
        self.destroy_win()

    def _save_btn(self):
        self._save_cfg()
        self._root_win.sysMsg_to_monitor(lob_gen(self._lang))

    def _abort_btn(self):
        self._root_win.sysMsg_to_monitor(self._getTabStr('hin2'))
        self.destroy_win()

    """
    def update_tabs(self):
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'update_win'):
                tab.update_win()
    """

    def get_aprs_cfg(self):
        return self._ais_cfg

    def destroy_win(self):
        if hasattr(self.icon_win, 'destroy_win'):
            self.icon_win.destroy_win()
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()
        self._root_win.toplevel_manager.settings_win = None
        self.destroy()

