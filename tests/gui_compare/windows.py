"""
The windows of the comparison (PRIO 176) and how to open them - the register is gui/gui_modules.OWNER
(GUI-2>TESTWACHE-4). FRAME: the first five (KOORDINATION>TESTWACHE-125). Each entry:

    key: (open(gui) -> settings window or None, page key or None)

The window itself is the Toplevel that is new after open (or the settings window open_settings_window returns);
with a page key only that page of the settings window is taken.
"""


def _tm(gui):
    return gui.toplevel_manager


def _bbs_themes(gui):
    """ PRIO 163: BBS settings > General > 'Themes ...' - the dialog Bulletin themes (the settings window stays, the
        driver closes only the dialog; the next open lifts it) """
    win = _tm(gui).open_settings_window('pms_all_sett')
    dlg = win._tab_list['general_settings'].open_themes()
    # KOORDINATION 31.12. (TESTWACHE-205): the counts come with the first answer of bbs.themes_preview - on a slow
    # host (ws2, Pis) the remote dialog was taken before it, the count column empty instead of 0. The driver waits
    # while busy() (drive._settle_take, at most SETTLE_MAX_S): until that answer (or the BBS off / a refusal said)
    if dlg is not None and not hasattr(dlg, 'busy'):
        def busy():
            return not getattr(dlg, 'preview', None) and not getattr(dlg, '_off', False) and \
                not _said(dlg)
        dlg.busy = busy
    return dlg


def _said(dlg) -> bool:
    """ the themes dialog shows a reason (no preview, a refused value): it will not count, nothing to wait for """
    import tkinter as tk
    try:
        return bool(str(dlg._note.cget('text')).strip())
    except (AttributeError, tk.TclError):
        return False


def _bbs_reach(gui):
    """ PRIO 158 (KOORDINATION>GUI-300): BBS settings > partner tab > 'Reachability ...' of an invented partner (the
        settings window stays, the driver closes only the dialog) """
    win = _tm(gui).open_settings_window('pms_all_sett')
    return win._tab_list['fwd_settings'].open_reach('MD2BBS')


def _bbs_man_route(gui):
    """ B39 (KOORDINATION>PLAN-AUTOMATION-57 E3): BBS window > Coordination > PoPT boxes > 'Fixed routes ...' - the
        dialog (the window stays, the driver closes only the dialog); busy() until bbs.man_routes answered """
    _tm(gui).open_window('bbs_window')
    win = getattr(_tm(gui), 'bbs_win', None)
    if win is None:
        return None
    win.show('coord', 'boxes')
    return win.open_man_route()


def _bbs_window_tab(area: str, key: str):
    """ PRIO 120 cuts 1-3: one tab of the BBS window (the case 'window:bbs_window' takes the overview) - opened
        over the menu way, then show(area, key); the window is the new Toplevel """
    def open_tab(gui):
        _tm(gui).open_window('bbs_window')
        win = getattr(_tm(gui), 'bbs_win', None)
        if win is not None:
            win.show(area, key)
            if key == 'counters':
                _wait_fwd_ports(win)
    return open_tab


def _wait_fwd_ports(win):
    """ KOORDINATION 31.12. (GCV-33 acceptance): the counters tab's port table comes from bbs.fwd_q_state - read
        locally before the BBS had set up its ports (empty), remotely after (port 0 'free'): no product fault. Both
        sides wait the same way: busy while the snapshot has no ports or the table does not show them yet (the
        window's own read of the snapshot is asked again); the driver waits at most SETTLE_MAX_S """
    from gui.guiMain import ui_access
    if getattr(win, '_gc_ports_wait', False):       # the same window again: wrapped once only
        return
    win._gc_ports_wait = True
    own = win.busy
    import os
    dbg = os.environ.get('POPT_FUNK_GC_PORTS_DBG') == '1'      # a label with the wait's history (diagnosis only)
    seen = []

    def busy():
        got = _ports_busy()
        if dbg:
            import tkinter as tk
            seen.append(got)
            label = getattr(win, '_gc_ports_dbg', None)
            if label is None:
                label = win._gc_ports_dbg = tk.Label(win, text='')
                label.pack()
            label.configure(text=f'ports wait {len(seen)}: ' + ' '.join(map(str, seen[-12:])))
        return bool(got[0])

    def _ports_busy():
        r = __ports_busy()
        return r if isinstance(r, tuple) else (r,)

    def __ports_busy():
        if own():
            return True, 'own'
        try:
            state = ui_access.snapshot(win._root_win, 'bbs.fwd_q_state')
        except Exception as ex:     # noqa: BLE001 - no answer: wait as without ports
            return True, f'err {type(ex).__name__}'
        ports = state.get('ports') if isinstance(state, dict) else None
        if not ports:
            return True, f'noports {type(state).__name__}'
        try:                        # the table fills on the window's next refresh: read the same snapshot now
            shown = len(win._port_table.tree.get_children(''))
        except Exception as ex:     # noqa: BLE001 - the tab is gone: nothing to wait for
            return False, f'gone {type(ex).__name__}'
        if shown != len(ports):
            win._ask_counters()
            return True, f'shown {shown}/{len(ports)}'
        return False, f'ok {shown}'
    win.busy = busy


