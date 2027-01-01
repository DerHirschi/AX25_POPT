"""
Main menu bar of the main window as data (PRIO 11, DEV-GUI/berichte/SKIZZE_PRIO11_MENUELEISTE.md).
Tk-free: GuiUtilities.init_menubar() builds the tk.Menu from MENUBAR and maps every action id to a callable.

Entry forms:
  (label_key, action_id)                 command
  (label_key, action_id, accelerator)    command with the key shown next to it (the binding is set elsewhere)
  SEP                                    separator
  CHECK_VIEW                             the view mode checkbuttons (full screen, menu bar), only with a view mode
A label_key starting with '=' is shown as is (names like 'Pipe-Tool').
"""

SEP = None
CHECK_VIEW = 'check_view'
RESTART = 'restart'         # enabled/disabled each time its menu opens (core.can_restart)
# R65: entries for the admin (sysop) GUI only: greyed (not hidden) when its menu opens with another role
ADMIN_ONLY = ('uds_partners',)
# N200: the switch to a remote session only in the window of this station, the way back only in a remote window
# (hidden in the other); START_SHOW is a checkbutton (the start choice shown at a start, remote_gui.json)
REMOTE_SWITCH = 'remote_switch'
REMOTE_BACK = 'remote_back_local'
START_SHOW = 'remote_start_show'
# R81 (PLAN-HEADLESS>GUI-18): 'close GUI only' - the window goes, the core runs on (console: GUI again / end); only in
# the window of this station; greyed with the reason when PoPT has no console to come back from
GUI_ONLY = 'gui_only_close'
# R83 GCV-4: release the ports of --start-blocked from a remote GUI (gui/remote_connect/port_release.py) - only in a
# remote window, greyed with the reason for operator / viewer and without gui.remote_system
REMOTE_RELEASE = 'remote_port_release'
# R83 GUI-2-176: log in again after the login ended (the password again) - remote window only, active only then
REMOTE_RECONNECT = 'remote_reconnect'
LOCAL_WINDOW_ONLY = (REMOTE_SWITCH, GUI_ONLY)
REMOTE_WINDOW_ONLY = (REMOTE_BACK, REMOTE_RELEASE, REMOTE_RECONNECT)
# PRIO 184 (rest a): the line wrap of QSO and monitor (gui/guiMain/frames/text_wrap), checkbuttons in View
QSO_WRAP = 'qso_wrap'
MON_WRAP = 'mon_wrap'
CHECK_ACTIONS = (START_SHOW, QSO_WRAP, MON_WRAP)

# accelerators: text only; the bindings are in GuiUtilities.set_keybinds() and ViewMode.bind_keys()
ACCEL_NEW_CONN   = 'Esc / Alt+C'
ACCEL_DISCONNECT = 'Alt+D'
ACCEL_COPY       = 'Ctrl+C'
ACCEL_MONITOR    = 'F12'
ACCEL_FONT_UP    = 'Ctrl++'
ACCEL_FONT_DOWN  = 'Ctrl+-'

WIZARDS = 'mb_wizards'      # head of the assistants' menu (PLAN-WIZARD-48)
# heads whose underlined letter is chosen free of the other heads' first letters (the older heads keep letter 0)
FREE_UNDERLINE = (WIZARDS,)

