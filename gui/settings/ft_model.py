"""
Tk-free model of the settings tab "File transfer" (DEV-FileTransfer S6, SKIZZE_FT_GUI section 4).

    GROUPS                              sub-tab -> fields (key, type, unit key or choices)
    form_from_cfg(ft_cfg, log_cfg)      start values for the widgets (strings / bools)
    collect(form, ft_cfg, log_cfg, lang, start) -> (new ft_cfg, new ft_log flag, errors)
    has_changes(form, ft_cfg, log_cfg, start)

start: the form as the tab showed it first. Only fields the user changed since then are put onto the current
ft_cfg, so a call remembered meanwhile by the accept bar ('always' / 'never', ft_ask.remember_call) is not
overwritten by the stale list of an open tab (R22c SOLL-1). Write under cfg.ft_cfg.FT_CFG_LOCK.

Limits come from cfg/ft_cfg.RANGES (one source with normalize_ft_cfg). Errors: (field, string key, args) for
SettingsTab.show_errors(); the field label is translated here already.
"""
import os
import unicodedata

from cfg.ft_cfg import BIN_TX_OK_LINE, MAX_CALLS, PB_MAX_PORT, PB_MAX_PORTS, RANGES, RX_POLICIES, RX_POLICIES_HEADLESS
from cfg.ft_cfg import base_call
from cfg.ft_cfg import normalize_ft_cfg
from fnc.str_fnc import get_strTab

LOG_KEY = 'ft_log'          # switch in log_cfg (DEV-Logs), shown in this tab
# ft_cfg keys without a field on this page. CONFIG_ONLY: in the config file only, each with its reason:
# - didadit_compress_types: types beyond gzip are not yet checked against WinSTOP (ax25/ax25_ft/ft_compress.py)
# - pb_tx_pfh_every: how often the own server repeats the file header; protocol tuning, the default matches the
#   ground programs, a wrong value only costs air time or slows late listeners
# - pb_tx_hole_gap_s: the least gap before a requested byte goes out again; flood protection of the own server,
#   only tests and channel experiments need another value
# - ftp_pasv_ports: the FTP data ports; the default (control port + 1 and + 2) fits, a list is needed only when
#   those ports are taken on the host (local only, never imported: ftp_ipoax25.md §2)
CONFIG_ONLY = frozenset(('didadit_compress_types', 'pb_tx_pfh_every', 'pb_tx_hole_gap_s', 'ftp_pasv_ports'))
# PACSAT_TAB: the PACSAT limits set in the file transfer manager, tab PACSAT, area "Limits" (gui/ft/ft_pacsat_view
# LIMITS; audit R70 M2, R72); this page keeps only the three switches with their ports (one row, RC gap audit)
PACSAT_TAB = frozenset(('pb_tx_hours', 'pb_tx_path', 'pb_tx_airtime_pct', 'pb_tx_max_size_kb', 'pb_tx_max_files',
                        'pb_tx_req_per_call_h', 'pb_tx_dir', 'pb_quiet_s', 'pb_req_max_per_hour', 'pb_req_min_gap_s',
                        'pb_req_dest', 'pb_rx_allow_calls', 'pb_rx_deny_calls', 'pb_rx_max_size_kb',
                        'pb_rx_deny_types', 'pb_rx_max_active', 'pb_store_budget_mb', 'pb_part_keep_days',
                        'pb_monitor', 'pb_tx_user_max_kb', 'pb_tx_user_per_day', 'pb_tx_user_max_files',
                        'pb_tx_user_total_kb'))
COMP_FAMILIES = ('sp', 'top')    # online compression of a connection (ax25/ax25_comp, doc/protokolle/comp.md)