BBS_WINDOW_TABS = (('operation', 'queue'), ('operation', 'partner'), ('operation', 'statistic'), ('diag', 'events'),
                   ('diag', 'hold'), ('diag', 'rx'), ('diag', 'counters'), ('coord', 'wp'), ('coord', 'boxes'))


def _bbs_box_keys(gui):
    """ KOORDINATION>BBS-262 b: BBS settings > Housekeeping > 'Exchange / reroute ...' (the settings window stays,
        the driver closes only the dialog; the next open lifts it) """
    win = _tm(gui).open_settings_window('pms_all_sett')
    return win._tab_list['hk_settings'].open_box_keys()


def _bbs_auto_changes(gui):
    """ R83 A6 stage 2: BBS settings > Housekeeping > 'Exchange / reroute ...' > 'Automatic changes ...' (the list of
        bbs.netx_state, the undo asks first; the driver closes only this window) """
    return _bbs_box_keys(gui).open_auto_changes()


def _bbs_swap(gui):
    """ PRIO 185 S3: BBS settings > Reject / Hold > 'SWAP rules ...' (the settings window stays, the driver closes
        only the dialog) """
    win = _tm(gui).open_settings_window('pms_all_sett')
    return win._tab_list['reject_settings'].open_swap()


def _bbs_netx(gui):
    """ KOORDINATION>BBS-262 a: BBS settings > partner > 'NETX exchange ...' of a partner. The compare station has
        no forward partner: the dialog opens for an invented call not in the config (it shows the old values and
        writes nothing until OK), so the window's copy stays unchanged and closes without a question """
    win = _tm(gui).open_settings_window('pms_all_sett')
    tab = win._tab_list['fwd_settings']
    if tab._netx_win is None:
        from gui.bbs_gui.bbs_settings.guiBBS_Netx import BBSNetxDialog
        tab._netx_win = BBSNetxDialog(tab, 'MD2GCB', tab._get)
    return tab._netx_win


def _port_release(gui):
    """ R83 GCV-4: the warning dialog of the remote menu entry, built in both windows (the local window has no
    entry; the dialog sends nothing until 'Release') """
    from gui.remote_connect.port_release import PortReleaseDialog
    return PortReleaseDialog(gui, gui._getTabStr)


def _role_note(gui):
    """ GCV-31/36 (DEV-GUI-2): the note window of a refused remote window (gui/guiMain/unread_note.RoleNoteWin),
    built in both windows with the same title - its own look and fit, independent of the role """
    from gui.guiMain.unread_note import RoleNoteWin
    return RoleNoteWin(gui, gui._getTabStr('fwd_list'))


def _fwd_q_dialog(method: str):
    """ KOORDINATION>GUI-281 (R80, BBS T4/T6): a dialog over a button of the forward queue window (the window stays,
        the driver closes only the dialog; the next open lifts it) """
    def open_it(gui):
        _tm(gui).open_window('pms_fwq_q')         # PRIO 120: the BBS window on Operation > Queue
        bbs_win = getattr(_tm(gui), 'bbs_win', None)
        win = bbs_win.fwdq() if bbs_win is not None else None
        # GUI-297: the window this login may not open (viewer/operator remote) is not there - no dialog either
        return getattr(win, method)() if win is not None else None
    return open_it


