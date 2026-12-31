"""
GUI modules to choose (N131, DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md, approved by the user 26.12.): which
parts of the GUI are shown. Tk-free and pure: data plus is_on(). Only the GUI reads it; the core runs unchanged,
hiding a module never switches anything on or off (alarms, bell and popups always stay on, sketch 4).

Config (GUI config only, gui_main_parm): gui_cfg_modules = {'profile': 'all', 'on': [...]}
  missing / broken           -> 'all' (existing users see no change, sketch 5)
  profile 'custom'           -> exactly the modules in 'on' (plus the mandatory 'term')
  any other known profile    -> the modules of PROFILES[profile]

OWNER maps every GUI part to its module, by kind:
  menu      menubar_model action id                 window    ToplevelManager.open_window key
  settings  ToplevelManager.SETTINGS_WINDOWS key    side      side_pages page key
  page      page of the settings window (settings_nav.GROUPS)
  wizard    center_app.ASSISTANTS id                alarm     icon of the alarm bar (AlarmFrame)
  global    switch of the side bar's Global tab
Row menus (input, QSO: linkholder, send file, Priv; MH: DAMA diagnosis) use the menu and window keys.
tests/test_gui_modules.py checks that every part of MENUBAR, PAGES, open_window, SETTINGS_WINDOWS, the settings
pages and ASSISTANTS
(and every alarm icon) has exactly one module: a new part without one makes it red.
"""

# id, text key (cfg/string_tab_modules.py), icon (gui/wizard/icons.py), mandatory
MODULES = (
    ('term',     'mod_term',     'port',     True),
    ('bbs',      'mod_bbs',      'mail',     False),
    ('aprs',     'mod_aprs',     'aprs',     False),
    ('node',     'mod_node',     'network',  False),
    ('converse', 'mod_converse', 'converse', False),
    ('ft',       'mod_ft',       'file',     False),
    ('prp',      'mod_prp',      'telnet',   False),
    ('auto',     'mod_auto',     'clock',    False),
    ('stat',     'mod_stat',     'stat',     False),
    ('web',      'mod_web',      'internet', False),
    ('mesh',     'mod_mesh',     'mesh',     False),
    ('tools',    'mod_tools',    'tools',    False),
    ('sec',      'mod_sec',      'security', False),
)
MODULE_IDS = tuple(m[0] for m in MODULES)
MANDATORY = frozenset(m[0] for m in MODULES if m[3])

DEFAULT_PROFILE = 'all'
CUSTOM = 'custom'
# sketch 2, user 26.12. (8.1: these four, 8.2: MH, user DB and the table monitor stay in 'term')
PROFILES = {
    'term':      frozenset({'term'}),
    'term_mail': frozenset({'term', 'bbs', 'ft'}),
    'sysop':     frozenset({'term', 'bbs', 'node', 'converse', 'prp', 'auto', 'stat', 'web', 'sec', 'tools'}),
    'all':       frozenset(MODULE_IDS),
}
PROFILE_ORDER = ('term', 'term_mail', 'sysop', 'all')
DEFAULT_CFG = {'profile': DEFAULT_PROFILE, 'on': []}

