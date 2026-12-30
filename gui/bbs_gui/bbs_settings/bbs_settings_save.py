"""
BBS settings window (PRIO 68 BS2): the one save path and the error lines, Tk-free.

The window saves through the command bbs.cfg_apply (bbs/bbs_ui_port_settings.py: BBS.apply_cfg, without a running
BBS bbs_cfg_check.apply_offline): the same check for GUI, CLI and Web, nothing is set when it finds an error;
wire_error() takes its errors back from the wire form. error_lines() turns the errors
(field, string_tab_key, value) of the tab models and of bbs_cfg_check.check_all into sentences that name the
field; tab_of() tells which tab shows the field, so the window can bring it to the front.
"""
from fnc.str_fnc import get_strTab

GENERAL_FIELDS = ('user', 'sysop', 'regio', 'sysop_msg_to', 'enable_fwd', 'auto_conn', 'single_auto_conn', 'bin_mode',
                  'pn_auto_path', 'local_dist', 'local_theme', 'block_bbs', 'block_call', 'fwd_balance_fail_h')
# label keys of fields; a field without one is shown by its name
LABEL_KEY = {
    'user': 'bbs_lbl_user', 'sysop': 'bbs_lbl_sysop', 'regio': 'bbs_lbl_regio', 'sysop_msg_to': 'bbs_lbl_sysop_msg_to',
    'enable_fwd': 'bbs_lbl_enable_fwd', 'auto_conn': 'bbs_lbl_auto_conn', 'bin_mode': 'bbs_lbl_bin_mode',
    'pn_auto_path': 'bbs_lbl_pn_auto_path', 'fwd_balance_fail_h': 'bbs_lbl_fwd_balance_fail_h',
    'local_dist': 'bbs_sett_local_dist', 'local_theme': 'bbs_sett_local_theme',
    'block_bbs': 'bbs_sett_block_bbs', 'block_call': 'bbs_sett_block_call',
    'web_bl_dist': 'bbs_lbl_web_bl_dist',
    'footer_extra': 'bbs_lbl_footer_extra',         # R65 L7: mail footer (cfg area pms_footer)
    'block_time': 'bbs_lbl_block_time', 'send_limit': 'bbs_lbl_send_limit', 'conn_limit': 'bbs_lbl_conn_limit',
    # partner (BS3)
    'dest_call': 'bbs_lbl_dest_call', 'via_calls': 'bbs_lbl_via_calls', 'axip_add': 'bbs_lbl_axip_host',
    'port_id': 'bbs_lbl_port', 'fwd_mode': 'bbs_fwd_mode', 'sf_pw_type': 'bbs_fwd_sf_pw',
    'reverseFWD': 'bbs_lbl_reverseFWD', 'noConnect': 'noConnect', 't_o_next_conn': 'conn_intervall',
    't_o_dead_conn': 'conn_timeout', 't_o_increment': 'bbs_lbl_t_o_increment', 'fwd_in_l4': 'bbs_fwd_in_l4',
    'fwd_on_beacon': 'bbs_fwd_on_beacon', 'pn_fwd_alter_path': 'bbs_lbl_pn_fwd_alter_path',
    # routing switches (BS4)
    'pn_fwd': 'bbs_lbl_pn_fwd', 'bl_fwd': 'bbs_lbl_bl_fwd', 'pn_prio': 'bbs_lbl_pn_prio',
    'pn_fwd_auto_path': 'bbs_lbl_pn_fwd_auto_path', 'fwd_balance_pn': 'bbs_lbl_fwd_balance_pn',
    'pn_back_route': 'bbs_lbl_pn_back_route',       # PRIO 154 T2
    'fwd_bl_group': 'bbs_lbl_fwd_bl_group',         # PRIO 58d
    'conn_window': 'bbs_lbl_conn_window', 'pn_window': 'bbs_lbl_pn_window',     # Block A S2
    'bl_window': 'bbs_lbl_bl_window',
    # 7PLUS files (R69 BBS-168, tab attach_settings)
    'attach_bl': 'bbs_lbl_attach_bl', 'attach_unzip': 'bbs_lbl_attach_unzip',
    'attach_bl_max_kb': 'bbs_lbl_attach_bl_max_kb', 'attach_bl_max_parts': 'bbs_lbl_attach_bl_max_parts',
    'attach_bl_day_max': 'bbs_lbl_attach_bl_day_max', 'attach_pn_day_kb': 'bbs_lbl_attach_pn_day_kb',
    # A7 housekeeping (tab hk_settings, cfg area bbs_hk_cfg: fields 'bbs_hk_cfg.<key>')
    'hk_on': 'bbs_lbl_hk_on', 'hk_dry_run': 'bbs_lbl_hk_dry_run', 'hk_pn_read_days': 'bbs_lbl_hk_pn_read_days',
    'hk_pn_unread_days': 'bbs_lbl_hk_pn_unread_days', 'hk_pn_fwd_days': 'bbs_lbl_hk_pn_fwd_days',
    'hk_bl_days': 'bbs_lbl_hk_bl_days', 'hk_trash_days': 'bbs_lbl_hk_trash_days',
    'hk_lifetime': 'bbs_lbl_hk_lifetime', 'hk_lifetime_max': 'bbs_lbl_hk_lifetime_max',
    'hk_lifetime_min_pn': 'bbs_lbl_hk_lifetime_min_pn', 'hk_archive': 'bbs_lbl_hk_archive',
    'hk_archive_keep': 'bbs_lbl_hk_archive_keep', 'hk_hold_hours': 'bbs_lbl_hk_hold_hours',
    'hk_noroute_return_days': 'bbs_lbl_hk_noroute_return_days',
    **{key: f'bbs_lbl_{key}' for key in ('hk_return_lines', 'hk_return_per_day', 'hk_portion', 'hk_max_portions')},
    'hk_rules': 'bbs_grp_hk_rules',
}
ATTACH_FIELDS = ('attach_bl', 'attach_unzip', 'attach_bl_max_kb', 'attach_bl_max_parts', 'attach_bl_day_max',
                 'attach_pn_day_kb')