def _dw_all_hints(gui):
    """ KOORDINATION>DIREWOLF-65/68: Settings > Port, a new port of type DIREWOLF (nearly every check red), its line
        "... show all" - the dialog with every hint of the Dire Wolf page (the settings window stays, the driver
        closes only the dialog; the next open lifts it) """
    win = _tm(gui).open_settings_window('all_sett')
    win.show_tab('port')            # the pages are built when first shown
    page = win.page('port')
    tab = next((t for t in page._tab_list.values() if getattr(t, '_dw_view', None) is not None
                and getattr(t, '_is_new', False)), None)
    if tab is None:
        page._new_port_btn_cmd()
        tab = page._tab_list[max(page._tab_list)]
        tab._type_var.set('DIREWOLF')
        tab._on_type_change()
    view = tab._dw_view
    view._render_hints()
    view._show_all_hints()
    return view._hints_win


def _carrier(gui):
    """ R83 N3: Settings > Port, the AX.25 page of a port, button "State ..." beside "Carrier max" - the carrier
        protection of every running port (ext.carrier) and the release of a locked one """
    win = _tm(gui).open_settings_window('all_sett')
    win.show_tab('port')
    page = win.page('port')
    tab = next((t for t in page._tab_list.values() if getattr(t, '_carrier_cell', None) is not None), None)
    if tab is None:
        page._new_port_btn_cmd()
        tab = page._tab_list[max(page._tab_list)]
    return tab.open_carrier().top

def _dw_txlock(gui):
    """ R83 N2: Settings > Port, a port of type DIREWOLF, its status tab's button "TX lock ..." - the dialog with the
        rules of the TX lock between Dire Wolf ports (the rules come from the core: ext.txlock) """
    win = _tm(gui).open_settings_window('all_sett')
    win.show_tab('port')
    page = win.page('port')
    tab = next((t for t in page._tab_list.values() if getattr(t, '_dw_view', None) is not None), None)
    if tab is None:
        page._new_port_btn_cmd()
        tab = page._tab_list[max(page._tab_list)]
        tab._type_var.set('DIREWOLF')
        tab._on_type_change()
    return tab._dw_view.open_txlock().top


def _dw_monitor(gui):
    """ P180 (KOORDINATION>DIREWOLF-49): the Direwolf monitor is a pane of the main window, no window of its own - the
        driver closes what it takes, so a second view in a Toplevel with the pane's own sources (local: the
        ExtProcessManager; remote GUI: RemoteDwSource over ext.instance) and the pane's ports (the mirror) """
    import tkinter as tk
    from gui.guiMain.dw_monitor_view import DwMonitorView
    pane = getattr(getattr(gui, 'dw_monitor', None), 'view', None)
    if pane is None:
        raise RuntimeError('no Direwolf monitor in this main window')
    top = tk.Toplevel(pane.winfo_toplevel())
    top.title('Direwolf monitor')
    view = DwMonitorView(top, get_manager=pane._get_manager, get_port_cfgs=pane._get_port_cfgs, text=pane._t,
                         get_current_port=pane._get_current_port)
    view.pack(fill='both', expand=True)
    top.bind('<Destroy>', lambda e: view.stop() if e.widget is top else None, add='+')
    view.start()
    return top


def _gpio_status(gui):
    """ P182 (KOORDINATION>DIREWOLF-60): the frame "GPIO status" (full view) in a Toplevel of its own, asking over
        the main window's client (local and remote GUI alike: ext.gpio_status, admin) """
    import tkinter as tk
    from gui.guiMain.gpio_status_view import GpioStatusFrame, gui_ask, gui_is_admin
    top = tk.Toplevel(gui.main_win)
    top.title('GPIO status')
    view = GpioStatusFrame(top, gui_ask(gui), text=getattr(gui, '_getTabStr', None), is_admin=gui_is_admin(gui))
    view.pack(fill='both', expand=True)
    top.bind('<Destroy>', lambda e: view.stop() if e.widget is top else None, add='+')
    view.start()
    return top


def _routing_neighbour_check(gui):
    """ PRP-135 (R82): routing > configuration > node and links, button 'Neighbour check ...' - the dialog of
        routing.reach and the quarantine / sysop PN (the window stays, the driver closes only the dialog) """
    tm = _tm(gui)
    tm.open_RoutingTab_win()
    win = tm.routingTab_win
    if not hasattr(win, 'show'):                # the module hidden: no window, no dialog
        return None
    win.show('config', 'config')
    return win._tabs[('config', 'config')]._neighbour_check()


