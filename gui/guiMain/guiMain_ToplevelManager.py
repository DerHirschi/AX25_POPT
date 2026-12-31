import logging
import tkinter as tk

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from gui.UserDB.guiUserDB import UserDB
from gui.UserDB.guiUserDBoverview import UserDBtreeview
from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
from gui.aprs.guiAPRS_wx_win import WXWin
from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
from gui.bbs_gui.bbs_window.window import BBSWindow
from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
from gui.msgcenter.center_win import MessageCenter
from gui.msgcenter.signature_win import SignatureWin
from gui.msgcenter.files_win import ReceivedFilesWin
from gui.ft.guiFT_Manager import FileTransferManager
from gui.ft.guiFileTX import FileSend
from gui.guiAbout import About
from gui.guiDualPortMon import DualPort_Monitor
from gui.guiHelpKeybinds import KeyBindsHelp
from gui.guiLocatorCalc import LocatorCalculator
from gui.guiMH.guiMH import MHWin
from gui.guiNewConnWin import NewConnWin
from gui.guiPriv import PrivilegWin
from gui.guiRightLevelEditor import RightLevelEditor
from gui.schema.window import SystemSchemaWin
from gui.portgroup.window import PortGroupWin
from gui.dama.window import DamaDiagWin
from gui.routing.routing_window import RoutingWindow
from gui.plots.statistic.window import StatWindow
from gui.route_audit.window import RouteAuditWindow
from gui.cmdlog.window import CmdLogWindow
from gui.plot_export.window import PlotExportWindow
from gui.planner.window import PlannerWin
from gui.guiMain import unread_note
from gui.guiMain.guiMain_MonFilterWin import MonFilterWin
from gui.guiMain.guiMain_QsoExportWin import QsoExportWin
from gui.prp.admin.admin_window import PRPAdminWindow as PRP_AdminGUI
from gui.security.security_window import SecurityWindow as SecurityGUI
from gui.settings.guiLinkholderSettings import LinkHolderSettings
from gui.settings.guiPipeToolSettings import PipeToolSettings
from gui.settings.guiSettingsMain import SettingsMain
from gui.guiToplevelBase import close_toplevel
from gui.mesh.guiMeshChat import MeshChatWin
from gui.tnc_term.term_win import TncTermWin
from gui.guiMain.ui_access import channel_snap, core_call, snapshot

# Windows opened through open_settings_window(); each key has its own slot.
SETTINGS_WINDOWS = {
    'priv_win':     PrivilegWin,            # Priv Win              # TODO move to open_window
    'keybinds':     KeyBindsHelp,           # Keybinds Help WIN     # TODO move to open_window
    'about':        About,                  # About WIN             # TODO move to open_window
    'aprs_sett':    APRSSettingsMain,       # APRS Settings
    'ft_manager':   FileTransferManager,    # FT Manager            # TODO move to open_window
    'pipe_sett':    PipeToolSettings,       # Pipe Tool
    # 'user_db': UserDB,  # UserDB
    'l_holder':     LinkHolderSettings,     # Linkholder
    'pms_all_sett': BBSSettingsMain,        # New PMS Settings
    'all_sett':     SettingsMain,           # New All Settings
}
# Configuration editors stay mutually exclusive (only one open at a time):
# several of them save overlapping parts of the configuration (e.g. port config).
SETTINGS_EXCLUSIVE = ('aprs_sett', 'pipe_sett', 'l_holder', 'pms_all_sett', 'all_sett')


def _win_alive(win):
    try:
        return bool(win.winfo_exists())
    except (tk.TclError, AttributeError):
        return False


def _dx_mode_win(root_win):
    """ PRIO 53: the DX mode window of DEV-Plan-Automation; only opened from the menu when it is there """
    from gui.automation.guiDxMode import DxModeWin
    return DxModeWin(root_win)


def _remote_gpio_win(root_win):
    """ R72 PRIO 106: the window "Fern-GPIO" (gui/automation/guiRemoteGpio.py, DEV-GUI-2) """
    from gui.automation.guiRemoteGpio import RemoteGpioWin
    return RemoteGpioWin(root_win)