# type: bool | int | calls | path | choice | ports; extra: unit string key (int), the choices (choice) or the
# ft_cfg key of the port list shown in the same row (ports: a switch plus its port ids)
GROUPS = {
    'ft_grp_rx': (
        ('rx_enabled', 'bool', None),
        ('rx_resume', 'bool', None),          # SAME_ROW: beside 'rx_enabled' (Mac fit R82 A4)
        ('rx_policy', 'choice', RX_POLICIES),
        ('rx_policy_headless', 'choice', RX_POLICIES_HEADLESS),
        ('rx_ask_timeout_s', 'int', 'ft_unit_s'),
        ('rx_allow_calls', 'calls', None),
        ('rx_deny_calls', 'calls', None),
        ('rx_dir', 'path', None),
        ('rx_max_size_kb', 'int', 'ft_unit_kib'),
        ('rx_batch_max_files', 'int', None),
        ('rx_batch_max_kb', 'int', 'ft_unit_kib'),
        ('rx_min_free_mb', 'int', 'ft_unit_mib'),
        ('rx_part_keep_days', 'int', 'ft_unit_days'),
        ('rx_part_max', 'int', None),
        ('didadit_resume_back', 'int', 'ft_unit_b'),
    ),
    'ft_grp_tx': (
        ('activity_timeout_s', 'int', 'ft_unit_s'),
        ('yapp_timeout_s', 'int', 'ft_unit_s'),
        ('yappc', 'bool', None),
        ('didadit_timeout_s', 'int', 'ft_unit_s'),
        ('didadit_timeout_ip_s', 'int', 'ft_unit_s'),
        ('didadit_blocksize', 'int', None),
        ('didadit_blocksize_ip', 'int', None),
        ('didadit_compress', 'bool', None),
        ('comp_allow_peer', 'bool', None),
        ('comp_family', 'choice', COMP_FAMILIES),
        ('bin_tx_ok_line', 'choice', BIN_TX_OK_LINE),
        ('bin_abort_drain_s', 'int', 'ft_unit_s'),
        ('history_max', 'int', 'ft_unit_entries'),
        ('history_days', 'int', 'ft_unit_days'),
        (LOG_KEY, 'bool', None),
    ),
    'ft_grp_share': (
        ('share_enabled', 'bool', None),
        ('share_max_file_kb', 'int', 'ft_unit_kib'),
        ('share_gets_per_hour', 'int', None),
        ('share_yapp_ri', 'bool', None),
        ('share_upload_enabled', 'bool', None),
        ('share_upload_max_file_kb', 'int', 'ft_unit_kib'),
        ('share_upload_call_kb', 'int', 'ft_unit_kib'),
        ('share_upload_total_kb', 'int', 'ft_unit_kib'),
        ('share_private_enabled', 'bool', None),
        ('pb_rx_enabled', 'ports', 'pb_rx_ports'),
        ('pb_req_enabled', 'ports', 'pb_req_ports'),
        ('pb_tx_enabled', 'ports', 'pb_tx_ports'),
    ),
    # PRIO 145: the server switch and its port are in Routing › Configuration › IP (as the other second listeners)
    'ft_grp_ftp': (
        ('ftp_anon_enabled', 'bool', None),
        ('ftp_plain_enabled', 'bool', None),
        ('ftp_dele_enabled', 'bool', None),
        ('ftp_lan_enabled', 'bool', None),
        ('ftp_lan_bind', 'ipv4', None),
        ('ftp_lan_port', 'int', None),
        ('ftp_idle_s', 'int', 'ft_unit_s'),
        ('ftp_call_kb_per_hour', 'int', 'ft_unit_kib'),
        ('ftp_call_up_kb_per_hour', 'int', 'ft_unit_kib'),
        ('ftp_anon_kb_per_hour', 'int', 'ft_unit_kib'),
        ('ftp_total_kb_per_hour', 'int', 'ft_unit_kib'),
    ),
}
# switch -> the switch before it, beside which it stands (one row frame), not in a row of its own: 'Receive' was 19 px too
# tall on the Mac (aqua, +10 %, R82 A4)
SAME_ROW = {'rx_resume': 'rx_enabled'}
# int fields in a row frame over all columns (label, spin box, unit): their long label does not widen the label
# column, which left the call lists too little room on 'Receive' (vps PL 41 px, R82 A4)
FULL_ROW = frozenset(('didadit_resume_back',))
# F1: a switch that asks before it goes on (the text key of the warning)
WARN_ON = {'ftp_plain_enabled': 'ft_warn_ftp_plain'}
NOPORT_ERR = {'pb_req_enabled': 'ft_err_pb_req_noport', 'pb_tx_enabled': 'ft_err_pb_tx_noport'}     # a 'ports' switch on without a port
CHOICE_TEXT = {'rx_policy': 'ft_pol_', 'rx_policy_headless': 'ft_pol_', 'bin_tx_ok_line': 'ft_okl_',
               'comp_family': 'ft_cfam_'}


def fields():
    for group in GROUPS.values():
        yield from group


def shown_keys() -> set:
    """ every ft_cfg key the tab shows (a 'ports' field shows two) """
    keys = set()
    for key, typ, extra in fields():
        keys.add(key)
        if typ == 'ports':
            keys.add(extra)
    return keys


def parse_ports(text: str):
    """ '1, 3' -> ([1, 3], None); a bad entry -> (None, the entry) """
    ports = []
    for raw in str(text or '').replace(';', ',').replace(' ', ',').split(','):
        raw = raw.strip()
        if not raw:
            continue
        if not raw.isdigit() or not 0 <= int(raw) <= PB_MAX_PORT:
            return None, raw[:6]
        if int(raw) not in ports:
            ports.append(int(raw))
    return ports[:PB_MAX_PORTS], None


def label_key(key: str) -> str:
    return 'ft_f_' + key


def choice_text(key: str, value: str, lang: int) -> str:
    return get_strTab(CHOICE_TEXT[key] + value, lang)