# BS4 routing tab: per group (title, main switch, rows (row label, forward list, block list), more switches).
# The tab builds its grid from it; a list field is named 'group · row · column' in error lines.
ROUTE_LAYOUT = (
    ('bbs_grp_route_pn', 'pn_fwd', (('bbs_route_row_bbs', 'pn_fwd_bbs_out', 'pn_fwd_not_bbs_out'),
                                    ('bbs_route_row_h', 'pn_fwd_h_out', 'pn_fwd_not_h_out'),
                                    ('bbs_route_row_call', 'pn_fwd_call_out', 'pn_fwd_not_call_out')),
     ('pn_prio', 'pn_fwd_auto_path', 'pn_back_route', 'fwd_balance_pn')),
    ('bbs_grp_route_bl', 'bl_fwd', (('bbs_route_row_dist', 'bl_dist_out', 'bl_dist_not_out'),
                                    ('bbs_route_row_top', 'bl_top_out', 'bl_top_not_out')),
     ()),
)
ROUTE_COLS = ('bbs_route_col_allow', 'bbs_route_col_block')
ROUTE_LABEL = {field: (group, row, ROUTE_COLS[n])
               for group, _sw, rows, _more in ROUTE_LAYOUT for row, *fields in rows for n, field in enumerate(fields)}
ROUTING_FIELDS = ('pn_fwd', 'bl_fwd', 'pn_prio', 'pn_fwd_auto_path', 'pn_back_route', 'fwd_balance_pn', 'fwd_bl_group',
                  'conn_window', 'pn_window', 'bl_window')
PARTNER_TAB_FIELDS = ('pn_fwd_alter_path',)        # a routing switch shown in the partner editor (BS3)
HK_AREA = 'bbs_hk_cfg'              # A7: the housekeeping part shows every field of it
MAX_LINES = 8                       # more errors: the first ones and '+n'


def wire_error(error) -> tuple:
    """ an error of bbs.cfg_apply as it came over the wire ([field, key, value], tuples as lists) -> the
        (field, key, value) of bbs_cfg_check; a list value goes back to the tuple of format arguments """
    field, key, value = (tuple(error or ()) + ('', '', ''))[:3]
    return str(field), str(key), tuple(value) if isinstance(value, list) else value


def _split(field: str) -> tuple:
    """ 'MD2BBS.port_id' -> ('MD2BBS', 'port_id'); '1.send_limit' -> ('1', 'send_limit'); 'user' -> ('', 'user') """
    head, _sep, tail = str(field).partition('.')
    return (head, tail) if tail else ('', head)


def tab_of(field: str) -> str:
    """ Name of the tab (BBSSettingsMain._win_tab) that shows the field. """
    owner, name = _split(field)
    if owner == HK_AREA:
        return 'hk_settings'
    if 'swap_tab' in (owner, name):         # PRIO 185: the SWAP rules (dialog of the Reject / Hold tab)
        return 'reject_settings'
    if not owner:
        return 'attach_settings' if name in ATTACH_FIELDS else 'general_settings'
    if owner.isdigit():
        return 'fwd_port_settings'
    if name in PARTNER_TAB_FIELDS:
        return 'fwd_settings'
    if name in ROUTING_FIELDS or name.startswith(('pn_fwd_', 'bl_')):
        return 'routing_settings'
    return 'fwd_settings'


def _text(key: str, lang: int) -> str:
    return get_strTab(key, lang, warning=False).strip().rstrip(':').strip()


def field_label(field: str, lang: int) -> str:
    owner, name = _split(field)
    if owner == HK_AREA:
        name = name.partition('.')[0]           # 'hk_rules.value': the rules box
    if 'swap_tab' in (owner, name):
        nr = f' {int(name) + 1}' if owner and name.isdigit() else ''
        return _text('bbs_swap_btn', lang).rstrip('. …') + nr
    key = LABEL_KEY.get(name)
    if name in ROUTE_LABEL:
        label = ' · '.join(_text(k, lang) for k in ROUTE_LABEL[name])
    else:
        label = _text(key, lang) if key else name
    if not owner or owner == HK_AREA:
        return label
    if owner.isdigit():
        return f"Port {owner} · {label}"
    return f"{owner} · {label}"


def error_line(error, lang: int) -> str:
    field, key, value = (tuple(error) + ('', '', ''))[:3]
    args = value if isinstance(value, tuple) else (value,)
    text = get_strTab(key, lang, warning=False)
    try:
        text = text.format(*args)
    except (IndexError, KeyError, ValueError):
        pass                        # a text without (or with other) fields: shown as it is
    return f"{field_label(field, lang)}: {text}"


def error_lines(errors, lang: int) -> list:
    lines = [error_line(err, lang) for err in errors or ()]
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"+{len(lines) - MAX_LINES}"]
    return lines


def first_tab(errors) -> str:
    for err in errors or ():
        return tab_of(err[0])
    return ''
