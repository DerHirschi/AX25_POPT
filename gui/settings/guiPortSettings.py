"""
Port settings window (tab "Port" of the settings). Facade since the T5 rework (DEV-Telnet):
the port tab itself lives in gui/settings/port_settings/ (tab.py widgets, model.py Tk-free logic,
telnet_views.py sessions/access log); import path and class names stay the same.
R56: the running ports only over the facade (gui/settings/core_link.py) - the 'ports' snapshot for the tab marks,
port.apply_cfg after saving (one port after the other: each answer carries its result), port.delete.
"""
import copy
import tkinter as tk
from tkinter import ttk as ttk, messagebox

from cfg.default_config import getNew_port_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx, mirror_of
from fnc.str_fnc import get_strTab
from gui.guiMsgBoxes import AskMsg
from gui.gui_classes.guiCL_scroll_notebook import ScrollNotebook
from gui.gui_classes.guiCL_tooltip import TabTip
from gui.settings import core_link
from gui.settings.port_settings import effect_model
from gui.settings.port_settings.tab import PortSetTab

__all__ = ['PortSetTab', 'PortSettingsWin']



TAB_NAME_MAX = 8                     # characters of the port name on its tab (A2: 7-8 ports in one row)


def _name_type(cfg):
    cfg = cfg or {}
    return str(cfg.get('parm_PortName') or '').strip(), str(cfg.get('parm_PortTyp') or '').strip()


def port_tab_text(port_id, cfg: dict, down: bool = False) -> str:
    """ KOORDINATION>GUI-121 A2 (user 22.12.): 'number · name' instead of 'Port n'; the name at most TAB_NAME_MAX
    characters (…). ' (!)': the port is not there or its device does not run. Full text: port_full_text. """
    name, _typ = _name_type(cfg)
    if len(name) > TAB_NAME_MAX:
        name = name[:TAB_NAME_MAX - 1] + '…'
    text = ' · '.join(part for part in (str(port_id), name) if part)
    return text + ' (!)' if down else text


def port_full_text(port_id, cfg: dict, down: bool = False) -> str:
    """ 'number · name · type' - tooltip of the tab and line of the port choice """
    text = ' · '.join(part for part in (str(port_id),) + _name_type(cfg) if part)
    return text + ' (!)' if down else text


def _station_window(win) -> bool:
    """ GCV-4 (KOORDINATION>CORE-270): only the station's own window releases the ports after a reinit - a remote
    window sends nothing (the new ports take the station's incoming state in the core, port_manager) """
    try:
        owner = core_link.owner_of(win)
    except Exception:       # noqa: BLE001  no main window: as before (local)
        return True
    return getattr(getattr(owner, 'core_boot', None), 'closes_station', True) is not False