def form_from_cfg(ft_cfg: dict, log_cfg: dict) -> dict:
    cfg = normalize_ft_cfg(ft_cfg or {})
    form = {}
    for key, typ, extra in fields():
        if key == LOG_KEY:
            form[key] = bool((log_cfg or {}).get(LOG_KEY, False))
        elif typ == 'bool':
            form[key] = bool(cfg[key])
        elif typ == 'ports':
            form[key] = bool(cfg[key])
            form[extra] = ', '.join(str(p) for p in cfg[extra])
        elif typ == 'calls':
            form[key] = ', '.join(cfg[key])
        else:
            form[key] = str(cfg[key])
    return form


def _bad_dir(path: str) -> bool:
    """ control characters, or inside the file area / its quarantine (stations could fetch received files) """
    if any(unicodedata.category(c).startswith('C') for c in path):
        return True
    from ax25.ax25_ft.share_area import SHARE_ROOT, UPLOAD_ROOT
    try:
        real = os.path.realpath(os.path.abspath(path))
        for root in (SHARE_ROOT, UPLOAD_ROOT):
            root = os.path.realpath(os.path.abspath(root))
            if real == root or real.startswith(root + os.sep):
                return True
    except (OSError, ValueError):
        return True
    return False


def _dir_inside(key, path, old_cfg) -> bool:
    """ R83: a NEW target folder inside the PoPT folder or data/ (cfg/dir_rule; the stored one stays allowed) """
    from cfg.dir_rule import area_refusal
    return key == 'rx_dir' and bool(area_refusal('ft_cfg', {'rx_dir': path}, old_cfg or {}))


def dir_warning(old_cfg: dict, new_cfg: dict, lang: int = 0) -> str:
    """ R83: the text for a new target folder outside the PoPT folder ('' for none) - after the save """
    from cfg.dir_rule import area_warning
    if not area_warning('ft_cfg', old_cfg or {}, new_cfg or {}):
        return ''
    return get_strTab('dir_warn_outside', lang).format(get_strTab(label_key('rx_dir'), lang), new_cfg['rx_dir'])


def collect(form: dict, ft_cfg: dict, log_cfg: dict, lang: int = 0, start: dict = None, here: bool = True):
    """ -> (new ft_cfg, ft_log flag, errors); with errors the caller writes nothing. here: the GUI runs on the
        core's computer - the folder rule (cfg/dir_rule) is checked here as well (a remote GUI: by the core) """
    new = dict(normalize_ft_cfg(ft_cfg or {}))
    log_on = bool((log_cfg or {}).get(LOG_KEY, False))
    errors = []
    for key, typ, extra in fields():
        label = get_strTab(label_key(key), lang)
        value = form.get(key)
        if typ == 'ports':
            if start is not None and key in start and value == start[key] \
                    and form.get(extra) == start.get(extra):
                continue
            ports, bad = parse_ports(form.get(extra))
            if bad is not None:
                errors.append((extra, 'ft_err_port', (get_strTab(label_key(extra), lang), bad)))
                continue
            if value and not ports:         # on without a port receives nothing: say so instead of a dead switch
                errors.append((extra, NOPORT_ERR.get(key, 'ft_err_pb_noport'), (label,)))
                continue
            new[key], new[extra] = bool(value), ports
            continue
        if start is not None and key in start and value == start[key]:
            continue                        # not touched in the tab: keep the current value
        if key == LOG_KEY:
            log_on = bool(value)
        elif typ == 'bool':
            new[key] = bool(value)
        elif typ == 'choice':
            if value in extra:
                new[key] = value
        elif typ == 'int':
            low, high = RANGES[key]
            try:
                number = int(str(value).strip())
            except (TypeError, ValueError):
                errors.append((key, 'ft_err_int', (label,)))
                continue
            if not low <= number <= high:
                errors.append((key, 'ft_err_range', (label, low, high)))
                continue
            new[key] = number
        elif typ == 'calls':
            calls = []
            for raw in str(value or '').replace(';', ',').replace(' ', ',').split(','):
                if not raw.strip():
                    continue
                call = base_call(raw)
                if not call:
                    errors.append((key, 'ft_err_call', (label, raw.strip()[:12])))
                    break
                if call not in calls:
                    calls.append(call)
            new[key] = calls[:MAX_CALLS]
        elif typ == 'ipv4':
            import ipaddress
            try:
                new[key] = str(ipaddress.IPv4Address(str(value or '').strip()))
            except ValueError:
                errors.append((key, 'ft_err_ipv4', (label,)))
                continue
        elif typ == 'path':
            path = str(value or '').strip()
            if path and _bad_dir(path):
                errors.append((key, 'ft_err_dir', (label,)))
                continue
            if here and _dir_inside(key, path, ft_cfg):
                errors.append((key, 'dir_err_inside', (label,)))
                continue
            new[key] = path
    return normalize_ft_cfg(new), log_on, errors


def has_changes(form: dict, ft_cfg: dict, log_cfg: dict, start: dict = None) -> bool:
    new, log_on, errors = collect(form, ft_cfg, log_cfg, start=start)
    if errors:
        return True
    return new != normalize_ft_cfg(ft_cfg or {}) or log_on != bool((log_cfg or {}).get(LOG_KEY, False))