OWNER = {
    'menu': {
        # connections, edit, view, stations, help, settings base: term
        'new_conn': 'term', 'disconnect': 'term', 'disconnect_all': 'term', 'port_unblock_all': 'term',
        'sysop_msg_all': 'term',      # PRIO 184 (a)
        'remote_port_release': 'term',    # R83 GCV-4 (remote window only)
        'remote_reconnect': 'term',       # R83 GUI-2-176 (remote window only)
        'port_block_ignore_all': 'term', 'port_block_reject_all': 'term', 'restart': 'term', 'quit': 'term',
        'gui_only_close': 'term',     # R81 'close GUI only' (PLAN-HEADLESS): basic, like Quit
        'remote_connect': 'term', 'remote_switch': 'term', 'remote_back_local': 'term', 'remote_start_show': 'term',
        'copy': 'term', 'paste': 'term', 'paste_from_file': 'term', 'save_qso': 'term', 'qso_export': 'term',
        'save_monitor': 'term', 'clear_qso': 'term', 'clear_monitor': 'term', 'clear_all_qso': 'term',
        'show_monitor': 'term', 'monitor_filter': 'term', 'font_bigger': 'term', 'font_smaller': 'term',
        'qso_wrap': 'term', 'mon_wrap': 'term',     # PRIO 184 (rest a): line wrap switches
        'mh': 'term', 'user_db': 'term', 'user_db_tree': 'term', 'locator_calc': 'term',
        'settings': 'term', 'setup_center': 'term', 'wizard_port': 'term', 'wizard_beacon': 'term',
        'keybinds': 'term', 'about': 'term', 'coffee': 'term', 'modules': 'term',
        # network
        'routing': 'node', 'system_schema': 'node', 'route_audit': 'node', 'net_lagebild': 'node',
        'port_group_monitor': 'node', 'dama_diag': 'node', 'converse_win': 'converse', 'statistic': 'stat', 'planner': 'auto',
        'dx_mode': 'auto', 'remote_gpio': 'auto', 'prp_admin': 'prp', 'mesh_chat': 'mesh',
        # files and tools
        'ft_manager': 'ft', 'send_file': 'ft', 'linkholder': 'tools', 'pipe_tool': 'tools', 'priv': 'tools',
        'tnc_terminal': 'tools', 'uds_partners': 'tools',
        # APRS, PMS/BBS
        'aprs_monitor': 'aprs', 'wx_stations': 'aprs', 'aprs_private_msg': 'aprs', 'aprs_settings': 'aprs',
        'bbs_new_msg': 'bbs', 'bbs_msg_center': 'bbs', 'bbs_signatures': 'bbs', 'bbs_files': 'bbs',
        'bbs_window': 'bbs',
        'bbs_fwd_queue': 'bbs', 'bbs_fwd_routes': 'bbs', 'bbs_auto_fwd': 'bbs', 'bbs_settings': 'bbs',
        # assistants and settings menu
        'wizard_aprs': 'aprs', 'wizard_node': 'node', 'wizard_netrom': 'node', 'wizard_tnn': 'node',
        'port_group': 'node', 'wizard_converse': 'converse', 'wizard_bbs': 'bbs', 'wizard_fwd': 'bbs',
        'wizard_access': 'tools', 'right_level_editor': 'tools', 'security': 'sec',
        'cmd_log': 'tools',             # PRIO 184 (rest c): window 'Command log'
        'plot_export': 'auto',          # PRIO 184 (rest e): window 'Plot export' (scheduler tasks)
    },
    'window': {
        'new_conn': 'term', 'locator_calc': 'term', 'userDB_tree': 'term', 'mon_filter': 'term',
        'qso_export': 'term', 'PortStat': 'stat',
        'wx_win': 'aprs', 'aprs_mon': 'aprs', 'aprs_msg': 'aprs',
        'bbs_window': 'bbs',
        'pms_msg_center': 'bbs',     # PRIO 120: 'pms_fwq_q' opens bbs_window (ToplevelManager.OLD_KEYS)
        'pms_signatures': 'bbs', 'pms_files': 'bbs', 'pms_new_msg': 'bbs',
        'ft_send': 'ft',
        'route_audit': 'node', 'dualPort_monitor': 'node', 'system_schema': 'node', 'port_group': 'node',
        'dama_diag': 'node',
        'planner': 'auto', 'dx_mode': 'auto', 'remote_gpio': 'auto',     # R72 PRIO 106 window "Fern-GPIO"
        'prp_admin': 'prp', 'mesh_chat': 'mesh',
        'right_level_editor': 'tools', 'tnc_term': 'tools',
        'cmd_log': 'tools',             # PRIO 184 (rest c): window 'Command log'
        'plot_export': 'auto',          # PRIO 184 (rest e): window 'Plot export' (scheduler tasks)
    },
    'settings': {
        'keybinds': 'term', 'about': 'term', 'all_sett': 'term',
        'aprs_sett': 'aprs', 'pms_all_sett': 'bbs', 'ft_manager': 'ft',
        'priv_win': 'tools', 'pipe_sett': 'tools', 'l_holder': 'tools',
    },
    'page': {                   # sketch 1.5; the port pages all stay (a port is basic equipment)
        'general_settings': 'term', 'stat_settings': 'term', 'port': 'term', 'beacon_settings': 'term',
        'F-Text': 'term', 'cfg_monc_tab': 'term', 'notify_settings': 'term', 'cfg_transfer_tab': 'term',
        'db_settings': 'term', 'net_inventory_settings': 'term',
        'prp_settings': 'prp', 'Digipeater': 'node', 'MCast': 'node', 'RX-Echo': 'node',
        'dx_mode_settings': 'auto', 'converse_settings': 'converse', 'web_settings': 'web',
        'remote_gui_settings': 'web', 'ft_settings': 'ft',
        'printer_settings': 'tools', '1-Wire': 'tools', 'GPIO': 'auto',      # N194 b (R72 PRIO 106)
        'mqtt_settings': 'auto',                                            # N195 (R72 PRIO 107 step 6)
    },
    'side': {
        'kanal': 'term', 'global': 'term', 'connects': 'term', 'mh': 'term', 'monitor': 'term',
        'tracer': 'aprs', 'aprs': 'aprs', 'routing': 'node', 'schema': 'node',
        'bbs': 'bbs', 'boxmail': 'bbs', 'prp': 'prp', 'plot': 'stat',
        'gpio': 'auto',         # P182: GPIO status of the Dire Wolf ports, with the GPIO settings page
    },
    'wizard': {
        'port': 'term', 'beacon': 'term', 'aprs': 'aprs', 'node': 'node', 'netrom': 'node', 'tnn': 'node',
        'converse': 'converse', 'bbs': 'bbs', 'access': 'tools', 'modules': 'term',
    },
    'alarm': {                  # icon ids of gui/guiMain/frames/guiMain_AlarmFrame.STATUS_FRM_CFG
        'diesel': 'term', 'conn_block': 'term', 'beacon': 'term', 'bell': 'term', 'dx_alarm': 'term',
        'tracer': 'aprs', 'new_aprs_mail': 'aprs', 'rx_echo': 'node', 'router': 'node',
        'bbs_fwd': 'bbs', 'new_mail': 'bbs', 'security': 'sec', 'remote_lock': 'sec', 'web': 'web',
        'rgui': 'term',         # PRIO 173: a remote GUI logged in - always shown (mandatory module), a warning
    },
    'global': {
        'sound': 'term', 'language': 'term', 'beacon': 'term', 'bell': 'term', 'dx_alarm': 'term',
        'fwd_on': 'bbs', 'tracer': 'aprs', 'auto_tracer': 'aprs', 'dx_mode': 'auto', 'rx_echo': 'node',
    },
}
KINDS = tuple(OWNER)


