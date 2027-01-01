import copy
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import lob_gen, get_strTab
from gui.aprs import aprs_ui
from gui.aprs.aprs_cfg_same import same_cfg
from gui.settings.settings_nav import NavNotebook
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS import APRSaisSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon import APRSbeaconSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Digi import APRSdigiSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_IGate import APRSigateSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Monitor import APRSmonitorSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Msg import APRSmsgSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_BlnTx import APRSblnTxSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Server import APRSserverSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store import APRSstoreSettings
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Tracer import APRStracerSettings


# pages that are listed but locked, with the key of their tip (user 29.12.: the server follows with the uplink)
LOCKED_TABS = {'aprs_srv_settings': 'aprs_srv_locked_tip'}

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
        self._title_text   = "APRS-" + self._getTabStr('settings')
        self.title(self._title_text)
        ###############################################################
        # Fern-GUI S2 order 5: a copy of the mirror's aprs_ais; the tabs change it, 'Save' sends the changed keys
        self._ais_base: dict    = copy.deepcopy(aprs_ui.cfg(self).get_CFG_aprs_ais())
        self._ais_cfg: dict     = copy.deepcopy(self._ais_base)
        self._areas_out: dict   = {}        # aprs_digi / aprs_igate / aprs_srv the tabs replace (set_area_cfg)
        ###############################################################
        self._win_tab   = {
            'aprs_server'         : APRSaisSettings,
            'beacon_settings'     : APRSbeaconSettings,
            'igate_settings'      : APRSigateSettings,
            'aprs_digi_settings'  : APRSdigiSettings,
            'aprs_tracer_settings': APRStracerSettings,
            'aprs_msg_settings'   : APRSmsgSettings,          # gap audit R42 U6: message path, bulletins
            'aprs_bln_tx_settings': APRSblnTxSettings,        # N128: own bulletins (send)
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
        self._lock_tabs()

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
    def popt_main_gui(self):
        return self._root_win

    ################################################
    def _save_cfg(self):
        """ GCV-45 siblings: True saved (or nothing to save), None sent - the answer praises or says the refusal
        (_saved), False not sent (said in a dialog).
        The tabs put their values into the aprs_ais copy (get_aprs_cfg) or a whole area (set_area_cfg);
        the command aprs.settings_save does in the core what this did here before, in the same order: the
        station's runtime state into the config, the changed keys over it, the areas, the limits at once and
        with reinit the station's restart (ax25aprs/aprs_ui_port.py) """
        reinit = False
        self._areas_out = {}
        for strTab_name, tab in self._tab_list.items():
            if strTab_name in LOCKED_TABS or not (hasattr(tab, 'save_config')):
                continue
            if tab.save_config():
                reinit = True
                self._root_win.sysMsg_to_monitor(
                    self._getTabStr('setting_saved').format(self._getTabStr(strTab_name))
                )
        changed = {k: v for k, v in self._ais_cfg.items()
                   if k not in self._ais_base or not same_cfg({k: self._ais_base[k]}, {k: v})}
        if not changed and not self._areas_out and not reinit:
            self._saved(True)                   # GCV-8: nothing changed - nothing written, the station keeps running
            return True
        reinit = True                           # a real change restarts as every 'Save' did before GCV-8
        job, why = aprs_ui.call_then_try(self, 'aprs.settings_save', self._saved, ais=copy.deepcopy(changed),
                                         areas=copy.deepcopy(self._areas_out), reinit=reinit)
        if job:
            self._ais_base = copy.deepcopy(self._ais_cfg)
            return None
        why = why or 'no connection to the core'
        logger.error(f'APRS settings: not saved ({why})')
        self._not_saved(why)
        return False

    def _saved(self, ok: bool, error: str = ''):
        """ job_done of aprs.settings_save: the praise only now, a refusal in a dialog (GCV-45 siblings: before,
        the praise came at the click, whatever the core answered); tabs that show a state read it again """
        if not ok:
            logger.error(f'APRS settings: not saved: {error}')
            self._not_saved(error)
        else:
            self._root_win.sysMsg_to_monitor(lob_gen(self._lang))
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        for tab in self._tab_list.values():
            after = getattr(tab, 'after_save', None)
            if callable(after):
                after(ok)

    def _not_saved(self, why):
        """ GCV-45 siblings: nothing was saved - a dialog (over the window, or the main window after OK) and the
        monitor line, never the praise """
        text = self._getTabStr('cfg_save_not_saved').format(win=self._title_text, why=str(why or '-')[:200])
        self._root_win.sysMsg_to_monitor(text)
        try:
            parent = self if self.winfo_exists() else self._root_win.main_win
        except tk.TclError:
            parent = self._root_win.main_win
        try:
            messagebox.showwarning(self._title_text, text, parent=parent)
        except tk.TclError:
            pass            # no window left to show it on: the monitor line says it

    def set_area_cfg(self, area: str, value: dict):
        """ a tab replaces a whole area (aprs_digi, aprs_igate, aprs_srv) with the next 'Save' """
        self._areas_out[area] = copy.deepcopy(value)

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
        if tab is None or key in LOCKED_TABS:       # a locked page is not shown (R82)
            return False
        self._tabControl.select(tab)
        return True

    def set_beacon_cfg(self, cfg: dict):
        if 'NOCALL' in cfg:
            del cfg['NOCALL']
        self._ais_cfg['aprs_beacons'] = dict(cfg)

    ################################################
    def _ok_btn(self):
        """ OK = save and close (N162, user decision 25.12. via coordination); aprs.settings_save runs in the
        core, its job_done praises or says the refusal over the main window (GCV-45 siblings). Not sent at all:
        the window stays open (False) """
        if self._save_cfg() is False:
            return False
        self.destroy_win()
        return True

    def _save_btn(self):
        return self._save_cfg()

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

    def get_aprs_base(self) -> dict:
        """ the aprs_ais values as the core holds them (at the open, after each 'Save'); read only """
        return self._ais_base

    def _lock_tabs(self):
        """ user 29.12. (PRIO 199): the APRS server alone makes no sense before the APRS-IS uplink - its page
        stays listed but locked (grey, not selectable, not saved: the server config stays as it is), with a tip """
        from gui.ft.ft_rowtip import RowTip
        tips = {}
        for name in LOCKED_TABS:
            tab = self._tab_list.get(name)
            if tab is None:
                continue
            self._tabControl.tab(tab, state='disabled')
            tips[str(tab)] = self._getTabStr(LOCKED_TABS[name])
        if tips:
            RowTip(self._tabControl.nav, lambda row: tips.get(str(row), ''))

    def destroy_win(self):
        if hasattr(self.icon_win, 'destroy_win'):
            self.icon_win.destroy_win()
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()
        self._root_win.toplevel_manager.settings_win = None
        self.destroy()