MENUBAR = (
    ('connections', (
        ('new_conn', 'new_conn', ACCEL_NEW_CONN),
        ('disconnect', 'disconnect', ACCEL_DISCONNECT),
        ('disconnect_all', 'disconnect_all'),
        ('sysop_msg_all', 'sysop_msg_all'),     # PRIO 184 (a): one text to every connected channel
        SEP,
        ('port_unblock_all', 'port_unblock_all'),
        ('port_block_ignore_all', 'port_block_ignore_all'),
        ('port_block_reject_all', 'port_block_reject_all'),
        ('port_release_menu', REMOTE_RELEASE),     # R83 GCV-4: remote window only, a warning dialog first
        SEP,
        ('rcon_menu', 'remote_connect'),  # R71 (GUI-437): a second process 'PoPT --remote', the local PoPT runs on
        ('rcon_switch', REMOTE_SWITCH),     # N200: end this station, PoPT starts again with the remote login
        ('rcon_reconnect', REMOTE_RECONNECT),   # R83 GUI-2-176: remote window only, while the login is gone
        ('rcon_back_local', REMOTE_BACK),   # N200: remote window only - log out, PoPT starts this station
        ('rcon_start_show_menu', START_SHOW),   # N200: checkbutton, the start choice at a start
        SEP,
        ('gui_only_quit', GUI_ONLY),    # R81: above restart and Quit
        ('restart_popt', RESTART),      # R43 (CORE>GUI-19): active only when the core can restart now
        ('quit', 'quit'),
    )),
    ('edit', (
        ('copy', 'copy', ACCEL_COPY),
        ('past', 'paste'),
        ('past_qso_f_file', 'paste_from_file'),
        SEP,
        ('save_qso_to_file', 'save_qso'),
        ('qexp_menu', 'qso_export'),
        ('save_mon_to_file', 'save_monitor'),
        SEP,
        ('clean_qso_win', 'clear_qso'),
        ('clean_mon_win', 'clear_monitor'),
        ('clean_all_qso_win', 'clear_all_qso'),
    )),
    ('mb_view', (
        ('mb_monitor', 'show_monitor', ACCEL_MONITOR),
        ('monf_menu', 'monitor_filter'),
        CHECK_VIEW,
        SEP,
        ('gui_wrap_qso', QSO_WRAP),
        ('gui_wrap_mon', MON_WRAP),
        SEP,
        ('mb_font_bigger', 'font_bigger', ACCEL_FONT_UP),
        ('mb_font_smaller', 'font_smaller', ACCEL_FONT_DOWN),
    )),
    ('mb_stations', (
        ('mb_mh', 'mh'),
        ('user_db', 'user_db'),
        ('mb_userdb_tree', 'user_db_tree'),
        SEP,
        ('locator_calc', 'locator_calc'),
    )),
    ('mb_network', (
        ('=Routing (NET/ROM, INP, FlexNet)', 'routing'),
        ('sy_menu', 'system_schema'),
        ('cv_win_menu', 'converse_win'),
        ('statistic', 'statistic'),
        ('planner_menu', 'planner'),                        # PRIO 69 S4: planner window (DEV-Scheduler)
        ('pe_win_title', 'plot_export'),                    # PRIO 184 rest e: timed plot export (scheduler tasks)
        ('ra_win_title', 'route_audit'),                    # PRIO 73: route audit window (DEV-Statistik)
        ('nm_nav_lagebild', 'net_lagebild'),                # PRIO 101 R71 B2: the audit on the Lagebild frame
        SEP,
        ('mb_pg_monitor', 'port_group_monitor'),
        ('dd_menu', 'dama_diag'),
        ('dx_menu', 'dx_mode'),                  # PRIO 53 (DEV-Plan-Automation): only with OPTIONAL's module
        ('rg_menu', 'remote_gpio'),              # R72 PRIO 106: window "Fern-GPIO" (DEV-GUI-2), below DX mode
        ('=PRP-Admin', 'prp_admin'),
        ('mesh_chat', 'mesh_chat'),
    )),
    ('mb_files_tools', (
        ('mb_ft_manager', 'ft_manager'),
        ('send_file', 'send_file'),
        SEP,
        ('linkholder', 'linkholder'),
        ('=Pipe-Tool', 'pipe_tool'),
        ('=Priv', 'priv'),
        SEP,
        ('t2e_term_title', 'tnc_terminal'),
        ('mb_uds_partners', 'uds_partners'),            # R65 (DEV-UserDB): UserDB sync partner list, admin
    )),
    ('=APRS', (
        ('aprs_mon', 'aprs_monitor'),
        SEP,
        ('wx_window', 'wx_stations'),
        ('pn_msg', 'aprs_private_msg'),
        SEP,
        ('mb_aprs_settings', 'aprs_settings'),
    )),
    ('=PMS/BBS', (
        ('new_msg', 'bbs_new_msg'),
        ('msg_center', 'bbs_msg_center'),
        ('mc_sig_open', 'bbs_signatures'),          # PRIO 86 M5 (GUI-170)
        ('mc_files_title', 'bbs_files'),            # PRIO 88 stage 5 (GUI-201): received 7plus files
        SEP,
        ('bw_menu', 'bbs_window'),                  # PRIO 120: the BBS window (DEV-BBS)
        ('fwd_list', 'bbs_fwd_queue'),
        ('fwd_path', 'bbs_fwd_routes'),
        SEP,
        ('bbs_fwd_now', 'bbs_auto_fwd'),
        SEP,
        ('mb_bbs_settings', 'bbs_settings'),
    )),
    ('settings', (
        ('mb_settings_all', 'settings'),
        ('mod_menu', 'modules'),                    # N131 M3: window 'Modules …' (DEV-Plan-Wizard)
        SEP,
        ('pg_menu', 'port_group'),
        ('right_level_editor', 'right_level_editor'),
        ('mb_security', 'security'),
        ('cl_win_title', 'cmd_log'),            # PRIO 184 (rest c): window 'Command log' (admin)
    )),
    # user 28.12. (KOORDINATION>PLAN-WIZARD-48): the assistants in a menu of their own - the setup center, then
    # station/ports/access, node/NET/ROM/TNN, BBS/forward, APRS/beacon/converse
    (WIZARDS, (
        ('wz_sc_menu', 'setup_center'),
        SEP,
        ('wz_pw_menu', 'wizard_port'),
        ('wz_ac_menu', 'wizard_access'),
        SEP,
        ('wz_rn_menu', 'wizard_node'),
        ('wz_nl_menu', 'wizard_netrom'),
        ('wz_tn_menu', 'wizard_tnn'),
        SEP,
        ('wz_bb_menu', 'wizard_bbs'),
        ('wz_fw_menu', 'wizard_fwd'),
        SEP,
        ('wz_aw_menu', 'wizard_aprs'),
        ('wz_bw_menu', 'wizard_beacon'),
        ('wz_cw_menu', 'wizard_converse'),
    )),
    ('help', (
        ('keybind', 'keybinds'),
        SEP,
        ('mb_about', 'about'),
        SEP,
        ('mb_coffee', 'coffee'),
    )),
)

