import tkinter as tk
from tkinter import messagebox

from gui.gui_classes.f_keys import f_key_number, ftext_binds
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.os_fnc import is_linux
from fnc.str_fnc import get_strTab, zeilenumbruch_lines, zeilenumbruch
from gui.guiMsgBoxes import save_file_dialog, open_file_dialog
from gui.guiMain.incoming_mode import MENU_MODES
from gui.guiMain.guiMain_ViewMode import ACCEL_FULLSCREEN, ACCEL_MENUBAR
from gui.guiMain import menubar_model as mb
from gui import gui_modules
from gui.guiMain.frames import text_font, text_wrap
from gui.guiMain.ui_access import core_call, core_query, mirror_of, remote, snapshot, snapshot_pending



def module_menu_entries(utils) -> list:
    """ linkholder, send file and Priv of the input and QSO menus: only with their GUI module shown (N131 M2, the
    menu bar's action ids: tools / ft); asked when the menu opens. A plain function, not a method, so the menu
    builders always run it (also on a stand-in GuiUtilities); module_shown fails open. """
    t, mng = utils._getTabStr, utils._toplevelMng
    entries = (('linkholder', t('linkholder'), lambda: mng.open_settings_window('l_holder')),
               ('send_file', t('send_file'), lambda: mng.open_window('ft_send')),
               ('priv', 'Priv', lambda: utils._root_cl.do_priv()))
    return [('action', label, fnc) for action, label, fnc in entries if utils.module_shown('menu', action)]


# R81: the reason a greyed 'close GUI only' names (PoPT_GUI_Main(gui_only=...)) -> its text
GUI_ONLY_REASONS = {'no_console': 'gui_only_off_no_console', 'no_prompt': 'gui_only_off_no_prompt'}


AUTO_FWD_AGAIN_MS = 150     # BBS-303: bbs.state still being fetched from a remote core - asked again
AUTO_FWD_TRIES = 40         # ... at most this often (6 s), then as without a BBS