def _tnc_term_commands(gui):
    """ KOORDINATION>DIREWOLF-73 (R83): Tools > TNC terminal, button 'Commands ...' - the list of the TF commands
        (spec Tab. 5, nothing from the core; the window stays, the driver closes only the dialog) """
    tm = _tm(gui)
    tm.open_window('tnc_term')
    win = tm.tnc_term_win
    return win.open_commands().top if win is not None else None


def _text_preview(gui):
    """ R83-2 D6 (KOORDINATION>CORE-377/378): Settings > Station, the C text's button "Preview" - the window
        gui/text_preview (computed from the shown values, no query of its own; the settings window stays) """
    win = _tm(gui).open_settings_window('all_sett')
    win.show_tab('stat_settings')
    page = win.page('stat_settings')
    tab = next(iter(page._tab_list), None)                 # StationSettingsWin: a list of StatSetTab
    return tab.open_preview('ctx') if tab is not None else None


def _guestbook(gui):
    """ KOORDINATION>GUI-2-160 (R82): Settings > General > Guestbook > 'Entries ...' - the dialog of
        guestbook.entries / guestbook.delete (the settings window stays, the driver closes only the dialog; until the
        button is on the page it opens over the settings window) """
    from gui.settings.guestbook_window import open_guestbook
    return open_guestbook(_tm(gui).open_settings_window('all_sett'))


WINDOWS = {
    'converse': (lambda gui: _tm(gui).open_converse_win(), None),
    'settings:port': (lambda gui: _tm(gui).open_settings_window('all_sett'), 'port'),
    'window:PortStat': (lambda gui: _tm(gui).open_window('PortStat'), None),
    'routing': (lambda gui: _tm(gui).open_RoutingTab_win(), None),
    'mh': (lambda gui: _tm(gui).open_MH_win(), None),
    'bbs:themes': (_bbs_themes, None),
}
FRAME = ('converse', 'settings:port', 'window:PortStat', 'routing', 'mh', 'bbs:themes')

# opened over the menu (ToplevelManager.open_* - GUI-2>TESTWACHE-4), not over open_window
MENU = {
    'menu:security': lambda gui: _tm(gui).open_security_win(),
    'menu:user_db': lambda gui: _tm(gui).open_user_db_win(),
    'menu:new_conn': lambda gui: _tm(gui).open_new_conn_win(),
    'menu:block_list': lambda gui: _tm(gui).open_BlockList_win(),
    'menu:linkprobe': lambda gui: _tm(gui).open_linkprobe_win(),
    'menu:converse_store': lambda gui: _tm(gui).open_converse_store_win(),
    'menu:station_monitor': lambda gui: _tm(gui).open_station_monitor('MD2AAA'),
    'menu:msg_center': lambda gui: _tm(gui).open_msg_center(),
    'menu:sysop_msg': lambda gui: gui.open_sysop_msg(),       # PRIO 184 (a): Connections > Message to all
    # R83 GCV-4: remote window only (Connections > Release ports (start block)) - the dialog itself, both sides
    'menu:port_release': lambda gui: _port_release(gui),
    # KOORDINATION 31.12. (TESTWACHE-202, NOT_YET down): over the menu's own handlers (guiMain_Utilities)
    'menu:net_lagebild': lambda gui: gui._guiUtils._open_net_lagebild(),     # route audit on the Lagebild frame
    'menu:uds_partners': lambda gui: gui._guiUtils._open_uds_partners(),     # UserDB sync partners (admin only)
    'menu:bbs_fwd_routes': lambda gui: gui._guiUtils._open_fwd_routes(),     # route audit, frame FWD routes
    'menu:bbs_auto_fwd': lambda gui: gui._guiUtils._do_pms_autoFWD(),        # 'Start forward now' dialog
    'menu:modules': lambda gui: gui._guiUtils._open_modules(),               # GUI modules window
}
WINDOWS.update({key: (fnc, None) for key, fnc in MENU.items()})
# dialogs over a button of a window (no menu id, no window key of their own) - GUI-281
DIALOGS = {
    'bbs:wp_ask': _fwd_q_dialog('open_wp_ask'),
    'bbs:noroute_hints': _fwd_q_dialog('open_noroute_hints'),
    'bbs:reach': _bbs_reach,
    'window:dw_all_hints': _dw_all_hints,
    'window:dw_txlock': _dw_txlock,
    'window:carrier': _carrier,
    'routing:neighbour_check': _routing_neighbour_check,
    'bbs:box_keys': _bbs_box_keys,
    'bbs:auto_changes': _bbs_auto_changes,
    'bbs:swap': _bbs_swap,
    'bbs:netx': _bbs_netx,
    'window:guestbook_entries': _guestbook,
    'window:text_preview': _text_preview,     # R83-2 D6: Settings > Station, 'Preview'
    'window:tnc_term_commands': _tnc_term_commands,
    'window:role_note': _role_note,         # GCV-31/36: RoleNoteWin
    'bbs:man_route': _bbs_man_route,        # B39: the fixed routes of the BBS window
}
DIALOGS.update({f'bbs:window_{key}': _bbs_window_tab(area, key) for area, key in BBS_WINDOW_TABS})
WINDOWS.update({key: (fnc, None) for key, fnc in DIALOGS.items()})
# panes of the main window that the remote GUI shows from the station (no window of the register)
PANES = {
    'pane:dw_monitor': _dw_monitor,
    'pane:gpio_status': _gpio_status,
}
WINDOWS.update({key: (fnc, None) for key, fnc in PANES.items()})