def _guarded_call(name: str, fn):
    """ R46: one window's tasker; an error is logged (throttled) and does not stop the other windows' updates """
    try:
        return fn()
    except Exception as ex:
        log_throttled(logger, logging.ERROR, f'toplevel_tasker:{name}', f"GUI: tasker of {name} failed: {ex!r}",
                      exc_info=True)
        return False


def _alive(win) -> bool:
    """ the window still exists in Tk (a window whose build failed or that Tk destroyed does not) """
    exists = getattr(win, 'winfo_exists', None)
    if not callable(exists):
        return win is not None
    try:
        return bool(exists())
    except tk.TclError:
        return False


def _forget_dead(manager, win):
    """ None if win is gone (its build failed or Tk destroyed it): every attribute that held it is cleared, so
        the next click builds it again (live 2.127.84: a failed MH window stayed registered, lift and the
        close at the end raised TclError) """
    if win is None or _alive(win):
        return win
    for attr, value in list(vars(manager).items()):
        if value is win:
            setattr(manager, attr, None)
    return None

# GUI-297 (KOORDINATION, BBS>KOORDINATION-548; Testwache B32): a window that needs a query of the core this login does
# not have (remote GUI as viewer/operator: bbs.* only for admin) opened with NoClient errors / 'no connection'. Now it
# does not open and says why. Window key -> the query it needs; local (and for a remote admin) nothing changes
WINDOW_TITLES = {'pms_msg_center': 'mc_title', 'pms_fwq_q': 'fwd_list', 'cmd_log': 'cl_win_title',
                 'bbs_window': 'bw_title'}       # GCV-31/36: the title of the note window of a refused window
WINDOW_NEEDS = {
    'pms_msg_center': 'bbs.msg_list',       # message center and its hold view
    'pms_fwq_q': 'bbs.events',              # PRIO 120: the old key opens the BBS window (OLD_KEYS)
    'cmd_log': 'cmdlog.page',               # PRIO 184 (rest c): the command log, admin only
    'bbs_window': 'bbs.events',             # PRIO 120: the BBS window (admin)
}


# PRIO 120 (KOORDINATION>PLAN-AUTOMATION-57 E1, user release PRIO 120): the old forward queue window BBS_fwd_Q is
# gone - its key (menu, side panel, alarm frame, netmap, jumps) opens the BBS window on area > tab
OLD_KEYS = {'pms_fwq_q': ('bbs_window', 'operation', 'queue')}


def window_refused(win_key: str) -> bool:
    """ True when win_key needs a query the remote login does not offer (ui_access.login_offers); never local """
    need = WINDOW_NEEDS.get(win_key)
    if not need:
        return False
    from gui.guiMain.ui_access import login_offers
    return login_offers(need) is False


def _build_window(manager, name: str, build) -> bool:
    """ build(): a window that registers itself here. If it fails, nothing of it stays: the attributes it set
        go back, the half-built window is destroyed, the error is logged (the click opens nothing, the
        next one tries again) """
    before = dict(vars(manager))
    try:
        with unread_note.watch(manager._gui_root) as seen:         # GCV-20: the core's areas it reads
            build()
        for attr, value in list(vars(manager).items()):
            if isinstance(value, tk.Misc) and value is not before.get(attr):
                unread_note.mark(value, seen, manager._gui_root, whole=False)
        return True
    except Exception as ex:     # noqa: BLE001 - any error of a window's build: it must not stay half open
        logger.error(f"GUI: window {name} not opened: {ex!r}", exc_info=True)
    for attr, value in list(vars(manager).items()):
        if isinstance(value, tk.Misc) and value is not before.get(attr):
            try:
                if _alive(value):
                    tk.Toplevel.destroy(value)
            except tk.TclError:
                pass            # gone with its build already
            setattr(manager, attr, before.get(attr))
    return False