class PortSettingsWin(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        win_height = 600
        win_width  = 1059
        self.setting_win_root  = root_win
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
        self._tabControl = ScrollNotebook(self, height=win_height - 140, width=win_width - 40)
        self._tabControl.grid(row=1, column=0, sticky='nsew', padx=20, pady=(0, 10))
        # GUI-121 (KOORDINATION): a node can have 20 ports - no tab is ever cut off. GUI-2-151 (user 29.12.): the
        # tabs stay; when they do not fit the row, arrows ◀ ▶ page through it (ScrollNotebook, the active port always
        # shown; Ctrl+Page Up/Down). The tooltip of a tab says 'number · name · type'.
        self._full_text = {}                # tab path -> 'number · name · type (!)'
        TabTip(self._tabControl, lambda page: self._full_text.get(str(page), ''))
        # Tab Vars
        self._tab_list: {int: ttk.Frame} = {}
        # Tab Frames ( Port Settings )
        # the tabs edit their port config in place: a copy of their own (the mirror's copy is shared, R58)
        all_port_cfgs = copy.deepcopy(mirror_of(self).get_port_CFGs())
        for port_id, port_cfg in all_port_cfgs.items():
            # new_settings = POPT_CFG.get_port_CFG_fm_id(port_id=port_id)
            tab = PortSetTab(self, port_cfg, self._tabControl, port_id)
            self._tab_list[port_id] = tab
            down = self._port_down(port_id)
            self._tabControl.add(tab.tab, text=port_tab_text(port_id, port_cfg, down))
            self._full_text[str(tab.tab)] = port_full_text(port_id, port_cfg, down)
        self._update_port_row()

    # R73 (user): the settings window rebuilds its pages after Save - the same port (by port_id: a new or renumbered
    # port is found again) and its inner tabs come back (gui/settings/settings_view_keep)
    def view_state(self) -> dict:
        from gui.settings import settings_view_keep as view_keep
        current = str(self._tabControl.select())
        for port_id, tab in self._tab_list.items():
            if str(tab.tab) == current:
                return {'port_id': port_id, 'inner': view_keep.capture(tab.tab)}
        return {}

    def restore_view(self, state: dict):
        from gui.settings import settings_view_keep as view_keep
        tab = self.show_port((state or {}).get('port_id'))
        if tab is not None:
            view_keep.restore(tab.tab, state.get('inner'))

    def show_port(self, port_id):
        """ PRIO 99 c: the tab of a port to the front (a hint 'open setting' of the station view) -> its PortSetTab,
            None if the port has no tab """
        tab = self._tab_list.get(port_id)
        if tab is None:
            return None
        try:
            self._tabControl.select(tab.tab)
        except tk.TclError:
            return None
        return tab

    def _port_down(self, port_id) -> bool:
        """ '(!)' on the tab: the port is not there or its device does not run ('ports' snapshot of the core;
        without a core no mark) """
        rows = core_link.snapshot(self, 'ports')
        if not isinstance(rows, dict):
            return False
        row = rows.get(port_id, rows.get(str(port_id)))
        return not isinstance(row, dict) or not row.get('running')

    def _show_effects(self, answers):
        text = effect_model.message(answers, lambda key: get_strTab(key, self._lang))
        answers[:] = []
        if not text:
            return
        title = get_strTab('pset_eff_title', self._lang)
        try:
            messagebox.showinfo(title, text, parent=self)
        except tk.TclError:                 # settings window closed with OK meanwhile
            messagebox.showinfo(title, text)

    def _retitle_tabs(self):
        """ KOORDINATION>GUI-121: name or type changed on save - the tab says it at once """
        for port_id, tab in self._tab_list.items():
            down = self._port_down(port_id)
            try:
                self._tabControl.tab(tab.tab, text=port_tab_text(port_id, tab.port_setting, down))
            except tk.TclError:
                continue                # the tab went away meanwhile (window closing)
            self._full_text[str(tab.tab)] = port_full_text(port_id, tab.port_setting, down)
        self._update_port_row()

    # ------------------------------------------------------------ the tab row (GUI-121, GUI-2-151)
    def _update_port_row(self):
        """ a tab came, went or got a new text: the row is measured again (the arrows if it does not fit) """
        relayout = getattr(self._tabControl, 'relayout_soon', None)
        if callable(relayout):
            relayout()

    def ports_shown_as(self) -> str:
        """ 'tabs' (the row fits) or 'arrows' (it pages, GUI-2-151) - tests, smoke """
        overflowing = getattr(self._tabControl, 'overflowing', None)
        return 'arrows' if callable(overflowing) and overflowing() else 'tabs'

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
        self._tabControl.add(tab.tab, text=port_tab_text(prt_id, new_prtcfg, False))
        self._full_text[str(tab.tab)] = port_full_text(prt_id, new_prtcfg, False)
        self._tabControl.select(tab.tab)        # the new tab (by index it was another one if ids have gaps)
        self._tab_list[prt_id] = tab
        self._update_port_row()                 # GUI-121: the new tab measured at once (arrows if needed)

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
                if ind not in mirror_of(self).get_port_CFGs():
                    # user report: a new port that was never saved has no config and no running port yet -
                    # only its tab goes (this ended in "could not be deleted" and the tab stayed)
                    del self._tab_list[ind]
                    self._tabControl.forget(tab_ind)
                    self._update_port_row()
                    return
                # the core disconnects, closes, removes config and port file and releases the Dire Wolf of the
                # port (U8); the tab goes once it answered
                job, why = core_link.call_then_try(self, 'port.delete',
                                                   lambda ok, error: self._port_deleted(ind, ok, error), port_id=int(ind))
                if not job:
                    logger.error(f'Port {ind}: not deleted: {why or core_link.NO_CORE}')
        else:
            messagebox.showinfo(get_strTab('Abgebrochen', self._lang), get_strTab('Abgebrochen_msg', self._lang), parent=self)
            #self._main_class.sysMsg_to_monitor('Hinweis: Irgendetwas ist abgebrochen !?!')

    def _port_deleted(self, port_id, ok: bool, error: str):
        """ the core answered port.delete """
        if not ok:
            logger.error(f'Port {port_id} could not be deleted: {error}')
            return
        tab = self._tab_list.pop(port_id, None)
        try:
            if tab is not None:
                self._tabControl.forget(tab.tab)
            self._update_port_row()
            messagebox.showinfo(get_strTab('Port_gelöscht', self._lang), get_strTab('Port_gelöscht_msg', self._lang),
                                parent=self)
        except tk.TclError:
            pass                            # settings window closed meanwhile: the port is gone all the same
        self._need_GUI_reinit = True        # Reinit SettingsGUI Tabs


    def has_changes(self) -> bool:
        """ settings_base: unsaved input on the page - a new port, a port whose fields were typed in or whose type
            changed (need_reinit: what save_config applies; a deleted port is done by the core already). Asked by
            Cancel and by GUI-281 (SettingsMain.cfg_reloaded): without it the remote GUI built the pages again when
            the station's values came, and an unsaved new port was gone (KOORDINATION>DIREWOLF-71) """
        return any(tab.need_reinit() for tab in self._tab_list.values())

    def save_config(self):
        """ every port tab writes into the settings window's transaction; the ports take the new config once the
        core stored it (_apply_ports, today port_manager.apply_port_cfg - later the command port.apply_cfg) """
        error_lines = []
        apply_ids = []
        with cfg_tx(self) as tx:
            for port_id in self._tab_list.keys():
                if self._tab_list[port_id].set_vars_to_cfg() is False:
                    # invalid input: this port keeps its old configuration and is not restarted
                    error_lines += [get_strTab('pset_err_port', self._lang).format(port_id, line)
                                    for line in self._tab_list[port_id].error_lines()]
                    continue
                if self._tab_list[port_id].need_reinit():
                    apply_ids.append(port_id)
            applied = []        # filled at once without a core connection (tests), else when the core answered
            if apply_ids or self._need_GUI_reinit:
                tx.on_done(lambda _failed: applied.append(PortSettingsWin._apply_ports(self, apply_ids)))
        # the settings window keeps OK from closing while a port has invalid input (K7, Cleanup hunt r42)
        self.errors = list(error_lines)
        if error_lines:
            messagebox.showerror(get_strTab('pset_err_title', self._lang),
                                 '\n'.join(error_lines + ['', get_strTab('pset_err_hint', self._lang)]),
                                 parent=self)
        # T2: a port taking the change live needs the redraw too; not answered yet: redraw to be sure
        need_refresh = applied[0] if applied else bool(apply_ids)
        self._retitle_tabs()
        # True: caller (_save_cfg) redraws text tags, port names and the settings tabs
        return bool(self._need_GUI_reinit or need_refresh)

    def _apply_ports(self, port_ids) -> bool:
        """ after the core stored the port configs: port.apply_cfg per port - live what the running port can take,
        a restart only of the ports that need it (T2). One port after the other: each answer carries its result
        (the core keeps only a few unread results per window). True: answers will follow (the window redraws
        names and colours); without a core nothing is applied """
        queue = [int(p) for p in port_ids]
        self._apply_answers = []            # GUI-249: [(port_id, answer)] for the message after the last one
        if not core_link.connected(self):
            if queue:
                logger.warning(f"Port settings: ports {queue} saved, not applied - no connection to the core")
            return False
        if not queue and self._need_GUI_reinit and _station_window(self):
            core_link.call(self, 'port.unblock_all')
        pending = bool(queue)               # before _apply_next takes the first one out
        self._apply_next(queue)
        return pending

    def _apply_next(self, queue: list):
        if not queue:
            return
        port_id = queue.pop(0)

        def done(ok, error, result):
            PortSettingsWin._port_applied(self, port_id, ok, error, result, last=not queue)
            self._apply_next(queue)
        job, reason = core_link.call_result(self, 'port.apply_cfg', done, port_id=port_id, reinit=True)
        if not job:
            logger.warning(f"Port settings: port {port_id} not applied: {reason}")
            self._apply_next(queue)

    def _port_applied(self, port_id, ok: bool, error: str, result, last: bool = True):
        """ the answer of port.apply_cfg. GUI-249: after the last port one message, a line per changed port - taken
            over, only for new connections (running links keep their values) or restarted (stations disconnected) -
            when a port did not take everything live (gui/settings/port_settings/effect_model) """
        answers = getattr(self, '_apply_answers', None)
        if answers is None:
            answers = self._apply_answers = []
        if not ok or not isinstance(result, dict):
            logger.warning(f"Port settings: port {port_id} not applied: {error}")
        else:
            answers.append((port_id, result))
            if result.get('result') == 'reinit':
                self._need_GUI_reinit = True
        if last:
            PortSettingsWin._show_effects(self, answers)
        if last and self._need_GUI_reinit and _station_window(self):
            core_link.call(self, 'port.unblock_all')
        try:
            self._retitle_tabs()
        except tk.TclError:
            pass                            # settings window closed with OK meanwhile: no tabs to retitle
