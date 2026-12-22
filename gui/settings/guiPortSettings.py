"""
Port settings window (tab "Port" of the settings). Facade since the T5 rework (DEV-Telnet):
the port tab itself lives in gui/settings/port_settings/ (tab.py widgets, model.py Tk-free logic,
telnet_views.py sessions/access log); import path and class names stay the same.
"""
import tkinter as tk
from tkinter import ttk as ttk, messagebox

from cfg.default_config import getNew_port_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMsgBoxes import AskMsg
from cfg.cfg_fnc import del_port_data
from gui.settings.port_settings.tab import PortSetTab
from core.ext_process.direwolf_setup import release_port_instance

__all__ = ['PortSetTab', 'PortSettingsWin']


class PortSettingsWin(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        win_height = 600
        win_width  = 1059
        self.setting_win_root  = root_win
        self._popt_handler      = root_win.get_popt_handler()
        self._need_GUI_reinit   = False   # Reinit SettingsGUI Tabs
        self._lang              = POPT_CFG.get_guiCFG_language()
        ##########################
        self.style      = root_win.style
        self.style_name = root_win.style_name
        ####################################
        # New Station, Del Station Buttons
        new_port_bt = ttk.Button(self,
                                text=get_strTab('new_port', self._lang),
                                # font=("TkFixedFont", 15),
                                # bg="green",
                                #height=1,
                                command=self._new_port_btn_cmd)
        del_st_bt = tk.Button(self,
                              text=get_strTab('delete', self._lang),
                              # font=("TkFixedFont", 15),
                              bg="red3",
                              height=1,
                              width=10,
                              command=self._del_port_btn_cmd,
                              relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                              highlightthickness=0,
                              )
        # R33 (user): grid instead of place, the port notebook grows with the window (was fixed ~460 px)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        new_port_bt.grid(row=0, column=0, sticky='w', padx=20, pady=(10, 6))
        del_st_bt.grid(row=0, column=0, sticky='e', padx=20, pady=(10, 6))

        # Root Tab (height/width: requested size only)
        self._tabControl = ttk.Notebook(self, height=win_height - 140, width=win_width - 40)
        self._tabControl.grid(row=1, column=0, sticky='nsew', padx=20, pady=(0, 10))
        # Tab Vars
        self._tab_list: {int: ttk.Frame} = {}
        # Tab Frames ( Port Settings )
        all_ports = self._popt_handler.port_manager.get_all_ports_f_cfg()
        all_port_cfgs = POPT_CFG.get_port_CFGs()
        for port_id, port_cfg in all_port_cfgs.items():
            # new_settings = POPT_CFG.get_port_CFG_fm_id(port_id=port_id)
            tab = PortSetTab(self, port_cfg, self._tabControl, port_id)
            self._tab_list[port_id] = tab
            port_lable_text = 'Port {}'.format(port_id)
            if port_id not in all_ports:
                port_lable_text += ' (!)'
            elif not all_ports[port_id].device_is_running:
                port_lable_text += ' (!)'
            self._tabControl.add(tab.tab, text=port_lable_text)

    def switch_mcast_chb(self, disable: bool, port_nr: int):
        for port_id, tab in self._tab_list.items():
            if port_id != port_nr:
                tab.disable_mcast(disable)

    def _new_port_btn_cmd(self):
        new_prtcfg = getNew_port_cfg()
        prt_id = 0
        while prt_id in self._tab_list.keys():
            prt_id += 1
        new_prtcfg['parm_PortNr'] = int(prt_id)
        tab = PortSetTab(self, new_prtcfg , self._tabControl, -1)
        tab.set_need_reinit()
        self._tabControl.add(tab.tab, text=f'Port {prt_id}')
        self._tabControl.select(tab.tab)        # the new tab (by index it was another one if ids have gaps)
        self._tab_list[prt_id] = tab

    def _del_port_btn_cmd(self):
        msg = AskMsg(titel=get_strTab('losche_Port',self._lang), message=get_strTab('losche_Port_msg', self._lang), parent_win=self)
        if msg:
            try:
                tab_ind = self._tabControl.index('current')
                current = str(self._tabControl.select())
            except tk.TclError:
                pass
            else:
                # the port id of the shown tab (not parsed out of its text)
                ind = next((port_id for port_id, tab in self._tab_list.items() if str(tab.tab) == current), None)
                if ind is None:
                    return
                if ind not in POPT_CFG.get_port_CFGs():
                    # user report: a new port that was never saved has no config and no running port yet -
                    # only its tab goes (this ended in "could not be deleted" and the tab stayed)
                    del self._tab_list[ind]
                    self._tabControl.forget(tab_ind)
                    return
                dw_name = (POPT_CFG.get_port_CFG_fm_id(ind) or {}).get('parm_ext_instance') or ''
                del_port_data(ind)

                self._popt_handler.connection_manager.disco_conn_fm_port(ind)
                self._popt_handler.port_manager.close_port(ind)
                if POPT_CFG.del_port_CFG_fm_id(ind):
                    if dw_name:     # U8: the Dire Wolf of the port goes with it (its program stops)
                        get = getattr(self._popt_handler, 'get_ext_process', None)
                        release_port_instance(POPT_CFG, dw_name, get() if callable(get) else None, background=True)
                    del self._tab_list[ind]
                    self._tabControl.forget(tab_ind)
                    messagebox.showinfo(get_strTab('Port_gelöscht', self._lang), get_strTab('Port_gelöscht_msg', self._lang), parent=self)
                    #self._main_class.sysMsg_to_monitor('Info: Port erfolgreich gelöscht.')
                    self._need_GUI_reinit = True    # Reinit SettingsGUI Tabs
                else:
                    logger.error(f'Port {ind} konnte nicht gelöscht werden')
                    #self._main_class.sysMsg_to_monitor(f'Port {ind} konnte nicht gelöscht werden')
        else:
            messagebox.showinfo(get_strTab('Abgebrochen', self._lang), get_strTab('Abgebrochen_msg', self._lang), parent=self)
            #self._main_class.sysMsg_to_monitor('Hinweis: Irgendetwas ist abgebrochen !?!')

    @staticmethod
    def _get_config():
        return dict(POPT_CFG.get_port_CFGs())

    def get_popt_handler(self):
        return self._popt_handler

    def save_config(self):
        # old_cfg = self._get_config()
        error_lines = []
        need_refresh = False    # T2: port took the change live, GUI must still redraw name/colours
        for port_id in self._tab_list.keys():
            if self._tab_list[port_id].set_vars_to_cfg() is False:
                # invalid input: this port keeps its old configuration and is not restarted
                error_lines += [get_strTab('pset_err_port', self._lang).format(port_id, line)
                                for line in self._tab_list[port_id].error_lines()]
                continue
            if self._tab_list[port_id].need_reinit():
                # T2: take over live what the running port can, restart only this port if needed
                port_manager = self._popt_handler.port_manager
                result = port_manager.apply_port_cfg(port_id)
                if result == 'live':
                    # no restart, but monitor tags, port names and settings tabs must be refreshed
                    need_refresh = True
                    continue
                if result != 'reinit':
                    continue
                port = port_manager.get_port_by_id(port_id)
                if getattr(port, 'connections', None):
                    # close_port() disconnects the stations of this port only (no other port)
                    messagebox.showinfo(get_strTab('all_disco1', self._lang),
                                        get_strTab('port_disco2', self._lang).format(port_id),
                                        parent=self)

                port_manager.reinit_port(port_id)
                self._need_GUI_reinit = True


        if self._need_GUI_reinit:
            self._popt_handler.port_manager.unblock_all_ports()
        # the settings window keeps OK from closing while a port has invalid input (K7, Cleanup hunt r42)
        self.errors = list(error_lines)
        if error_lines:
            messagebox.showerror(get_strTab('pset_err_title', self._lang),
                                 '\n'.join(error_lines + ['', get_strTab('pset_err_hint', self._lang)]),
                                 parent=self)
        # True: caller (_save_cfg) redraws text tags, port names and the settings tabs
        return bool(self._need_GUI_reinit or need_refresh)
