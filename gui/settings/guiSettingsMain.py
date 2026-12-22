"""
FIXME:
    - Keine sysMSG für änderung d Station-Settings.(Nur neue/gelöschte o geänderte Calls werden returned)
    - Keine sysMSG für änderung d Port-Settings.(Nur neue o gelöschte Ports werden returned)
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.one_wire_fnc import is_1wire_device
from fnc.str_fnc import get_strTab, lob_gen
from gui.settings.cfg_transfer.tab import ConfigTransferTab
from gui.settings.gui1WireSettings import OneWireSettings
from gui.settings.guiBeaconSettings import BeaconSettings
from gui.settings.guiConverseSettings import ConverseSettings
from gui.settings.guiDigiSettings import DIGI_SettingsWin
from gui.settings.guiFTextSettings import FTextSettings
from gui.settings.guiGPIO_Settings import GPIOSettings
from gui.settings.guiGeneralSettings import GeneralSettings
from gui.settings.guiMCastSettings import MulticastSettings
from gui.settings.guiPortSettings import PortSettingsWin
from gui.settings.guiPRPSettings import PRPSettings
from gui.settings.guiRxEchoSettings import RxEchoSettings
from gui.settings.guiMonColorSettings import MonColorSettings
from gui.settings.guiStationSettings import StationSettingsWin
from gui.settings.guiWebSettings import WebSettings
from gui.settings.guiNotifySettings import NotifySettings
from gui.settings.guiPrinterSettings import PrinterSettings
from gui.settings.guiFTSettings import FTSettings
from gui.gui_classes.guiCL_scrollframe import ScrollFrame



# pages without a ScrollFrame from the window (user 22.12.: inner tabs that fit; R33: they scrolled themselves)
OWN_SCROLL = ('general_settings', 'port')


class _HostNotebook(ttk.Notebook):
    """Notebook whose pages may sit in a ScrollFrame host (user report: lower fields of the settings out of
    reach on 1536x810, no scroll bar). select/index/tab/forget accept the page itself as well as its host,
    so code that knows only the page (tab lists, smoke) keeps working."""

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self._hosts = {}

    def add_page(self, name: str, page_cls, owner, text: str):
        if name in OWN_SCROLL:
            page = page_cls(self, owner)
            self.add(page, text=text)
            return page
        host = ScrollFrame(self)
        host.inner.columnconfigure(0, weight=1)
        host.inner.rowconfigure(0, weight=1)
        page = page_cls(host.inner, owner)
        page.grid(row=0, column=0, sticky='nsew')
        self._hosts[str(page)] = host
        self.add(host, text=text)
        return page

    def host_of(self, tab_id):
        if tab_id is None:
            return None
        return self._hosts.get(str(tab_id), tab_id)

    def select(self, tab_id=None):
        return super().select(self.host_of(tab_id))

    def index(self, tab_id):
        return super().index(self.host_of(tab_id))

    def tab(self, tab_id, option=None, **kw):
        return super().tab(self.host_of(tab_id), option, **kw)

    def forget(self, tab_id):
        host = self.host_of(tab_id)
        super().forget(host)
        if host is not tab_id and host is not None:
            self._hosts.pop(str(tab_id), None)
            host.destroy()

class SettingsMain(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        win_width = 1200
        win_height = 660
        self._popt_handler = root_win.get_PH_mainGUI()
        self.style      = root_win.style
        self.style_name = root_win.style_name
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.main_win.winfo_x()}+"
                      f"{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._abort_btn)    # closing the window = cancel (asks on changes)
        # self.attributes("-topmost", True)
        self.resizable(True, True)
        try:
            self.iconbitmap("favicon.ico")
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self._lang = POPT_CFG.get_guiCFG_language()
        self.title(get_strTab(str_key='settings', lang_index=self._lang))
        self._root_win = root_win
        self._root_win.toplevel_manager.settings_win = self
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ###############################################################
        self._win_tab = {
            'general_settings'  : GeneralSettings,
            'prp_settings'      : PRPSettings,
            'stat_settings'     : StationSettingsWin,
            'port'              : PortSettingsWin,
            'beacon_settings'   : BeaconSettings,
            'Digipeater'        : DIGI_SettingsWin,
            'F-Text'            : FTextSettings,
            'MCast'             : MulticastSettings,
            'RX-Echo'           : RxEchoSettings,
            'converse_settings' : ConverseSettings,    # DEV-Converse, host links (PRIO 9)
            'cfg_monc_tab'      : MonColorSettings,     # DEV-GUI G6b
            'web_settings'      : WebSettings,          # DEV-GUI, PRIO 21 (B-0155), local only
            'notify_settings'   : NotifySettings,       # DEV-Plan-Headless E5 (B-0304), local only
            'ft_settings'       : FTSettings,           # DEV-FileTransfer S6, local only
            'printer_settings'  : PrinterSettings,      # DEV-TNC R40 (dot matrix printer), local only
            'cfg_transfer_tab'  : ConfigTransferTab,
        }
        # 1-Wire
        if is_1wire_device():
            self._win_tab.update({
                '1-Wire'        : OneWireSettings
            })
        # GPIO
        if self.get_GPIOfmPH():
            self._win_tab.update({
                'GPIO'          : GPIOSettings
            })

        ###############################################################

        ###########################################
        # Nix Tree
        style = ttk.Style(self)
        style.configure('lefttab.TNotebook', tabposition='wn')
        self._tabControl = _HostNotebook(main_f, style='lefttab.TNotebook', height=580)
        # self._tabControl.bind('<<NotebookTabChanged>>', self._tab_change)
        self._tabControl.pack(expand=True, fill='both', padx=10, pady=10)     # R33: pages grow with the window
        # Tab Vars
        self._tab_list = {}
        for strTab_name, frame in self._win_tab.items():
            port_lable_text = f"{get_strTab(str_key=strTab_name, lang_index=self._lang).ljust(12)}"
            tab = self._tabControl.add_page(strTab_name, frame, self, port_lable_text)
            self._tab_list[strTab_name] = tab

        ###########################################
        # BTN
        btn_frame = ttk.Frame(main_f, height=50)
        btn_frame.pack(expand=False, fill=tk.X, padx=10, pady=10)
        ok_btn = ttk.Button(btn_frame, text=' OK ', command=self._ok_btn)
        ok_btn.pack(side=tk.LEFT)


        save_btn = ttk.Button(btn_frame, text=get_strTab(str_key='save', lang_index=self._lang), command=self._save_btn)
        save_btn.pack(side=tk.LEFT)

        abort_btn = ttk.Button(btn_frame, text=get_strTab(str_key='cancel', lang_index=self._lang), command=self._abort_btn)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)

    ################################################
    def reinit_tabs(self):
        """ Rebuild all tabs from POPT_CFG (after a config import, gui/settings/cfg_transfer). """
        self._reinit_tabs()

    def _reinit_tabs(self):
        try:
            ind = self._tabControl.index(self._tabControl.select())
        except tk.TclError:
            ind = None

        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()
            else:
                tab.destroy()
            host = self._tabControl.host_of(tab)
            if host is not tab:
                self._tabControl.forget(tab)      # its ScrollFrame host as well

        self._tab_list = {}
        for strTab_name, frame in self._win_tab.items():
            port_lable_text = f"{get_strTab(str_key=strTab_name, lang_index=self._lang).ljust(12)}"
            tab = self._tabControl.add_page(strTab_name, frame, self, port_lable_text)
            self._tab_list[strTab_name] = tab

        if ind is not None:
            self._tabControl.select(ind)

    ################################################

    def get_root_gui(self):
        return self._root_win

    def get_PH(self):
        return self._root_win.get_PH_mainGUI()

    def get_GPIOfmPH(self):
        ph = self.get_PH()
        if hasattr(ph, 'get_GPIO'):
            return ph.get_GPIO()
        return None

    ################################################
    def _save_cfg(self):
        """ Saves every tab; returns the name of the first tab with input errors ('' = none). """
        reinit_tr       = False
        set_tag         = False
        error_tab       = ''
        for strTab_name, tab in self._tab_list.items():
            if not (hasattr(tab, 'save_config')):
                continue
            saved = tab.save_config()
            if getattr(tab, 'errors', None) and not error_tab:
                error_tab = strTab_name
            if saved:
                # FIXME: Keine sysMSG für änderung d. Station-Settings. (Nur neue o geänderte Calls werden returned)
                self._root_win.sysMsg_to_monitor(
                    get_strTab('setting_saved', self._lang).format(get_strTab(strTab_name, self._lang))
                )
                if strTab_name in ['stat_settings', 'port']:
                    set_tag   = True
                    reinit_tr = True
                if strTab_name in ['general_settings']:
                    set_tag      = True

        if reinit_tr:   # New Station | Station deleted
            self._reinit_tabs()
            self._root_win.tabbed_sideFrame.update_mon_port_id()
        if set_tag:
            self._root_win.set_text_tags()
        return error_tab

    def show_tab(self, key: str) -> bool:
        """ bring a tab to the front (PRIO 36: web icon -> 'web_settings') """
        tab = self._tab_list.get(key)
        if tab is None:
            return False
        self._tabControl.select(tab)
        return True

    def _show_error_tab(self, error_tab: str):
        """ Input errors: stay open, show the tab and say so in the monitor. """
        tab = self._tab_list.get(error_tab)
        if tab is not None:
            self._tabControl.select(tab)
        self._root_win.sysMsg_to_monitor(
            get_strTab('cfg_settings_not_saved', self._lang).format(get_strTab(error_tab, self._lang).strip()))

    def has_changes(self) -> bool:
        """ True when a tab that can tell (has_changes) has unsaved changes. """
        for tab in self._tab_list.values():
            check = getattr(tab, 'has_changes', None)
            if callable(check) and check():
                return True
        return False

    ################################################
    def _ok_btn(self):
        """ OK = save and close (user decision, DEV-Config K7). With input errors the window stays open. """
        if self._save_btn():
            self.destroy_win()

    def _save_btn(self) -> bool:
        error_tab = self._save_cfg()
        POPT_CFG.save_PORT_CFG_to_file()
        POPT_CFG.request_save()         # background writer, the GUI does not wait for the disk (R28 S1)
        if error_tab:
            self._show_error_tab(error_tab)
            return False
        self._root_win.sysMsg_to_monitor(lob_gen(self._lang))
        return True

    def _abort_btn(self):
        """ Cancel asks first when a tab reports unsaved changes. """
        if self.has_changes() and not messagebox.askyesno(
                get_strTab('cancel', self._lang).strip(), get_strTab('cfg_discard_changes', self._lang), parent=self):
            return
        self._root_win.sysMsg_to_monitor(get_strTab('hin2', self._lang))
        self.destroy_win()

    def get_popt_handler(self):
        return self._popt_handler

    def destroy_win(self):
        for strTab_name, tab in self._tab_list.items():
            if hasattr(tab, 'destroy_win'):
                tab.destroy_win()

        self._root_win.toplevel_manager.settings_win = None
        self.destroy()