# entries shown only when their module is there (an optional part from another team's branch)
OPTIONAL = {
    'dx_mode': 'gui.automation.guiDxMode',      # PRIO 53 DX mode window (DEV-Plan-Automation)
}


def for_window(action_id: str, remote: bool) -> bool:
    """ N200: False for an entry that belongs to the other kind of window (local station / remote GUI) """
    return action_id not in (LOCAL_WINDOW_ONLY if remote else REMOTE_WINDOW_ONLY)


def available(action_id: str) -> bool:
    """ False only for an OPTIONAL entry whose module is missing """
    module = OPTIONAL.get(action_id)
    if not module:
        return True
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def shown_menubar(shown, menu=MENUBAR):
    """ N131 M1 (gui/gui_modules.py): the menu bar with only the entries shown(action) allows. A menu where nothing
    was taken out stays as it is (the factory value 'all' gives MENUBAR itself); in the others the separators left
    at the start, the end or twice are dropped, and a menu without a command left goes away """
    out = []
    for entry in menu:
        head, items = entry
        kept = tuple(it for it in items if it in (SEP, CHECK_VIEW) or shown(it[1]))
        if len(kept) == len(items):
            out.append(entry)
            continue
        tidy = []
        for it in kept:
            if it is SEP and (not tidy or tidy[-1] is SEP):
                continue
            tidy.append(it)
        while tidy and tidy[-1] is SEP:
            tidy.pop()
        if any(it not in (SEP, CHECK_VIEW) for it in tidy):
            out.append((head, tuple(tidy)))
    if len(out) == len(menu) and all(a is b for a, b in zip(out, menu)):
        return menu
    return tuple(out)


# Menu entries of the old menu bar (before PRIO 11) and where they are now; 'Block List' opened the same
# security window as 'Security' (now its tab Calls) and 'Dual-Port' the old port group window (PG-4).
MERGED = {
    'block_list': 'security',
    'dual_port_settings': 'port_group',
}
OLD_ACTIONS = (
    'new_conn', 'disconnect', 'disconnect_all', 'port_unblock_all', 'port_block_ignore_all', 'port_block_reject_all',
    'quit', 'copy', 'paste', 'paste_from_file', 'save_qso', 'qso_export', 'save_monitor', 'clear_qso',
    'clear_monitor', 'monitor_filter', 'clear_all_qso', 'mh', 'statistic', 'system_schema', 'user_db_tree', 'user_db',
    'locator_calc', 'ft_manager', 'send_file', 'linkholder', 'pipe_tool', 'priv', 'prp_admin', 'port_group_monitor',
    'mesh_chat', 'tnc_terminal', 'right_level_editor', 'security', 'block_list', 'routing', 'coffee', 'settings',
    'setup_center', 'wizard_port', 'wizard_beacon', 'wizard_aprs', 'wizard_node', 'wizard_netrom', 'wizard_converse',
    'wizard_tnn', 'wizard_bbs', 'wizard_access', 'wizard_fwd',
    'dual_port_settings', 'port_group', 'aprs_monitor', 'wx_stations', 'aprs_private_msg', 'aprs_settings',
    'bbs_new_msg', 'bbs_msg_center', 'bbs_fwd_queue', 'bbs_fwd_routes', 'bbs_auto_fwd', 'bbs_settings', 'keybinds',
    'about',
)


def entries(menu=MENUBAR):
    """ (head_key, label_key, action_id, accelerator) of every command in the menu bar """
    for head, items in menu:
        for item in items:
            if item in (SEP, CHECK_VIEW):
                continue
            yield head, item[0], item[1], item[2] if len(item) > 2 else ''


def actions(menu=MENUBAR) -> list:
    return [action for _h, _l, action, _a in entries(menu)]


def underlines(heads, texts) -> list:
    """ the underlined letter (Alt+letter opens the menu) of each head: 0, and for FREE_UNDERLINE the first
    letter that is no other head's first letter (case ignored); 0 again when there is none """
    taken = [t[:1].casefold() for t in texts]
    out = []
    for i, (head, text) in enumerate(zip(heads, texts)):
        idx = 0
        if head in FREE_UNDERLINE:
            others = set(taken[:i] + taken[i + 1:])
            idx = next((j for j, ch in enumerate(text) if ch.isalpha() and ch.casefold() not in others), 0)
        out.append(idx)
    return out


def label(key: str, tr) -> str:
    """ menu text: '=' keys as they are, the others through the string table """
    return key[1:] if key.startswith('=') else tr(key)