class GuiUtilities:
    def __init__(self, gui_root_cl):
        self._root_cl       = gui_root_cl
        # ===================================
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ===================================
        self._main_win  = gui_root_cl.main_win
        self._inp_txt   = gui_root_cl.inp_txt
        self._qso_txt   = gui_root_cl.qso_txt
        self._mon_txt   = gui_root_cl.mon_txt
        # ===================================
        self._guiChannels = gui_root_cl.guiChannels
        self._toplevelMng = gui_root_cl.toplevel_manager

    def _open_fwd_routes(self):
        """ BBS > FWD-Routen: the frame FWD-Routen in the route audit (PRIO 101 N177.4); the window FwdGraph is
            gone. A core without bbs.fwd_net: the frame says so in its status line """
        from gui.netmap.open import NET_FWD, open_in_route_audit
        open_in_route_audit(self._root_cl, NET_FWD)

    def _open_net_lagebild(self):
        """ Netz > Netz-Lagebild (PRIO 101 R71 B2): the route audit on the Lagebild frame, no own window """
        from gui.netmap.open import show_in_lagebild
        show_in_lagebild(self._root_cl)

    def _open_port_wizard(self):
        """ Settings > Port assistant (DEV-Wizard W2); imported late, the menu must not break without it. """
        try:
            from gui.wizard.port_app import open_port_wizard
            open_port_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Port wizard: {ex!r}', exc_info=True)

    def _open_beacon_wizard(self):
        """ Settings > Beacon assistant (DEV-Wizard W3); imported late like the port wizard. """
        try:
            from gui.wizard.beacon_app import open_beacon_wizard
            open_beacon_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Beacon wizard: {ex!r}', exc_info=True)

    def _open_aprs_wizard(self):
        """ Settings > APRS assistant (DEV-Wizard W4); imported late like the port wizard. """
        try:
            from gui.wizard.aprs_app import open_aprs_wizard
            open_aprs_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'APRS wizard: {ex!r}', exc_info=True)

    def _open_converse_wizard(self):
        """ Settings > Converse assistant (DEV-Wizard W15); imported late like the port wizard. """
        try:
            from gui.wizard.converse_app import open_converse_wizard
            open_converse_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Converse wizard: {ex!r}', exc_info=True)

    def _open_tnn_wizard(self):
        """ Settings > Switch from TNN (DEV-Wizard W17); imported late like the port wizard. """
        try:
            from gui.wizard.tnn_app import open_tnn_wizard
            open_tnn_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'TNN wizard: {ex!r}', exc_info=True)

    def _open_access_wizard(self):
        """ Settings > Access & passwords assistant (DEV-Wizard W5); imported late like the port wizard. """
        try:
            from gui.wizard.access_app import open_access_wizard
            open_access_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Access wizard: {ex!r}', exc_info=True)

    def _open_bbs_wizard(self):
        """ Settings > Mailbox assistant (DEV-Wizard W9); imported late like the port wizard. """
        try:
            from gui.wizard.bbs_app import open_bbs_wizard
            open_bbs_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'BBS wizard: {ex!r}', exc_info=True)

    def _open_fwd_wizard(self):
        """ Settings > Forward partner assistant (DEV-Wizard W7); imported late like the port wizard. """
        try:
            from gui.wizard.fwd_app import open_fwd_wizard
            open_fwd_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Forward wizard: {ex!r}', exc_info=True)

    def _open_node_wizard(self):
        """ Settings > Node assistant (DEV-Wizard W10); imported late like the port wizard. """
        try:
            from gui.wizard.node_app import open_node_wizard
            open_node_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'Node wizard: {ex!r}', exc_info=True)

    def _open_netrom_wizard(self):
        """ Settings > NET/ROM link assistant (DEV-Wizard W6); imported late like the port wizard. """
        try:
            from gui.wizard.netrom_app import open_netrom_wizard
            open_netrom_wizard(self._root_cl)
        except Exception as ex:
            logger.error(f'NET/ROM link wizard: {ex!r}', exc_info=True)

    def _open_setup_center(self):
        """ Settings > Setup & assistants (DEV-Wizard S9): assistants + setup check. """
        try:
            from gui.wizard.center_app import open_setup_center
            open_setup_center(self._root_cl)
        except Exception as ex:
            logger.error(f'Setup center: {ex!r}', exc_info=True)

    def _open_modules(self):
        """ Settings > Modules … (N131 M3): which GUI modules are shown """
        try:
            from gui.wizard.modules_app import open_modules_window
            open_modules_window(self._root_cl)
        except Exception as ex:
            logger.error(f'Modules window: {ex!r}', exc_info=True)

    # ===================================
    # Main Menu Bar
    @staticmethod
    def modules_cfg():
        """ N131: the modules shown (gui_cfg_modules in the GUI config; missing = 'all') """
        from gui.guiMain.module_hint import modules_cfg
        return modules_cfg()

    def module_shown(self, kind: str, key: str) -> bool:
        """ N131: is this GUI part shown? Fail open: without a readable config everything is ('all') """
        try:
            return bool(gui_modules.is_on(kind, key, self.modules_cfg()))
        except Exception as ex:
            logger.debug(f'GUI modules: {kind} {key}: {ex!r}')
            return True

    def init_menubar(self):
        """ PRIO 11: the menu bar from gui/guiMain/menubar_model.MENUBAR; N131 M1: only the entries of the modules
        shown, built anew when they change (the old bar is destroyed; the view mode gets it through its getter) """
        old = getattr(self, 'menubar', None)
        menubar = tk.Menu(self._main_win, tearoff=False)
        self._main_win.config(menu=menubar)
        self.menubar = menubar              # G6: the view mode hides/shows it
        actions = self._menu_actions()
        view_mode = getattr(self._root_cl, 'view_mode', None)
        admin_idx = {}
        cfg = self.modules_cfg()
        far = remote(self._root_cl)
        bar = mb.shown_menubar(lambda action: gui_modules.is_on('menu', action, cfg) and mb.for_window(action, far))
        heads = [head for head, _items in bar]
        under = dict(zip(heads, mb.underlines(heads, [mb.label(h, self._getTabStr) for h in heads])))
        for head, items in bar:
            menu = tk.Menu(menubar, tearoff=False)
            for item in items:
                if item is mb.SEP:
                    menu.add_separator()
                elif item == mb.CHECK_VIEW:
                    if view_mode is None:
                        continue
                    # G6: full screen / menu bar (see gui/guiMain/guiMain_ViewMode.py)
                    menu.add_separator()
                    menu.add_checkbutton(label=self._getTabStr('view_fullscreen'), accelerator=ACCEL_FULLSCREEN,
                                         variable=view_mode.fullscreen_var, command=view_mode.apply_menu_vars)
                    menu.add_checkbutton(label=self._getTabStr('view_menubar'), accelerator=ACCEL_MENUBAR,
                                         variable=view_mode.menubar_var, command=view_mode.apply_menu_vars)
                else:
                    key, action = item[0], item[1]
                    if not mb.available(action):
                        continue
                    if action == mb.GUI_ONLY:
                        self._add_gui_only_entry(menu, actions[action])
                        continue
                    if action in mb.CHECK_ACTIONS:
                        menu.add_checkbutton(label=mb.label(key, self._getTabStr), command=actions[action],
                                             variable=self._check_var(action))
                        continue
                    menu.add_command(label=mb.label(key, self._getTabStr), command=actions[action],
                                     accelerator=item[2] if len(item) > 2 else '')
                    if action in (mb.RESTART, mb.REMOTE_SWITCH):
                        index = menu.index('end')
                        self._chain_postcommand(menu, lambda m=menu, i=index: self._restart_entry_state(m, i))
                    elif action == mb.REMOTE_BACK:
                        index = menu.index('end')
                        self._chain_postcommand(menu, lambda m=menu, i=index: self._back_entry_label(m, i))
                    elif action == mb.REMOTE_RELEASE:
                        index = menu.index('end')
                        self._release_entry_state(menu, index)
                        self._chain_postcommand(menu, lambda m=menu, i=index: self._release_entry_state(m, i))
                    elif action == mb.REMOTE_RECONNECT:
                        index = menu.index('end')
                        self._reconnect_entry_state(menu, index)
                        self._chain_postcommand(menu, lambda m=menu, i=index: self._reconnect_entry_state(m, i))
                    elif action in mb.ADMIN_ONLY:
                        admin_idx.setdefault(menu, []).append(menu.index('end'))
            if menu in admin_idx:
                self._chain_postcommand(menu, lambda m=menu, ix=tuple(admin_idx[menu]): self._admin_entry_state(m, ix))
            menubar.add_cascade(label=mb.label(head, self._getTabStr), menu=menu, underline=under[head])
        if old is not None:
            try:
                old.destroy()
            except tk.TclError:
                pass
        view_mode = getattr(self._root_cl, 'view_mode', None)
        if old is not None and view_mode is not None and not view_mode.menubar_var.get():
            self._main_win.config(menu='')      # the menu bar was off: the new one stays off

    # ------------------------------------------------------------------ R81: close the GUI only
    def _add_gui_only_entry(self, menu, command):
        """ PLAN-HEADLESS>GUI-18: 'ok' active; else greyed, the reason in the label (a disabled menu entry shows
        no tooltip on every system) - also without a value (a start without the console loop: nothing to come back
        to). Missing in a remote GUI: menubar_model.LOCAL_WINDOW_ONLY """
        value = getattr(self._root_cl, 'gui_only', None)
        if value == 'ok':
            menu.add_command(label=self._getTabStr('gui_only_quit'), command=command)
            return
        key = GUI_ONLY_REASONS.get(value if isinstance(value, str) else '', 'gui_only_off_no_console')
        menu.add_command(label=self._getTabStr(key), command=command, state='disabled')

    # ------------------------------------------------------------------ R43 (CORE>GUI-19): restart PoPT
    def _core_can_restart(self) -> bool:
        """ S2: snapshot core_state (no snapshot yet or refused: no restart from here) """
        state = snapshot(self._root_cl, 'core_state') or {}
        return bool(state.get('can_restart', False))

    def _restart_entry_state(self, menu, index):
        """ checked when the menu opens, not when it is built """
        try:
            menu.entryconfigure(index, state='normal' if self._core_can_restart() else 'disabled')
        except tk.TclError:
            pass                        # menu gone (window closing)

    @staticmethod
    def _chain_postcommand(menu, fnc):
        """ add fnc to the menu's postcommand (a Python callable already there runs first) """
        old = getattr(menu, '_popt_post', None)

        def both():
            if old is not None:
                old()
            fnc()
        menu._popt_post = both
        menu.configure(postcommand=both)

    def _is_admin(self) -> bool:
        """ R65: the local GUI's UI client has the role admin (sysop) """
        client = getattr(self._root_cl, 'ui_client', None)
        return getattr(client, 'role', '') == 'admin'

    def _admin_entry_state(self, menu, indexes):
        """ R65: admin-only entries greyed for another role, checked when the menu opens """
        state = 'normal' if self._is_admin() else 'disabled'
        for index in indexes:
            try:
                menu.entryconfigure(index, state=state)
            except tk.TclError:
                pass                    # menu gone (window closing)

    def _open_uds_partners(self):
        """ R65 (DEV-UserDB): the UserDB sync window on its partner list; nothing without the role admin """
        if not self._is_admin():
            return None
        from gui.UserDB.guiUserDBsync import open_sync_window
        return open_sync_window(self._root_cl)

    def _open_remote_gui(self):
        """ R71 (GUI-437): the remote GUI as a second process (PoPT --remote); this PoPT and its core run on """
        from gui.remote_connect.remote_launch import launch
        if launch():
            return True
        from tkinter import messagebox
        messagebox.showerror(self._getTabStr('rcon_title'), self._getTabStr('rcon_launch_failed'),
                             parent=self._root_cl.main_win)
        return False

    # ------------------------------------------------------------------ N200: local station / remote session
    def _check_var(self, action):
        """ the BooleanVar of a checkbutton entry (mb.CHECK_ACTIONS), kept over a rebuild of the menu bar """
        held = self.__dict__.setdefault('_menu_check_vars', {})
        if action not in held:
            if action in self._WRAP_KEYS:
                value = text_wrap.is_on(self._WRAP_KEYS[action])
            else:
                value = bool(self._start_store().setting('start_choice'))
            held[action] = tk.BooleanVar(self._main_win, value=value)
        return held[action]

    _WRAP_KEYS = {mb.QSO_WRAP: text_wrap.QSO_KEY, mb.MON_WRAP: text_wrap.MON_KEY}

    def _wrap_toggled(self, action):
        """ PRIO 184 (rest a): the menu switch of the QSO / monitor line wrap """
        text_wrap.set_on(self._root_cl, self._WRAP_KEYS[action], self._check_var(action).get())

    def wrap_vars_follow(self):
        """ the menu switches show the values after the settings page saved them """
        for action, key in self._WRAP_KEYS.items():
            var = self.__dict__.get('_menu_check_vars', {}).get(action)
            if var is not None:
                var.set(text_wrap.is_on(key))

    @staticmethod
    def _start_store():
        from gui.remote_connect.connect_model import ProfileStore
        store = ProfileStore()
        store.load()
        return store

    def _start_show_toggled(self):
        """ menu checkbutton: the start choice at a start of PoPT on this computer (remote_gui.json) """
        var = self._check_var(mb.START_SHOW)
        store = self._start_store()
        store.set_setting('start_choice', bool(var.get()))
        try:
            store.save()
        except OSError as ex:
            logger.warning(f'Start choice: setting not kept ({type(ex).__name__})')
            var.set(bool(store.setting('start_choice')))

    def _remote_switch(self):
        """ end this station (as Quit: data saved, ports and links closed) and start PoPT again with the start
        choice on the remote login. Asks first with a warning (default Cancel); as a service only says why not """
        from gui.remote_connect.start_choice import blocked_start, under_service
        title = self._getTabStr('rcon_switch_title')
        if under_service():
            messagebox.showinfo(title, self._getTabStr('rcon_switch_service'), parent=self._main_win)
            return False
        if blocked_start():
            messagebox.showinfo(title, self._getTabStr('rcon_switch_blocked'), parent=self._main_win)
            return False
        if not self._core_can_restart():
            return False
        from gui.guiMain.quit_ask import active_connections
        text = self._getTabStr('rcon_switch_ask').format(active_connections(self._root_cl))
        if not messagebox.askokcancel(title, text, icon='warning', default='cancel', parent=self._main_win):
            return False
        if not core_call(self._root_cl, 'core.restart', remote=True):
            messagebox.showerror(title, self._getTabStr('restart_failed'), parent=self._main_win)
            return False
        return True

    @staticmethod
    def _local_runs() -> bool:
        from gui.remote_connect.remote_start import local_runs
        return local_runs()

    def _back_entry_label(self, menu, index):
        """ a local station runs already (this window came from its menu): the entry only ends the session """
        key = 'rcon_back_close' if self._local_runs() else 'rcon_back_local'
        try:
            menu.entryconfigure(index, label=self._getTabStr(key))
        except tk.TclError:
            pass                        # menu gone (window closing)

    def _release_entry_state(self, menu, index):
        """ R83 GCV-4: active for an admin with gui.remote_system; else grey, the reason in the label (no tooltip on
        a disabled menu entry on every system) - checked when the menu opens """
        from gui.remote_connect.port_release import allowed, entry_key
        admin, system = allowed(self._root_cl)
        key = entry_key(admin, system)
        try:
            menu.entryconfigure(index, label=self._getTabStr(key),
                                state='normal' if key == 'port_release_menu' else 'disabled')
        except tk.TclError:
            pass                        # menu gone (window closing)

    def _reconnect_entry_state(self, menu, index):
        """ R83 GUI-2-176: active only while the login is gone (the label says 'connected' otherwise) """
        from gui.remote_connect.remote_link import is_lost
        lost = is_lost(self._root_cl)
        try:
            menu.entryconfigure(index, label=self._getTabStr('rcon_reconnect' if lost else 'rcon_reconnect_off'),
                                state='normal' if lost else 'disabled')
        except tk.TclError:
            pass                        # menu gone (window closing)

    def _reconnect(self):
        """ R83 GUI-2-176: the password dialog on the same client (remote_link.reconnect) """
        link = getattr(self._root_cl, 'remote_link', None)
        return link.reconnect() if link is not None else None

    def _remote_back_local(self):
        """ remote window: log out and close (nothing to lose, no question); without a local station PoPT then
        starts this station (remote_start.back_local -> RESTART_RC -> --start-local) """
        if not self._local_runs():
            from gui.remote_connect.remote_start import back_local
            back_local()
        self._root_cl._destroy_win()
        return True

    def _restart_popt(self):
        """ ask (default No), then the core ends PoPT normally and starts it again; the window closes on the
        usual way (check_stop_request). The audit entry is written by the core. """
        if not self._core_can_restart():
            return
        if not messagebox.askyesno(self._getTabStr('restart_popt').strip(' …'), self._getTabStr('restart_ask'),
                                   default='no', parent=self._main_win):
            return
        # S2: command core.restart (admin; the core writes the audit entry). Refused at once: the error as before
        if not core_call(self._root_cl, 'core.restart'):
            messagebox.showerror(self._getTabStr('restart_popt').strip(' …'), self._getTabStr('restart_failed'),
                                 parent=self._main_win)

    def _menu_actions(self) -> dict:
        """ action id of menubar_model -> callable (every id of MENUBAR must be here, see the test) """
        tm = self._toplevelMng
        win = tm.open_window
        sett = tm.open_settings_window
        return {
            'new_conn':              tm.open_new_conn_win,
            'disconnect':            self._root_cl.disco_conn,
            'disconnect_all':        self._root_cl.disco_all,
            'sysop_msg_all':         self._root_cl.open_sysop_msg,
            # R43: the global incoming mode of the security center (gui/guiMain/incoming_mode.py)
            'port_unblock_all':      lambda: self._root_cl.set_incoming_mode(MENU_MODES['port_unblock_all']),
            'port_block_ignore_all': lambda: self._root_cl.set_incoming_mode(MENU_MODES['port_block_ignore_all']),
            'port_block_reject_all': lambda: self._root_cl.set_incoming_mode(MENU_MODES['port_block_reject_all']),
            'quit':                  self._root_cl.quit_popt,
            mb.RESTART:              self._restart_popt,                        # R43 CORE>GUI-19
            mb.GUI_ONLY:             self._root_cl.close_gui_only,              # R81 PLAN-HEADLESS>GUI-18
            'uds_partners':          self._open_uds_partners,                   # R65 DEV-UserDB, admin only
            'remote_connect':        self._open_remote_gui,                     # R71 GUI-437: PoPT --remote
            mb.REMOTE_SWITCH:        self._remote_switch,                       # N200
            mb.REMOTE_BACK:          self._remote_back_local,                   # N200
            mb.REMOTE_RELEASE:       self._root_cl.open_port_release,           # R83 GCV-4
            mb.REMOTE_RECONNECT:     self._reconnect,                           # R83 GUI-2-176
            mb.START_SHOW:           self._start_show_toggled,                  # N200
            mb.QSO_WRAP:             lambda: self._wrap_toggled(mb.QSO_WRAP),   # PRIO 184 (rest a)
            mb.MON_WRAP:             lambda: self._wrap_toggled(mb.MON_WRAP),
            'copy':                  self._copy_select,
            'paste':                 self._clipboard_past,
            'paste_from_file':       self._insert_fm_file,
            'save_qso':              self._save_to_file,
            'qso_export':            lambda: win('qso_export'),                 # G8b
            'save_monitor':          self._save_monitor_to_file,
            'clear_qso':             self._guiChannels.clear_channel_vars,
            'clear_monitor':         self._clear_monitor_data,
            'clear_all_qso':         self._guiChannels.clear_all_Channel_vars,
            'show_monitor':          lambda: self._root_cl.switch_channel(0),   # like F12
            'monitor_filter':        lambda: win('mon_filter'),                 # GUI-71
            'font_bigger':           self._increase_textsize,
            'font_smaller':          self._decrease_textsize,
            'mh':                    tm.open_MH_win,
            'user_db':               lambda: tm.open_user_db_win(),
            'user_db_tree':          lambda: win('userDB_tree'),
            'locator_calc':          lambda: win('locator_calc'),
            'routing':               lambda: tm.open_RoutingTab_win(),
            'system_schema':         lambda: win('system_schema'),              # SY2
            'converse_win':          lambda: tm.open_converse_win(),            # DEV-Converse window
            'statistic':             lambda: win('PortStat'),
            'planner':               lambda: win('planner'),                    # PRIO 69 S4 (DEV-Scheduler)
            'route_audit':           lambda: win('route_audit'),                # PRIO 73 (DEV-Statistik)
            'net_lagebild':          self._open_net_lagebild,                   # PRIO 101 R71 B2
            'port_group_monitor':    lambda: win('dualPort_monitor'),
            'prp_admin':             lambda: win('prp_admin'),
            'mesh_chat':             lambda: win('mesh_chat'),                  # Meshtastic console
            'ft_manager':            lambda: sett('ft_manager'),
            'send_file':             lambda: win('ft_send'),
            'linkholder':            lambda: sett('l_holder'),
            'pipe_tool':             lambda: sett('pipe_sett'),
            'priv':                  lambda: sett('priv_win'),
            'tnc_terminal':          lambda: win('tnc_term'),                   # TNC2-EMU terminal (DEV-TNC)
            'aprs_monitor':          lambda: win('aprs_mon'),
            'wx_stations':           lambda: win('wx_win'),
            'aprs_private_msg':      lambda: win('aprs_msg'),
            'aprs_settings':         lambda: sett('aprs_sett'),
            'bbs_new_msg':           lambda: win('pms_new_msg'),
            'bbs_msg_center':        lambda: win('pms_msg_center'),
            'bbs_signatures':        lambda: win('pms_signatures'),             # PRIO 86 M5 (GUI-170)
            'bbs_files':             lambda: win('pms_files'),                  # PRIO 88 stage 5 (GUI-201)
            'bbs_window':            lambda: win('bbs_window'),                 # PRIO 120 (DEV-BBS)
            'bbs_fwd_queue':         lambda: win('pms_fwq_q'),
            'bbs_fwd_routes':        self._open_fwd_routes,                     # PRIO 101 N177.4
            'bbs_auto_fwd':          self._do_pms_autoFWD,
            'bbs_settings':          lambda: sett('pms_all_sett'),
            'settings':              lambda: sett('all_sett'),
            'setup_center':          self._open_setup_center,
            'modules':               self._open_modules,
            'wizard_port':           self._open_port_wizard,
            'wizard_beacon':         self._open_beacon_wizard,
            'wizard_aprs':           self._open_aprs_wizard,
            'wizard_node':           self._open_node_wizard,
            'wizard_netrom':         self._open_netrom_wizard,
            'wizard_converse':       self._open_converse_wizard,
            'wizard_bbs':            self._open_bbs_wizard,
            'wizard_fwd':            self._open_fwd_wizard,
            'wizard_access':         self._open_access_wizard,
            'wizard_tnn':            self._open_tnn_wizard,
            'port_group':            lambda: win('port_group'),                 # PRIO 12 / PG-4
            'dama_diag':             lambda: win('dama_diag'),                  # PRIO 46
            'dx_mode':               lambda: win('dx_mode'),                    # PRIO 53 (DEV-Plan-Automation)
            'remote_gpio':           lambda: win('remote_gpio'),                # R72 PRIO 106 (DEV-GUI-2)
            'right_level_editor':    lambda: win('right_level_editor'),
            'cmd_log':               lambda: win('cmd_log'),                    # PRIO 184 (rest c)
            'plot_export':           lambda: win('plot_export'),                # PRIO 184 (rest e)
            'security':              lambda: tm.open_security_win(),            # tab Calls: was 'Block List'
            'keybinds':              lambda: sett('keybinds'),
            'about':                 lambda: sett('about'),
            'coffee':                lambda: self._root_cl.kaffee(),
        }

    # ===================================
    # R-Click Menu
    def init_r_click_men(self):
        """PRIO 67: the menus of input, QSO and monitor text as object menus (guiCL_object_menu; the
        entries and their order are unchanged, the texts follow a language switch)"""
        from gui.gui_classes.guiCL_object_menu import ObjectMenu
        self._r_click_menus = [ObjectMenu(widget, items_of, lambda label: label)
                               for widget, items_of in ((self._inp_txt, self._inp_menu_entries),
                                                        (self._qso_txt, self._qso_menu_entries),
                                                        (self._mon_txt, self._mon_menu_entries))]

    def _inp_menu_entries(self, _target=None) -> list:
        t, mng = self._getTabStr, self._toplevelMng
        ftext = [('action', f'F{i}', lambda i=i: self._insert_ftext_fm_menu(i)) for i in range(1, 13)]
        return [('action', t('cut'), self._cut_select),
                ('action', t('copy'), self._copy_select),
                ('action', t('past'), self._clipboard_past),
                ('action', t('select_all'), self._select_all),
                ('sep',),
                ('action', t('past_f_file'), self._insert_fm_file),
                ('sep',),
                ('cascade', 'F-Text', ftext),
                ('sep',),
                ] + module_menu_entries(self) + [
                ('sep',),
                ('action', t('user_db'), lambda: mng.open_user_db_win()),
                ('sep',),
                ('action', t('clean_prescription_win'), self._clear_inpWin)] + self._menubar_check_entries()

    def _qso_menu_entries(self, _target=None) -> list:
        t, mng = self._getTabStr, self._toplevelMng
        return [('action', t('send_selected'), self._send_selected),
                ('sep',),
                ('action', t('copy'), self._copy_select),
                ('action', t('save_qso_to_file'), self._save_to_file),
                ('action', t('qexp_menu'), lambda: mng.open_window('qso_export')),           # G8b
                ('sep',),
                ] + module_menu_entries(self) + [
                ('sep',),
                ('action', t('user_db'), lambda: mng.open_user_db_win()),
                ('sep',)] + self._qso_comp_entries() + [
                ('sep',),
                ('action', t('clean_just_qso_win'), self._clear_qsoWin)] + self._menubar_check_entries()

    def _qso_comp_entries(self) -> list:
        """R64 PRIO 92: compression of the channel's connection and User-DB sync (gui/guiMain/qso_comp_menu.py)"""
        from gui.guiMain.qso_comp_menu import QsoCompMenu
        return QsoCompMenu(self._root_cl, self._getTabStr).entries(self._root_cl.channel_index)

    def _mon_menu_entries(self, _target=None) -> list:
        t = self._getTabStr
        return [('action', t('copy'), self._copy_select),
                ('action', t('save_mon_to_file'), self._save_monitor_to_file),
                ('sep',),
                ('action', t('clean_mon_win'), self._clear_monitor_data)] + self._menubar_check_entries()

    def _menubar_check_entries(self) -> list:
        """GUI-31: the hidden menu bar can be brought back with the mouse too (not only Ctrl+F11)"""
        view_mode = getattr(self._root_cl, 'view_mode', None)
        if view_mode is None:
            return []
        return [('sep',), ('check', self._getTabStr('view_menubar'), view_mode.menubar_var,
                           view_mode.apply_menu_vars, ACCEL_MENUBAR)]

    # ===================================
    # Keybindings
    def set_binds(self):
        self._inp_txt.bind("<ButtonRelease-1>", self._on_click_inp_txt)
        self._inp_txt.bind("<KeyRelease>", self._on_key_release_inp_txt)

    def set_keybinds(self):
        self._main_win.unbind("<Key-F10>")
        self._main_win.unbind("<KeyPress-F10>")
        # self.main_win.bind("<KeyPress>",lambda event: self.callback(event))
        # lambda event: print(f"{event.keysym} - {event.keycode}\n {type(event.keysym)} - {type(event.keycode)}
        #####################
        # F-TEXT
        for seq in ftext_binds():               # F1-F12 on every platform (P10); R83-1 C7: Shift-F10 no menu
            self._main_win.bind(seq, lambda event: (self._insert_ftext(event), 'break')[1])
        #####################
        # R83-1 C7 (KOORDINATION>CORE-347/348): the channel keys end the key event ('break'). Tk's class 'all'
        # binds F10 to the menu bar (tk::FirstMenu, X11 and Windows): F10 opened the top menu instead of
        # channel 10. The window's own binding comes before 'all' in every widget's bindtags (input, QSO, ...)
        self._main_win.bind('<F1>',             lambda event: self._channel_key(1))
        self._main_win.bind('<F2>',             lambda event: self._channel_key(2))
        self._main_win.bind('<F3>',             lambda event: self._channel_key(3))
        self._main_win.bind('<F4>',             lambda event: self._channel_key(4))
        self._main_win.bind('<F5>',             lambda event: self._channel_key(5))
        self._main_win.bind('<F6>',             lambda event: self._channel_key(6))
        self._main_win.bind('<F7>',             lambda event: self._channel_key(7))
        self._main_win.bind('<F8>',             lambda event: self._channel_key(8))
        self._main_win.bind('<F9>',             lambda event: self._channel_key(9))
        self._main_win.bind('<F10>',            lambda event: self._channel_key(10))
        self._main_win.bind('<F12>',            lambda event: self._channel_key(0))
        self._main_win.bind('<Return>',                 self._root_cl.snd_text)
        self._main_win.bind('<KeyRelease-Return>',      self._release_return)
        self._main_win.bind('<Shift-KeyPress-Return>',  self._shift_return)
        self._main_win.bind('<KeyRelease-Left>',        self._arrow_keys)
        self._main_win.bind('<KeyRelease-Right>',       self._arrow_keys)
        self._main_win.bind('<KeyRelease-Up>',          self._arrow_keys)
        self._main_win.bind('<KeyRelease-Down>',        self._arrow_keys)
        # self.main_win.bind('<KP_Enter>', self.snd_text)
        self._main_win.bind('<Alt-c>',          lambda event: self._toplevelMng.open_new_conn_win())
        self._main_win.bind('<Escape>',         lambda event: self._toplevelMng.open_new_conn_win())
        self._main_win.bind('<Alt-d>',          lambda event: self._root_cl.disco_conn())
        self._main_win.bind('<Control-c>',      lambda event: self._copy_select())
        #self.main_win.bind('<Control-v>',      lambda event: self._clipboard_past())
        self._main_win.bind('<Control-x>',      lambda event: self._cut_select())
        # self.main_win.bind('<Control-v>',     lambda event: self.clipboard_past())
        self._main_win.bind('<Control-a>',      lambda event: self._select_all())
        # GUI-92: the other fields select their own text (guiCL_text_menu); the input keeps its own select-all
        self._inp_txt.bind('<Control-a>',       lambda event: (self._select_all(), 'break')[1])
        # KOORDINATION>GUI-307: Ctrl-Z sends 0x1A (end of a mail text); Control, also on macOS (not Cmd-Z)
        for seq in ('<Control-z>', '<Control-Z>'):
            self._inp_txt.bind(seq, lambda event: self._root_cl.send_ctrl_z())
        self._main_win.bind('<Control-plus>',   lambda event: self._increase_textsize())
        self._main_win.bind('<Control-minus>',  lambda event: self._decrease_textsize())
        # self.main_win.bind('<Control-Right>', lambda event: self._text_win_bigger())
        # self.main_win.bind('<Control-Left>',  lambda event: self._text_win_smaller())

        self._main_win.bind('<Key>',            lambda event: self._any_key(event))

    # ===================================
    # Keybindings - Helper
    def _channel_key(self, ch: int):
        """ F1-F10 / F12: the channel; 'break' - no other binding of the key (Tk 'all': F10 = menu bar) """
        self._root_cl.switch_channel(ch)
        return 'break'

    def _any_key(self, event: tk.Event):
        # Numpad Enter by its keysym (P10): keycode 104 is KP_Enter only on X11 - on Windows it is Numpad 8, which
        # sent the line instead of typing an 8. Windows reports Numpad Enter as 'Return' (the Return binding).
        if getattr(event, 'keysym', '') == 'KP_Enter':
            self._inp_txt.insert(tk.INSERT, '\n')
            self._root_cl.snd_text(event)

    def _arrow_keys(self, event=None):
        self._on_click_inp_txt()

    def _shift_return(self, event=None):
        pass

    def _release_return(self, event=None):
        pass

    def _on_click_inp_txt(self, event=None):
        self._inp_txt.tag_add('send', 0.0, tk.END)
        ind = str(int(float(self._inp_txt.index(tk.INSERT)))) + '.0'
        self._inp_txt.tag_remove('send', ind, tk.INSERT)
        ch_vars = self._root_cl.get_ch_var(ch_index=self._root_cl.channel_index)
        ch_vars.input_win_index = ind

    def _on_key_release_inp_txt(self, event=None):
        share = getattr(self._root_cl, 'pre_share', None)
        if share is not None:
            share.typed(self._root_cl.channel_index)        # A12 / PRIO 169 b: written 2 s after the last key
        ind = str(int(float(self._inp_txt.index(tk.INSERT)))) + '.0'
        old_text = self._inp_txt.get(ind, self._inp_txt.index(tk.INSERT))
        text = zeilenumbruch(old_text)
        if old_text == text:
            self._inp_txt.tag_remove('send', ind, tk.INSERT)
            return
        self._inp_txt.delete(ind, self._inp_txt.index(tk.INSERT))
        self._inp_txt.insert(tk.INSERT, text)
        self._inp_txt.tag_remove('send', ind, tk.INSERT)
    # == Helper =========================
    # Clipboard Stuff
    def _copy_select(self):
        if self._qso_txt.tag_ranges("sel"):
            self._main_win.clipboard_clear()
            self._main_win.clipboard_append(self._qso_txt.selection_get())
            self._qso_txt.tag_remove(tk.SEL, "1.0", tk.END)
        elif self._inp_txt.tag_ranges("sel"):
            self._main_win.clipboard_clear()
            self._main_win.clipboard_append(self._inp_txt.selection_get())
            self._inp_txt.tag_remove(tk.SEL, "1.0", tk.END)
        elif self._mon_txt.tag_ranges("sel"):
            self._main_win.clipboard_clear()
            self._main_win.clipboard_append(self._mon_txt.selection_get())
            self._mon_txt.tag_remove(tk.SEL, "1.0", tk.END)
        else:
            return
        self._focus_back()

    def _focus_back(self):
        """ R73 (user): after copy / cut the cursor goes back into the input (gui/guiMain/input_focus) """
        focus = getattr(self._root_cl, 'input_focus', None)
        if focus is not None:
            focus.after_copy()

    def _cut_select(self):
        if self._inp_txt.tag_ranges("sel"):
            self._main_win.clipboard_clear()
            self._main_win.clipboard_append(self._inp_txt.selection_get())
            self._inp_txt.delete('sel.first', 'sel.last')
            self._inp_txt.see(tk.INSERT)
        self._focus_back()

    def _clipboard_past(self):
        try:
            clp_brd = self._main_win.clipboard_get()
        except tk.TclError:
            logger.warning("GuiUtilities: TclError Clipboard no STR")
            return

        if clp_brd:
            self._inp_txt.insert(tk.INSERT, clp_brd)
            self._inp_txt.see(tk.INSERT)

    def _select_all(self):
        self._inp_txt.tag_remove("send", "1.0", tk.END)
        self._inp_txt.tag_add(tk.SEL, "1.0", tk.END)
        self._inp_txt.mark_set(tk.INSERT, "1.0")  # Setzt den Cursor an den Anfang
        self._inp_txt.see(tk.INSERT)  #

    def _send_selected(self):
        if not self._root_cl.channel_index:
            return
        if not self._qso_txt.tag_ranges("sel"):
            return
        selected_text = self._qso_txt.selection_get()
        selected_text += '\n'
        #self._inp_txt.tag_remove('send', '0.0', 'end')
        self._inp_txt.insert('insert', '\n')
        #ind = self._inp_txt.index(tk.INSERT)
        ch_vars = self._root_cl.get_ch_var(ch_index=self._root_cl.channel_index)
        ch_vars.input_win_index = str(self._inp_txt.index(tk.INSERT))
        self._inp_txt.insert('insert', selected_text)
        #self._inp_txt.tag_add('send', ind, str(self._inp_txt.index(tk.INSERT)))
        self._root_cl.snd_text()
        self._qso_txt.tag_remove(tk.SEL, "1.0", tk.END)
        self._inp_txt.tag_remove('send', "0.0", str(self._inp_txt.index('end')))
        self._inp_txt.tag_add('send', "0.0", str(self._inp_txt.index('end')))

    # ===================================
    # Pre-write Text Stuff
    def _insert_fm_file(self):
        data = open_file_dialog(self._main_win)
        if not data:
            return
        ch_enc = self._root_cl.stat_info_encoding_var.get()
        if not ch_enc:
            data = data.decode('UTF-8', 'ignore')
        else:
            data = data.decode(ch_enc, 'ignore')
        data = zeilenumbruch_lines(data)
        self._inp_txt.insert(tk.INSERT, data)
        self._see_end_inp_win()
        return

    def _save_to_file(self):
        data = self._qso_txt.get('1.0', tk.END)
        # FIXME Codec : UnicodeEncodeError: 'latin-1' codec can't encode characters in position 1090-1097: ordinal not in range(256)
        save_file_dialog(data, self._main_win)

    # ===================================
    # Monitor Text Stuff
    def _clear_monitor_data(self):
        self._mon_txt.configure(state='normal')
        self._mon_txt.delete('1.0', tk.END)
        self._mon_txt.configure(state='disabled')

    def _save_monitor_to_file(self):
        data = self._mon_txt.get('1.0', tk.END)
        # FIXME Codec : UnicodeEncodeError: 'latin-1' codec can't encode characters in position 1090-1097: ordinal not in range(256)
        save_file_dialog(data)

    # ===================================
    # F-Text
    def _insert_ftext_fm_menu(self, f_nr: int):
        try:
            text, enc = mirror_of(self._root_cl).get_f_text_fm_id(f_id=f_nr)
        except ValueError:
            return
        if not text:
            return
        ch_enc = self._root_cl.stat_info_encoding_var.get()
        if any((ch_enc == enc, not ch_enc)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(ch_enc, 'ignore')
        text = self._expand_vars(text)
        text = zeilenumbruch_lines(text)
        self._root_cl.inp_txt.insert(tk.INSERT, text)
        self._see_end_inp_win()
        return

    def _expand_vars(self, text: str) -> str:
        """ S2: the $ variables of a macro text for the window's channel (query text.expand); refused: as typed """
        got = core_query(self._root_cl, 'text.expand', text=text, ch_id=int(self._root_cl.channel_index or 0))
        return got if isinstance(got, str) else text

    def _insert_ftext(self, event=None):
        fi = f_key_number(event, linux=is_linux())     # keysym, on every platform (P10)
        if fi is None:
            return
        try:
            text, enc = mirror_of(self._root_cl).get_f_text_fm_id(f_id=fi)
        except ValueError:
            return
        if not text:
            return
        ch_enc = self._root_cl.stat_info_encoding_var.get()
        if any((ch_enc == enc, not ch_enc)):
            text = text.decode(enc, 'ignore')
        else:
            text = text.decode(ch_enc, 'ignore')
        text = self._expand_vars(text)
        text = zeilenumbruch_lines(text)
        self._inp_txt.insert(tk.INSERT, text)
        self._see_end_inp_win()
        return
    # ===================================
    def _clear_inpWin(self):
        self._inp_txt.delete('1.0', tk.END)
        # del self._channel_vars[self.channel_index]
        chVars = self._root_cl.channel_vars[self._root_cl.channel_index]
        chVars.input_win                = ''
        chVars.input_win_tags           = {}
        chVars.input_win_index          = '1.0'
        chVars.input_win_cursor_index   = tk.INSERT

    def _clear_qsoWin(self):
        self._qso_txt.configure(state='normal')
        self._qso_txt.delete('1.0', tk.END)
        self._qso_txt.configure(state='disabled')
        # del self._channel_vars[self.channel_index]

        chVars = self._root_cl.channel_vars[self._root_cl.channel_index]
        chVars.output_win       = ''
        chVars.output_win_tags  = {}
        chVars.t2speech_buf     = ''

    # ===================================
    # GUI Sizing/Formatting Stuff
    def _increase_textsize(self):
        self.set_textsize(self._root_cl.text_size + 1)

    def _decrease_textsize(self):
        self.set_textsize(self._root_cl.text_size - 1)

    def set_textsize(self, size: int):
        """ size of the three text windows; never below 3 (before: decreasing set a wrong attribute and went
            below), in the text font of the settings (sketch 22.12.) """
        self._root_cl.text_size = max(int(size), 3)
        font = (text_font.resolve(self._inp_txt), self._root_cl.text_size)
        for txt in (self._inp_txt, self._qso_txt, self._mon_txt):
            txt.configure(font=font)

    # ===================================
    def _see_end_inp_win(self):
        self._inp_txt.see("end")

    # ===================================
    def _do_pms_autoFWD(self, _tries: int = 0):
        # BBS init failed (DEV-Core STARTREIHENFOLGE P4): no dialog. S2 (GUI-177): snapshot bbs.state
        from gui.guiMain.ui_access import login_offers
        if login_offers('bbs.state') is False:
            # BBS-303: a remote operator / viewer - bbs.state is admin; the note instead of no dialog without a word
            from gui.guiMain.unread_note import RoleNoteWin
            RoleNoteWin(self._root_cl, get_strTab('bbs_fwd_now_title', POPT_CFG.get_guiCFG_language()))
            return
        state = snapshot(self._root_cl, 'bbs.state')
        if state is None and _tries < AUTO_FWD_TRIES and snapshot_pending(self._root_cl, 'bbs.state'):
            # BBS-303 (P176): the remote GUI has no copy before its first fetch is back - the dialog came never
            self._main_win.after(AUTO_FWD_AGAIN_MS, lambda: self._do_pms_autoFWD(_tries + 1))
            return
        if not (state or {}).get('on'):
            return
        # R34 (DEV-BBS): 'Start forward now ...', all partners preselected = the former 'Start AutoFWD'
        from gui.bbs_gui.guiBBS_fwd_start import FwdStartDialog
        FwdStartDialog(self._main_win, self._root_cl)       # reaches the BBS through the UiClient (S2)