class ToplevelManager:
    def __init__(self, gui_root_cl):
        # ================================
        self._gui_root = gui_root_cl
        self._wx_version   = None       # aprs.state wx_version shown last in the WX window (S2, GUI-177)
        # ================================
        self.new_conn_win           = None
        self._settings_wins         = {}    # win_key: window, in order of opening
        self._settings_opening      = ''    # key of the settings window under construction
        self.mh_window              = None
        self.wx_window              = None
        self.port_stat_win          = None
        self.route_audit_win        = None      # PRIO 73 route audit (gui/route_audit)
        self.planner_win            = None      # PRIO 69 S4 planner window (gui/planner)
        self.mon_filter_win         = None   # G4 monitor filter dialog
        self.qso_export_win         = None   # G8b QSO export dialog
        self.locator_calc_window    = None
        self.aprs_mon_win           = None
        self.aprs_pn_msg_win        = None
        self.mesh_chat_win          = None
        self.tnc_term_win           = None   # PRIO 35 TNC terminal (DEV-TNC)
        self.aprs_pn_msg_frame      = []
        self.userdb_win             = None
        self.userDB_tree_win        = None
        self.FileSend_win           = None
        self.bbs_win                = None      # PRIO 120: the BBS window
        self.MSG_Center_win         = None
        self.addressbook_win        = None      # PRIO 86 E7
        self.signature_win          = None      # PRIO 86 M5 (GUI-170)
        self.bbs_files_win          = None      # PRIO 88 stage 5 (GUI-201): received files
        self.newPMS_MSG_win         = None
        self.dualPortMon_win        = None
        self.routingTab_win         = None
        self.linkprobe_win          = None   # PRIO 112: quiet link probe (gui/routing/linkprobe_win.py)
        self.security_win           = None
        self.prp_admin_win          = None
        self.right_level_win        = None
        self.cmd_log_win            = None      # PRIO 184 (rest c): window 'Command log' (gui/cmdlog)
        self.plot_export_win        = None      # PRIO 184 (rest e): window 'Plot export' (gui/plot_export)
        self.schema_win             = None   # SY2 system schema
        self.schema_detail_circuits = None   # PRIO 49 detail schemas (gui/schema/detail_win.py)
        self.schema_detail_converse = None
        self.schema_detail_mcast    = None
        self.port_group_win         = None   # PRIO 12 port group window
        self.dama_diag_win          = None   # PRIO 46 DAMA diagnosis window
        self.dx_mode_win            = None   # PRIO 53 DX mode window (gui/automation/guiDxMode.py, DEV-Plan-Automation)
        self.remote_gpio_win        = None   # R72 PRIO 106 window "Fern-GPIO" (gui/automation/guiRemoteGpio.py)
        self.converse_win           = None   # converse window (DEV-Converse, CONVERSE>KOORDINATION-56)
        self.converse_store_win     = None   # R73: stored converse nicks / texts (gui/converse_win/user_store)
        self.station_monitors       = {}     # PRIO 65 D4: {call: StationMonitorWin}, at most MAX_WINDOWS
        # ================================

    # ================================
    # Settings windows
    # The windows (de)register themselves through the single attribute ``settings_win``
    # (``= self`` / ``= None``); the property maps that onto one slot per key.
    @property
    def settings_win(self):
        """ Most recently opened settings window that is still open, or None. """
        wins = self.get_settings_windows()
        if not wins:
            return None
        return wins[-1]

    @settings_win.setter
    def settings_win(self, win):
        if win is None:
            # The closing window may not be destroyed yet; it is dropped on the next read.
            self._prune_settings_wins()
            return
        key = self._settings_opening or self._settings_key_of(win)
        if not key:
            return
        self._settings_wins.pop(key, None)
        self._settings_wins[key] = win

    def get_settings_windows(self):
        """ Open settings windows, oldest first. """
        self._prune_settings_wins()
        return list(self._settings_wins.values())

    def _prune_settings_wins(self):
        for key, win in list(self._settings_wins.items()):
            if not _win_alive(win):
                del self._settings_wins[key]

    @staticmethod
    def _settings_key_of(win):
        for key, cls in SETTINGS_WINDOWS.items():
            if type(win) is cls:
                return key
        return ''

    # ================================
    # windows with a tasker in tasker_prio, in this order
    PRIO_WINDOWS = ('userDB_tree_win', 'userdb_win', 'locator_calc_window', 'aprs_mon_win',
                    'aprs_pn_msg_win',          # APRS message window: MapView tiles (GUI>APRS-22)
                    'mh_window',
                    'routingTab_win',           # snapshot polling, admin results, MapView tiles
                    'security_win',             # snapshot polling, admin results
                    'schema_win',               # SY2 system schema (every 2 s while visible)
                    'schema_detail_circuits', 'schema_detail_converse', 'schema_detail_mcast',   # PRIO 49
                    'port_group_win',           # PRIO 12 (status/stations every 2 s while visible)
                    'dama_diag_win')            # PRIO 46 (every 2 s while visible)

    def tasker_prio(self):
        """ Prio Tasks every Irritation. R46: one window at a time - an error in one (e.g. the MH window) skipped
            the windows after it in every round """
        tasker_ret = False
        for attr in ToplevelManager.PRIO_WINDOWS:
            win = getattr(self, attr, None)
            if hasattr(win, 'tasker'):
                tasker_ret = _guarded_call(attr, win.tasker) or tasker_ret
        return tasker_ret

    def tasker_025_sec(self):
        # R46: both every round (was 'ret or ...': a busy PRP window skipped the dual-port monitor), each guarded
        ret = _guarded_call('prp_admin_win', self._prp_gui_tasker)
        return _guarded_call('dualPortMon_win', self._dualPort_monitor_task) or ret

    def tasker_1_sec(self):
        # TODO: Own Tasker Q
        self._station_monitors_do('tick')     # PRIO 65 D4: lines, side panel, dump result
        for settings_win in self.get_settings_windows():
            if hasattr(settings_win, 'tasker'):
                _guarded_call(type(settings_win).__name__, settings_win.tasker)
        planner_win = getattr(self, 'planner_win', None)    # PRIO 69 S4: only on a new planner state / gui_refresh_s
        if hasattr(planner_win, 'tasker'):
            _guarded_call('planner_win', planner_win.tasker)
        # APRS SMS
        #self.update_aprs_spooler_task()

    def tasker_5_sec(self):
        self._aprs_wx_tree_task()

    # ================================
    # Called fm self.tasker
    def _aprs_wx_tree_task(self):
        """ new weather data: the WX window's table again - S2 (GUI-177): the counter wx_version of the snapshot
            aprs.state (DEV-APRS) instead of the AIS object's read-once flag """
        state = snapshot(self._gui_root, 'aprs.state') or {}
        version = state.get('wx_version') if state.get('available') else None
        if version is None or version == self._wx_version:
            return
        self._wx_version = version
        if hasattr(self.wx_window, 'update_tree_data'):
            self.wx_window.update_tree_data()

    def _prp_gui_tasker(self):
        ret = False
        if hasattr(self.prp_admin_win, 'tasker'):
            ret = self.prp_admin_win.tasker() or ret
        return ret

    def _dualPort_monitor_task(self):
        if not hasattr(self.dualPortMon_win, 'dB_mon_tasker'):
            return False
        return self.dualPortMon_win.dB_mon_tasker()

    # ================================
    # Called fm gui_root.Tasker-Q
    # APRS
    def update_aprs_spooler_task(self):
        if hasattr(self.aprs_pn_msg_win, 'update_spooler_tree'):
            self.aprs_pn_msg_win.update_spooler_tree()

    def update_aprs_msg_win_task(self, aprs_pack):
        if hasattr(self.aprs_pn_msg_win, 'update_aprs_msg'):
            self.aprs_pn_msg_win.update_aprs_msg(aprs_pack)
        for aprs_sms_frame in list(self.aprs_pn_msg_frame):
            if hasattr(aprs_sms_frame, 'update_aprs_msg_frame'):
                aprs_sms_frame.update_aprs_msg_frame()
            else:
                self.aprs_pn_msg_frame.remove(aprs_sms_frame)

    # PRP
    def prp_response_update_task(self, arg: tuple):
        # Update PRP-Admin window if open
        if hasattr(self.prp_admin_win, 'gui_prp_response_handler'):
            self.prp_admin_win.gui_prp_response_handler(*arg)

    def prp_remote_update_mon(self, rem_mon_ax25conf: dict, remote_uid: str):
        # == Update PRP-Admin window (tab Monitor) if open
        if hasattr(self.prp_admin_win, 'rem_mon_update'):
            self.prp_admin_win.rem_mon_update(rem_mon_ax25conf, remote_uid)

    # ================================
    def open_link_holder_sett(self):
        #self.main_win.update_idletasks()
        self.open_settings_window('l_holder')

    def open_ft_manager(self, event=None):
        #self.main_win.update_idletasks()
        self.open_settings_window('ft_manager')

    def open_settings_window(self, win_key: str):
        """ the settings window of win_key, opened or lifted; -> that window (an exclusive one already open:
        that one), None if it did not open. R66 (GUI-2 bug hunt): returned None always, so the wizards' buttons
        (aprs_app.open_aprs_bulletins: show_tab) never reached their page """
        if not win_key:
            return None
        settings_win = SETTINGS_WINDOWS.get(win_key)
        if callable(settings_win) and win_key not in self._settings_wins and self.module_hidden(win_key, 'settings'):
            return None             # N131 M2: hidden module (setup center, keys): the hint instead
        if not callable(settings_win):
            return None
        self._prune_settings_wins()
        open_win = self._settings_wins.get(win_key)
        if open_win is None and win_key in SETTINGS_EXCLUSIVE:
            for key in SETTINGS_EXCLUSIVE:
                if key in self._settings_wins:
                    open_win = self._settings_wins[key]
                    break
        if open_win is not None:
            open_win.lift()
            return open_win
        self._settings_opening = win_key
        try:
            with unread_note.watch(self._gui_root) as seen:        # GCV-20
                win = settings_win(self._gui_root)
        finally:
            self._settings_opening = ''
        if _win_alive(win):
            unread_note.mark(win, seen, self._gui_root)
        if _win_alive(win):
            self._settings_wins.pop(win_key, None)
            self._settings_wins[win_key] = win
            return win
        return None

    def module_hidden(self, win_key: str, kind: str = 'window') -> bool:
        """ N131 M1: a window of a hidden GUI module: the hint 'Show module' instead (gui/guiMain/module_hint.py);
        windows open already stay open. kind 'settings': a SETTINGS_WINDOWS key (M2, GUI-2 NIT 2) """
        from gui import gui_modules
        from gui.guiMain.module_hint import ModuleHint, modules_cfg
        if gui_modules.is_on(kind, win_key, modules_cfg()):
            return False
        module = gui_modules.module_of(kind, win_key)
        hints = self.__dict__.setdefault('_module_hints', {})
        hint = hints.get(module)
        try:
            if hint is not None and hint.winfo_exists():
                hint.lift()                     # one hint per module (GUI-2 NIT 1)
                return True
        except tk.TclError:
            pass
        try:
            hints[module] = ModuleHint(getattr(self._gui_root, 'main_win', None), module,
                       on_show=getattr(self._gui_root, 'apply_modules', None), owner=self._gui_root)
        except tk.TclError as ex:
            logger.warning(f'Module hint for {win_key!r}: {ex}')
        return True

    def open_window(self, win_key: str):
        # self._open_window('new_conn')
        if not win_key or self.module_hidden(win_key):
            return
        if win_key in OLD_KEYS:
            new_key, area, tab = OLD_KEYS[win_key]
            self.open_window(new_key)
            win = _forget_dead(self, self.bbs_win)
            if win is not None and hasattr(win, 'show'):
                win.show(area, tab)
            return
        win_list = {
            'new_conn': (self.new_conn_win, NewConnWin),
            'wx_win': (self.wx_window, WXWin),
            'locator_calc': (self.locator_calc_window, LocatorCalculator),
            'aprs_mon': (self.aprs_mon_win, AISmonitor),
            'aprs_msg': (self.aprs_pn_msg_win, APRSMessageWindow),       # PRIO 32 M5
            'bbs_window': (self.bbs_win, BBSWindow),                    # PRIO 120 (DEV-BBS)
            'pms_msg_center': (self.MSG_Center_win, MessageCenter),     # PRIO 86: the new center (F6)
            'pms_signatures': (self.signature_win, SignatureWin),       # PRIO 86 M5 (GUI-170)
            'pms_files': (self.bbs_files_win, ReceivedFilesWin),        # PRIO 88 stage 5 (GUI-201)
            'pms_new_msg': (self.newPMS_MSG_win, BBS_newMSG),
            'userDB_tree': (self.userDB_tree_win, UserDBtreeview),
            'ft_send': (self.FileSend_win, FileSend),
            'PortStat': (self.port_stat_win, lambda root: StatWindow(root, manager_attr='port_stat_win')),
            'route_audit': (self.route_audit_win,
                            lambda root: RouteAuditWindow(root, manager_attr='route_audit_win')),
            'planner': (self.planner_win, PlannerWin),
            'dualPort_monitor': (self.dualPortMon_win, DualPort_Monitor),
            'prp_admin': (self.prp_admin_win, PRP_AdminGUI),
            'right_level_editor': (self.right_level_win, RightLevelEditor),
            'cmd_log': (self.cmd_log_win, CmdLogWindow),                # PRIO 184 (rest c)
            'plot_export': (self.plot_export_win, PlotExportWindow),    # PRIO 184 (rest e)
            'system_schema': (self.schema_win, SystemSchemaWin),
            'port_group': (self.port_group_win, PortGroupWin),
            'dama_diag': (self.dama_diag_win, DamaDiagWin),
            'dx_mode': (self.dx_mode_win, _dx_mode_win),
            'remote_gpio': (self.remote_gpio_win, _remote_gpio_win),
            'mon_filter': (self.mon_filter_win, MonFilterWin),
            'qso_export': (self.qso_export_win, QsoExportWin),
            'mesh_chat': (self.mesh_chat_win, MeshChatWin),
            'tnc_term': (self.tnc_term_win, TncTermWin),

            # TODO .......

        }.get(win_key, None)
        if not win_list:
            return
        if window_refused(win_key):
            self._open_role_note(win_key)
            return
        win = _forget_dead(self, win_list[0])
        if win:
            # R46: a minimised window came not back (the click looked dead); withdrawn ones stay as they are
            try:
                if win.state() == 'iconic':
                    win.deiconify()
            except (AttributeError, tk.TclError):
                pass
            if hasattr(win, 'lift'):
                win.lift()
            return
        if callable(win_list[1]):
            _build_window(self, win_key, lambda: win_list[1](self._gui_root))

    def _open_role_note(self, win_key: str):
        """ GCV-31/36 (KOORDINATION>GUI-2-182/185): a window this remote login may not read opens as a small window
        of its title with the note line of GCV-20 ('Not released remotely for this role: <window>.') - nothing of the
        real window is built, nothing asked; a second click lifts it. Without Tk (stand-ins): the message as before """
        from gui.guiMain.unread_note import RoleNoteWin
        attr = f'_role_note_{win_key}'
        win = _forget_dead(self, getattr(self, attr, None))
        if win is not None:
            win.lift()
            return
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        title = get_strTab(WINDOW_TITLES.get(win_key, 'win_need_admin_title'), POPT_CFG.get_guiCFG_language())
        try:
            setattr(self, attr, RoleNoteWin(self._gui_root, title))
        except (tk.TclError, AttributeError, TypeError) as ex:
            logger.debug(f'Window refused: no note window ({type(ex).__name__})')
            self._say_needs_admin()

    def _say_needs_admin(self):
        """ GUI-297: the window this login may not open - one message, no window """
        from tkinter import messagebox
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        lang = POPT_CFG.get_guiCFG_language()
        try:
            messagebox.showinfo(get_strTab('win_need_admin_title', lang), get_strTab('win_need_admin', lang),
                                parent=getattr(self._gui_root, 'main_win', None))
        except tk.TclError as ex:
            logger.debug(f'Window refused: no message ({type(ex).__name__})')

    def open_remote_gpio(self, peer: str = ''):
        """ R72 PRIO 106: the window "Fern-GPIO" with this peer chosen (right click in MH / UserDB); nothing is sent
        on the air (the peer's cached layout shows '?' until "Abfragen") """
        self.open_window('remote_gpio')
        win = _forget_dead(self, self.remote_gpio_win)
        if win is not None and peer and hasattr(win, 'select_peer'):
            win.select_peer(peer)
        return win

    def open_msg_center(self, folder: str = 'pms_in'):
        """ PRIO 86: the message center at a folder (side panel, 'open at ...') """
        self.open_window('pms_msg_center')
        win = self.MSG_Center_win
        if win is not None and hasattr(win, 'show'):
            win.show(folder)

    # UserDB
    def open_user_db_win(self, event=None, ent_key='', tab=''):
        """ tab 'rights': with the tab "Remote Rights" in front (R72, Settings > GPIO "Rights ...");
        'access': its page PRP / System-Web / Telnet access (R73, Settings > Remote GUI "Open user DB") """
        if self.userdb_win is not None:
            if hasattr(self.userdb_win, 'lift'):
                self.userdb_win.lift(ent_key)
        else:
            if not ent_key:
                # A15 (N165, R83): the snapshot 'channels' (no waiting query - 'channel' froze it ~0.5 s at 200 ms)
                row = channel_snap(self._gui_root, self._gui_root.channel_index)
                if row is not None:
                    ent_key = row['to_call']
            #self.main_win.update_idletasks()
            self.userdb_win = UserDB(self._gui_root, ent_key)
        if tab == 'rights' and hasattr(self.userdb_win, 'show_rights'):
            self.userdb_win.show_rights()
        elif tab == 'access' and hasattr(self.userdb_win, 'show_access'):
            self.userdb_win.show_access()

    # New Connection WIN
    def open_new_conn_win(self):
        self.open_window('new_conn')


    def open_MH_win(self):
        """MH WIN"""
        self._gui_root.reset_tracer_alarm()  # ??? PORTHANDLER set_tracerAlram ???
        core_call(self._gui_root, 'alarm.reset', name='dx')

        win = _forget_dead(self, self.mh_window)
        if hasattr(win, 'lift'):
            win.lift()
            return
        _build_window(self, 'mh', lambda: MHWin(self._gui_root))

    def open_BlockList_win(self):
        """ Call block list: now the "Calls" tab of the security window. """
        self.open_security_win('calls')

    def open_security_win(self, tab: str = ''):
        if not hasattr(self.security_win, 'lift'):
            SecurityGUI(self._gui_root, tab=tab)
            return
        self.security_win.lift()
        if tab:
            self.security_win.show(tab)

    def open_RoutingTab_win(self, area: str = '', key: str = '', select: str = '', sort: str = ''):
        # N131 M4: 'node' hidden - the module hint, as for the windows of open_window (menu key 'routing')
        if not hasattr(self.routingTab_win, 'lift') and self.module_hidden('routing', 'menu'):
            return
        if not hasattr(self.routingTab_win, 'lift'):
            with unread_note.watch(self._gui_root) as seen:        # GCV-20: its tabs are built here
                RoutingWindow(self._gui_root)       # over the facade only (NETROM-121)
            unread_note.mark(self.routingTab_win, seen, self._gui_root, whole=False)
        else:
            self.routingTab_win.lift()
        if area and hasattr(self.routingTab_win, 'show'):
            if sort:                    # PRIO 10 (P10-4): system schema router box -> destinations by locks
                self.routingTab_win.show(area, key, select=select, sort=sort)
            else:
                self.routingTab_win.show(area, key, select=select)

    def open_schema_detail(self, box_id: str):
        """PRIO 49: detail schema behind a box of the overall system (right-click menu); one window per kind."""
        from gui.schema.detail_win import DETAILS
        cls = DETAILS.get(box_id)
        if cls is None:
            return
        win = getattr(self, f'schema_detail_{cls.KIND}', None)
        if hasattr(win, 'lift'):
            win.lift()
            return
        cls(self._gui_root)

    def open_linkprobe_win(self, requests: bool = False):
        """ PRIO 112: requests, known measurers and blocked calls of the quiet link probe (L-); requests: that
            page in front """
        if not hasattr(self.linkprobe_win, 'lift'):
            from gui.routing.linkprobe_win import LinkProbeWin
            LinkProbeWin(self._gui_root)
        else:
            self.linkprobe_win.lift()
        if requests and hasattr(self.linkprobe_win, 'show_requests'):
            self.linkprobe_win.show_requests()

    def open_converse_win(self):
        """ Converse window: host links, destinations, users, statistics, trace (DEV-Converse) """
        if hasattr(self.converse_win, 'lift'):
            self.converse_win.lift()
            return
        from gui.converse_win.window import ConverseWin
        ConverseWin(self._gui_root)

    def open_converse_store_win(self):
        """ R73 (user): the stored converse user data (nick, personal text; local and from the host network) """
        win = self.converse_store_win
        if hasattr(win, 'lift'):
            win.deiconify()
            win.lift()
            return
        from gui.converse_win.user_store import ConverseUserStoreWin
        ConverseUserStoreWin(self._gui_root)

    # ================================
    # PRIO 65 D4: station monitor windows (gui/station_monitor/window.py)
    def open_station_monitor(self, call: str):
        """ window of this station (a second open lifts it); None without a call or with MAX_WINDOWS open
        (hint in the monitor instead) """
        from gui.station_monitor.model import clean_call, MAX_WINDOWS
        call = clean_call(str(call or '').strip().rstrip('*'))
        if not call:
            return None
        for key, win in list(self.station_monitors.items()):
            if not _win_alive(win):
                del self.station_monitors[key]
        win = self.station_monitors.get(call)
        if win is not None:
            win.deiconify()
            win.lift()
            return win
        if len(self.station_monitors) >= MAX_WINDOWS:
            from fnc.str_fnc import get_strTab
            from cfg.popt_config import POPT_CFG
            self._gui_root.sysMsg_to_monitor(
                get_strTab('sm_max', POPT_CFG.get_guiCFG_language()).format(MAX_WINDOWS))
            return None
        from gui.station_monitor.window import StationMonitorWin
        win = StationMonitorWin(self._gui_root, call)
        self.station_monitors[call] = win
        return win

    def feed_station_monitors(self, mon_buff) -> int:
        """ monitor tick, raw frames before port switches and the main filter; nothing without a window """
        if not self.station_monitors:
            return 0
        return self._station_monitors_do('feed', mon_buff)

    def _station_monitors_do(self, what: str, *args) -> int:
        """ win.tick() / win.feed(...) for every window: one broken window does not stop the others nor the
        rest of the tick (review DEV-Logs); windows that are gone leave the register """
        n = 0
        for call, win in list(self.station_monitors.items()):
            if not _win_alive(win):
                self.station_monitors.pop(call, None)
                continue
            try:
                n += getattr(win, what)(*args) or 0
            except Exception as ex:
                log_throttled(logger, logging.ERROR, f'station_monitor_{what}:{call}',
                              f"Station monitor {call}: {what} failed: {ex!r}", exc_info=True)
        return n

    # ================================
    def destroy_win(self):
        for win in list(self.station_monitors.values()):
            win.destroy_win()
        self.station_monitors.clear()
        for wn in [
            self.new_conn_win,
            *self.get_settings_windows(),
            self.mh_window,
            self.wx_window,
            self.port_stat_win,
            self.route_audit_win,
            self.planner_win,
            self.userdb_win,
            self.userDB_tree_win,
            self.aprs_mon_win,
            self.aprs_pn_msg_win,
            self.bbs_win,
            self.MSG_Center_win,
            self.addressbook_win,
            self.signature_win,
            self.bbs_files_win,
            self.newPMS_MSG_win,
            self.dualPortMon_win,
            self.routingTab_win,
            self.linkprobe_win,
            self.security_win,
            self.prp_admin_win,
            self.right_level_win,
            self.cmd_log_win,
            self.plot_export_win,
            self.mon_filter_win,
            self.qso_export_win,
            self.schema_win,
            self.schema_detail_circuits,
            self.schema_detail_converse,
            self.schema_detail_mcast,
            self.port_group_win,
            self.dama_diag_win,
            self.dx_mode_win,
            self.remote_gpio_win,
            self.converse_win,
            self.converse_store_win,
            self.mesh_chat_win,
            self.tnc_term_win,
        ]:
            if wn is None or not _alive(wn):
                continue            # never built or gone already: nothing to close (TclError at the end before)
            try:
                if hasattr(wn, 'destroy_win'):
                    wn.destroy_win()
                elif hasattr(wn, '_destroy_win'):   # older close name (APRS PN, PRP remote)
                    wn._destroy_win()
                if hasattr(wn, 'destroy'):
                    wn.destroy()
            except tk.TclError as ex:
                logger.warning(f"GUI: a window not closed cleanly at the end: {ex}")
        # Windows that stop their own threads/hand themselves to the win GC:
        # close only, no raw destroy() afterwards.
        for wn in (self.locator_calc_window, self.FileSend_win):
            close_toplevel(wn)
    # ================================