def normalize(cfg) -> dict:
    """ a stored value -> {'profile', 'on'}; unknown or broken -> the factory value 'all' """
    if not isinstance(cfg, dict):
        return dict(DEFAULT_CFG, on=[])
    profile = cfg.get('profile')
    on = cfg.get('on')
    on = [m for m in on if m in MODULE_IDS] if isinstance(on, (list, tuple)) else []
    if profile == CUSTOM:
        return {'profile': CUSTOM, 'on': sorted(set(on) | MANDATORY, key=MODULE_IDS.index)}
    if profile not in PROFILES:
        profile = DEFAULT_PROFILE
    return {'profile': profile, 'on': []}


def modules_on(cfg) -> frozenset:
    """ the modules shown with this config value """
    cfg = normalize(cfg)
    if cfg['profile'] == CUSTOM:
        return frozenset(cfg['on'])
    return PROFILES[cfg['profile']]


def module_of(kind: str, key: str):
    """ the module of a GUI part; None = not mapped (then it is shown, never hidden by a gap in the table) """
    return OWNER.get(kind, {}).get(key)


def is_on(kind: str, key: str, cfg) -> bool:
    """ is this GUI part shown? Parts without a module are shown (fail open: hiding must never lose a part) """
    mod = module_of(kind, key)
    return mod is None or mod in modules_on(cfg)


def off_keys(kind: str, cfg) -> frozenset:
    """ the keys of one kind hidden with this config value (e.g. the side pages for set_module_pages_off) """
    on = modules_on(cfg)
    return frozenset(k for k, mod in OWNER.get(kind, {}).items() if mod not in on)


def profile_of(on) -> str:
    """ a set of modules -> the profile it matches, else 'custom' (a tick away from the profile, sketch 2) """
    on = frozenset(on) | MANDATORY
    for pid in PROFILE_ORDER:
        if PROFILES[pid] == on:
            return pid
    return CUSTOM


def make_cfg(on) -> dict:
    """ the value to store for a set of modules """
    pid = profile_of(on)
    if pid != CUSTOM:
        return {'profile': pid, 'on': []}
    return normalize({'profile': CUSTOM, 'on': list(on)})