ROUTING_PAGES = ('operation.overview', 'operation.links', 'operation.nodes', 'operation.circuits', 'operation.heard',
                 'network.net', 'network.trace', 'network.check', 'ip.ip', 'diag.monitor', 'diag.changes',
                 'diag.counters', 'diag.traffic', 'diag.stats', 'diag.debug', 'config.config')


def _routing_page(gui):
    """ value comparison (PRIO 176, 30.12.): the routing window with one tab as its page ('rpage:<area>.<tab>') - the
        Toplevel gets show_tab / page for drive._target (the driver takes only that tab, closes the window) """
    tm = _tm(gui)
    tm.open_RoutingTab_win()
    win = tm.routingTab_win
    if not hasattr(win, 'show'):                # the module hidden: no window
        return None
    top = win.window

    def show_tab(page):
        win.show(*page.split('.'))

    def page(page):
        return win._tabs.get(tuple(page.split('.')))
    top.show_tab, top.page = show_tab, page
    return top


def opener(key: str):
    """ (open, page) of a key: the table above, 'window:K' (open_window), 'settings:K' (SETTINGS_WINDOWS; for a
    page of the settings window K is the page key), 'sett:K' (a settings window as a whole) """
    if key in WINDOWS:
        return WINDOWS[key]
    kind, _, name = key.partition(':')
    if kind == 'window':
        return (lambda gui: _tm(gui).open_window(name)), None
    if kind == 'rpage':
        return _routing_page, name
    if kind == 'sett':
        return (lambda gui: _tm(gui).open_settings_window(name)), None
    if kind == 'settings':
        return (lambda gui: _tm(gui).open_settings_window('all_sett')), name
    if kind in ('main', 'side'):                # main window parts and side frame pages (gui_compare/mainwin.py)
        from gui_compare import mainwin
        return mainwin.opener(kind, name)
    raise KeyError(key)


def all_keys(root: str) -> list:
    """ every window and settings page of the register, read from the source (no Tk): FRAME first """
    import sys
    sys.path[:0] = [root, root + '.tests']
    import test_gui_modules
    import test_gui_settings_pages_fit
    wins, setts = test_gui_modules.window_keys()
    keys = list(FRAME) + sorted(MENU) + sorted(PANES) + sorted(DIALOGS)
    keys += [f'window:{k}' for k in sorted(wins) if f'window:{k}' not in keys]
    keys += [f'sett:{k}' for k in sorted(setts) if k != 'all_sett']       # all_sett: its pages one by one
    keys += [f'settings:{k}' for k in sorted(test_gui_settings_pages_fit.window_pages())
             if f'settings:{k}' not in keys]
    return keys

# live values that change between the two takes without a fault (path fragments of snap.snapshot)
VOLATILE = {
    'window:PortStat': ('.!eventspanel.', '.!kpitiles.!labelframe'),     # event list, system tiles (CPU, log counts)
    # KOORDINATION>SECURITY-234: the overview's newest audit records (5) and recent events - the comparison's own
    # remote commands (net_command of the test client) land in the audit between the two takes. The full audit
    # tab and every other tab stay compared.
    'menu:security': ('.recent_lists.',),
    'menu:block_list': ('.recent_lists.',),
}

# KOORDINATION>TESTWACHE-129 (register): every menu id of gui/gui_modules.OWNER['menu'] is either a window of the
# comparison (MENU_KEY) or an action without a window of its own (MENU_ACTION) or not yet compared (NOT_YET,
# only shrinks). OWNER 'window', 'settings' and 'page' are covered by all_keys() (window:, sett:, settings:).
MENU_KEY = {
    'new_conn': 'window:new_conn', 'qso_export': 'window:qso_export', 'monitor_filter': 'window:mon_filter',
    'mh': 'mh', 'user_db': 'menu:user_db', 'user_db_tree': 'window:userDB_tree', 'locator_calc': 'window:locator_calc',
    'settings': 'settings:general_settings', 'keybinds': 'sett:keybinds', 'about': 'sett:about',
    'routing': 'routing', 'system_schema': 'window:system_schema', 'route_audit': 'window:route_audit',
    'port_group_monitor': 'window:port_group', 'port_group': 'window:port_group', 'dama_diag': 'window:dama_diag',
    'converse_win': 'converse', 'statistic': 'window:PortStat', 'planner': 'window:planner',
    'dx_mode': 'window:dx_mode', 'remote_gpio': 'window:remote_gpio', 'prp_admin': 'window:prp_admin',
    'mesh_chat': 'window:mesh_chat', 'ft_manager': 'sett:ft_manager', 'send_file': 'window:ft_send',
    'linkholder': 'sett:l_holder', 'pipe_tool': 'sett:pipe_sett', 'priv': 'sett:priv_win',
    'tnc_terminal': 'window:tnc_term', 'aprs_monitor': 'window:aprs_mon', 'wx_stations': 'window:wx_win',
    'aprs_private_msg': 'window:aprs_msg', 'aprs_settings': 'sett:aprs_sett', 'bbs_new_msg': 'window:pms_new_msg',
    'bbs_msg_center': 'window:pms_msg_center', 'bbs_signatures': 'window:pms_signatures',
    'bbs_files': 'window:pms_files', 'bbs_fwd_queue': 'bbs:window_queue',     # PRIO 120
    'bbs_window': 'window:bbs_window', 'bbs_settings': 'sett:pms_all_sett',
    'right_level_editor': 'window:right_level_editor', 'security': 'menu:security',
    'sysop_msg_all': 'menu:sysop_msg',          # PRIO 184 (a)
    'remote_port_release': 'menu:port_release',  # R83 GCV-4
    'cmd_log': 'window:cmd_log',                # PRIO 184 (rest c): window 'Command log'
    'plot_export': 'window:plot_export',        # PRIO 184 (rest e): window 'Plot export'
    'net_lagebild': 'menu:net_lagebild', 'uds_partners': 'menu:uds_partners', 'bbs_fwd_routes': 'menu:bbs_fwd_routes',
    'bbs_auto_fwd': 'menu:bbs_auto_fwd', 'modules': 'menu:modules',     # TESTWACHE-202 (31.12.)
}
MENU_ACTION = frozenset((
    'disconnect', 'disconnect_all', 'port_unblock_all', 'port_block_ignore_all', 'port_block_reject_all', 'restart',
    'quit', 'gui_only_close', 'remote_connect', 'remote_switch', 'remote_back_local', 'remote_start_show', 'copy',
    'remote_reconnect',         # GUI-2-176: the connect dialog's password ask again (compared there), no window
    'paste', 'paste_from_file', 'save_qso', 'save_monitor', 'clear_qso', 'clear_monitor', 'clear_all_qso',
    'show_monitor', 'qso_wrap', 'mon_wrap',     # PRIO 184 (rest a): line wrap switches of this GUI
    'font_bigger', 'font_smaller', 'coffee'))
NOT_YET = {         # menu id -> why it is not compared yet (only shrinks)
    'setup_center': 'setup center (wizards) - kind wizard, next stage',
    'wizard_port': 'wizard', 'wizard_beacon': 'wizard', 'wizard_aprs': 'wizard', 'wizard_node': 'wizard',
    'wizard_netrom': 'wizard', 'wizard_tnn': 'wizard', 'wizard_converse': 'wizard', 'wizard_bbs': 'wizard',
    'wizard_fwd': 'wizard', 'wizard_access': 'wizard',
}
