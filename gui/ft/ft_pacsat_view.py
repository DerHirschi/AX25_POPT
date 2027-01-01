"""
Tk-free view model of the PACSAT tab of the FT manager (DEV-FileTransfer, N181/N182; berichte/PACSAT_GUI_SKIZZE.md).

The tab shows the snapshot pacsat.state (ax25/ax25_ft/pacsat/pb_ui_port.py) and only formats what these functions
return; tests need no display. get(key) -> text is the string table getter of the window.

    switch_text(state, get)          the head line: reception, requests, broadcast with their ports
    key_rows(state, get, now)        {iid: values} of the keys in work
    received_rows(state, get)        {iid: values} of the finished files (quarantine)
    server_rows(state, get, now)     {iid: values} of the heard servers
    own_rows(state, get)             {iid: values} of the out folder, with the file id of the rotation
    air_text(state, get)             air time per port of the own server
    counter_rows(state, get)         the counters (collapsed table): short name, reception, sending
    hint_text(state, get)            what to do when everything is off or the service has not started
    help_text(get)                   the text of the help button
    error_text(reason, get)          a failure key of a pacsat.* command in the GUI language
    find_entry(state, entry)         (tree, iid) for open_pacsat(entry=...): a key, a source call or a server call
    limits_form(ft_cfg)              start texts of the limits area (LIMITS, audit R70 M2)
    collect_limits(form, ft_cfg, get) -> (new ft_cfg, [(key, error text)]): nothing is written with errors
"""
import re
import time

from ax25.ax25_ft.ft_fmt import fmt_size
from cfg.ft_cfg import MAX_CALLS, PB_MAX_DEST, PB_MAX_TYPES, RANGES, base_call, dest_entries, normalize_ft_cfg, tx_path
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

BAR_CELLS = 10
STATE_KEYS = {'provisional': 'ft_pb_st_provisional', 'active': 'ft_pb_st_active'}
ERROR_KEYS = ('pb_not_running', 'pb_no_key', 'pb_no_file', 'pb_req_gap', 'pb_req_no_holes', 'pb_req_no_link',
              'pb_req_off', 'pb_req_no_key', 'pb_req_port_off', 'pb_out_link', 'pb_out_missing', 'pb_out_data_dir',
              'pb_out_too_large', 'pb_out_not_regular', 'pb_out_name', 'pb_out_error')
SERVER_FILES_SHOWN = 3
# the limits area (audit R70 M2, R72 receive): ft_cfg key, kind ('int' with RANGES, 'bool', 'hours', 'path',
# 'dest', 'calls', 'types'), unit (a string key if it starts with 'ft_'); label key ft_pbl_<key>; the box is
# LIMIT_BOX[key prefix]. Only pb_tx_pfh_every and pb_tx_hole_gap_s stay in the config file
# (gui/settings/ft_model.CONFIG_ONLY gives the reason); ft_model.PACSAT_TAB lists these keys
LIMITS = (('pb_tx_hours', 'hours', ''), ('pb_tx_path', 'path', ''), ('pb_tx_airtime_pct', 'int', '%'),
          ('pb_tx_max_size_kb', 'int', 'KiB'), ('pb_tx_max_files', 'int', ''),
          ('pb_tx_req_per_call_h', 'int', ''), ('pb_tx_dir', 'bool', ''),
          ('pb_tx_user_max_kb', 'int', 'KiB'), ('pb_tx_user_per_day', 'int', ''), ('pb_tx_user_max_files', 'int', ''),
          ('pb_tx_user_total_kb', 'int', 'KiB'),
          ('pb_quiet_s', 'int', 's'),
          ('pb_req_max_per_hour', 'int', ''), ('pb_req_min_gap_s', 'int', 's'), ('pb_req_dest', 'dest', ''),
          ('pb_rx_allow_calls', 'calls', ''), ('pb_rx_deny_calls', 'calls', ''), ('pb_rx_max_size_kb', 'int', 'KiB'),
          ('pb_rx_deny_types', 'types', ''), ('pb_rx_max_active', 'int', ''), ('pb_store_budget_mb', 'int', 'MiB'),
          ('pb_part_keep_days', 'int', 'ft_unit_days'), ('pb_monitor', 'bool', ''))
LIMIT_BOXES = ('ft_pb_lim_srv', 'ft_pb_lim_req', 'ft_pb_lim_rx', 'ft_pb_lim_user')


def limit_box(key: str) -> int:
    """ 0 own server, 1 requests and channel, 2 receive, 3 users of FS PACSAT (R72 PRIO 110) """
    if key.startswith('pb_tx_user_'):
        return 3
    if key.startswith('pb_tx_'):
        return 0
    if key.startswith(('pb_req_', 'pb_quiet')):
        return 1
    return 2


def _split(text: str) -> list:
    return [part for part in re.split(r'[\s,;]+', text) if part]
_HOURS = re.compile(r'^([01]?[0-9]|2[0-3])-([01]?[0-9]|2[0-4])\Z')     # as cfg/ft_cfg (normalize_ft_cfg)
# the counters of pb_rx / pb_req / pb_tx with a short name (ft_pbc_<name>, 11 languages); another one shows its key
COUNTERS = frozenset((
    'bad_request', 'bits', 'block_mode', 'crc_bad', 'crc_swapped', 'not_broadcast', 'overflow', 'short', 'version',
    'active_timeout', 'after_complete', 'beyond_max', 'beyond_size', 'body_bad', 'budget_drop',
    'complete', 'conflict', 'dir', 'dir_req', 'dir_too_big', 'duplicate', 'id_reused', 'not_pacsat', 'not_ui',
    'own_call', 'pfh_bad', 'port_off', 'provisional_budget', 'provisional_limit', 'provisional_timeout', 'refused',
    'refused_active', 'refused_call', 'refused_expired', 'refused_size', 'refused_store', 'refused_type', 'req_bad',
    'req_cancel_piece', 'req_flood', 'req_holes', 'req_holes_dropped', 'req_hour_limit', 'req_outside_window',
    'req_refused', 'req_sent', 'req_start', 'req_stop_ignored', 'req_suppressed', 'req_unknown', 'request_heard',
    'store_error', 'too_many_holes', 'tx_airtime', 'tx_dir', 'tx_no_baud', 'tx_not_regular', 'tx_paclen',
    'tx_refused', 'tx_rotation_full', 'tx_too_large'))


def _ports(ports) -> str:
    return ', '.join(str(p) for p in ports or ())


def _switch(on: bool, ports, get) -> str:
    if not on:
        return get('ft_pb_off')
    return get('ft_pb_on_ports').format(_ports(ports)) if ports else get('ft_pb_on_noport')


def switch_text(state: dict, get) -> tuple:
    """ (kind, text): kind for show_state ('up' something on, 'off' all off); text: the three switches """
    sw = (state or {}).get('switches') or {}
    text = '   '.join((get('ft_pb_sw_rx').format(_switch(sw.get('rx'), sw.get('rx_ports'), get)),
                       get('ft_pb_sw_req').format(_switch(sw.get('req'), sw.get('req_ports'), get)),
                       get('ft_pb_sw_tx').format(_switch(sw.get('tx'), sw.get('tx_ports'), get))))
    return ('up' if any(sw.get(k) for k in ('rx', 'req', 'tx')) else 'off'), text


def settings_path(get) -> str:
    """ where the PACSAT switches are: Settings › File transfer › File area, in the GUI language """
    return ' › '.join((get('ft_btn_settings'), get('ft_settings'), get('ft_grp_share')))


def help_text(get) -> str:
    return get('ft_pb_help').format(settings_path(get))


def hint_text(state: dict, get) -> str:
    """ the line under the head: what to do when nothing is on or the service has not started yet """
    sw = (state or {}).get('switches') or {}
    if not any(sw.get(k) for k in ('rx', 'req', 'tx')):
        return get('ft_pb_all_off').format(settings_path(get))
    if not (state or {}).get('running'):
        return get('ft_pb_not_running')
    return ''


def ago(seconds, get) -> str:
    """ 'vor 40 s', 'vor 2 min', 'vor 3 h', 'vor 2 d'; '' for no time """
    try:
        s = max(0, int(seconds))
    except (TypeError, ValueError, OverflowError):
        return ''
    if s < 60:
        return get('ft_pb_ago_s').format(s)
    if s < 3600:
        return get('ft_pb_ago_min').format(s // 60)
    if s < 86400:
        return get('ft_pb_ago_h').format(s // 3600)
    return get('ft_pb_ago_d').format(s // 86400)


def _when(stamp, now) -> float:
    try:
        stamp = float(stamp or 0)
    except (TypeError, ValueError):
        return -1.0
    return now - stamp if stamp > 0 else -1.0


def key_rows(state: dict, get, now: float = None) -> dict:
    """ keys in work: sender, file, have (%), holes, state, last heard (the size shows once the file is done) """
    now = time.time() if now is None else now
    rows = {}
    for k in (state or {}).get('keys') or ():
        size = int(k.get('size') or 0)
        have = int(k.get('have') or 0)
        pct = f'{min(100, have * 100 // size)} %' if size > 0 else '–'
        holes = int(k.get('holes', -1))
        since = _when(k.get('last'), now)
        rows[str(k.get('key', ''))] = (
            k.get('source', ''), k.get('name') or get('ft_pb_no_head'), pct,
            str(holes) if holes >= 0 else '–', get(STATE_KEYS.get(k.get('state'), 'ft_pb_st_active')),
            ago(since, get) if since >= 0 else '')
    return rows


def received_rows(state: dict, get) -> dict:
    """ finished files: iid 'CALL/name' (pacsat.delete_received takes both) """
    rows = {}
    for r in (state or {}).get('received') or ():
        call, name = str(r.get('call', '')), str(r.get('name', ''))
        stamp = float(r.get('time') or 0)
        when = date_fmt.strftime('%d.%m. %H:%M', time.localtime(stamp)) if stamp > 0 else ''
        rows[f'{call}/{name}'] = (call, name, fmt_size(r.get('size'), get), when)
    return rows


def server_rows(state: dict, get, now: float = None) -> dict:
    """ heard servers: call, port, last heard, their directory (from file headers and 0xBD frames) """
    now = time.time() if now is None else now
    rows = {}
    for s in (state or {}).get('servers') or ():
        files = s.get('files') or ()
        if files:
            names = ', '.join(f"{f.get('name', '')} {fmt_size(f.get('size'), get)}"
                              for f in list(files)[:SERVER_FILES_SHOWN])
            if len(files) > SERVER_FILES_SHOWN:
                names += ', …'
            text = get('ft_pb_files_n').format(len(files), names)
        else:
            text = get('ft_pb_files_none')
        since = _when(s.get('last'), now)
        rows[f"{s.get('port', '')}/{s.get('call', '')}"] = (s.get('call', ''), str(s.get('port', '')),
                                                           ago(since, get) if since >= 0 else '', text)
    return rows


def own_rows(state: dict, get) -> dict:
    """ the out folder: name (with the call of a user who put it in), file id in the rotation (or 'waits' until the
        next scan), size, changed; the key stays the plain name """
    ids = {str(f.get('name', '')): int(f.get('file_id', 0)) for f in (state or {}).get('rotation') or ()}
    rows = {}
    for f in (state or {}).get('out') or ():
        name = str(f.get('name', ''))
        stamp = float(f.get('time') or 0)
        fid = ids.get(name)
        owner = str(f.get('owner') or '')       # R72 PRIO 110: a user's broadcast (FS PACSAT) shows its call
        rows[name] = (f'{name} ({owner})' if owner else name, f'0x{fid:04X}' if fid is not None else get('ft_pb_id_wait'), fmt_size(f.get('size'), get),
                      date_fmt.strftime('%d.%m. %H:%M', time.localtime(stamp)) if stamp > 0 else '')
    return rows


def air_bar(used: float, cap: float) -> str:
    """ the used share of the cap in BAR_CELLS cells (text: colour is never the only signal) """
    try:
        part = 0.0 if cap <= 0 else max(0.0, min(1.0, float(used) / float(cap)))
    except (TypeError, ValueError):
        part = 0.0
    full = int(round(part * BAR_CELLS))
    return '█' * full + '░' * (BAR_CELLS - full)


def air_text(state: dict, get) -> str:
    """ one line per port of the own server; a hint when nothing was sent or the window is closed """
    state = state or {}
    sw = state.get('switches') or {}
    lines = []
    for port, a in sorted((state.get('air') or {}).items()):
        if not int(a.get('baud') or 0):
            lines.append(get('ft_pb_air_nobaud').format(port))
            continue
        used, cap = float(a.get('used_pct') or 0), float(a.get('cap_pct') or 0)
        line = get('ft_pb_air').format(port, air_bar(used, cap), f'{used:g}', f'{cap:g}')
        wait = float(a.get('next_burst_s') or 0)
        if wait > 0:
            line += ' · ' + get('ft_pb_air_next').format(int(round(wait)))
        lines.append(line)
    if not lines:
        lines.append(get('ft_pb_air_none'))
    if sw.get('tx') and not state.get('tx_in_window', True):
        lines.append(get('ft_pb_out_window').format(sw.get('tx_hours', '')))
    return '\n'.join(lines)


def counter_name(name: str, get) -> str:
    """ the short name of a counter in the GUI language; an unknown counter keeps its key """
    return get('ft_pbc_' + name) if name in COUNTERS else str(name)


def counter_rows(state: dict, get) -> dict:
    """ {counter: (short name, reception, sending)} sorted by the shown name; '' where a side has not counted it """
    state = state or {}
    rx, tx = state.get('rx_counters') or {}, state.get('tx_counters') or {}
    rows = sorted(((counter_name(k, get), k) for k in set(rx) | set(tx)), key=lambda r: (r[0].casefold(), r[1]))
    return {k: (name, str(rx[k]) if k in rx else '', str(tx[k]) if k in tx else '') for name, k in rows}


def error_text(reason, get) -> str:
    """ a failure key of a pacsat.* command in the GUI language; anything else (a check of the facade) unchanged """
    text = str(reason or '').strip()
    from gui.ft.ft_view import net_refusal_text
    net = net_refusal_text(text, get)       # R73 R4: a refusal of the core for a remote GUI
    if net:
        return net
    for key in ERROR_KEYS:
        if text == key or text.endswith(': ' + key) or text.endswith(' ' + key):
            return get('ft_pb_err_' + key[3:])
    return text


def find_entry(state: dict, entry) -> tuple:
    """ ('keys' | 'servers', iid) for open_pacsat(entry=...): a key, the source call of a key or a server call;
        ('', '') when nothing matches """
    want = str(entry or '').strip()
    if not want:
        return '', ''
    up = want.upper()
    for k in (state or {}).get('keys') or ():
        if str(k.get('key', '')) == want:
            return 'keys', want
    for k in (state or {}).get('keys') or ():
        if str(k.get('source', '')).upper() == up:
            return 'keys', str(k.get('key', ''))
    for s in (state or {}).get('servers') or ():
        if str(s.get('call', '')).upper() == up:
            return 'servers', f"{s.get('port', '')}/{s.get('call', '')}"
    return '', ''


# ---------------------------------------------------------------------- limits area (audit R70 M2)
def limits_form(ft_cfg: dict) -> dict:
    """ {key: text} of the limits area from the current ft_cfg """
    cfg = normalize_ft_cfg(ft_cfg or {})
    out = {}
    for key, kind, _unit in LIMITS:
        value = cfg.get(key)
        if kind == 'bool':
            out[key] = bool(value)
        elif kind in ('dest', 'calls', 'types'):
            out[key] = ', '.join(str(item) for item in value or ())
        else:
            out[key] = str(value if value is not None else '')
    return out


def collect_limits(form: dict, ft_cfg: dict, get):
    """ -> (new ft_cfg, errors [(key, text)]); only the LIMITS keys change, the rest of ft_cfg stays as it is
    (write under cfg.ft_cfg.FT_CFG_LOCK, read ft_cfg there) """
    new = dict(normalize_ft_cfg(ft_cfg or {}))
    errors = []
    for key, kind, _unit in LIMITS:
        label = get('ft_pbl_' + key)
        if kind == 'bool':
            new[key] = bool((form or {}).get(key))
            continue
        text = str((form or {}).get(key, '')).strip()
        if kind == 'calls':
            items = _split(text)
            calls = [base_call(item) for item in items]
            bad = [item for item, call in zip(items, calls) if not call]
            if bad or len(items) > MAX_CALLS:
                errors.append((key, get('ft_pb_err_calls').format(label, bad[0] if bad else len(items))))
                continue
            new[key] = calls
        elif kind == 'types':
            items = _split(text)
            numbers = [int(item) for item in items if item.isdigit() and int(item) <= 255]
            if len(numbers) != len(items) or len(items) > PB_MAX_TYPES:
                errors.append((key, get('ft_pb_err_types').format(label, PB_MAX_TYPES)))
                continue
            new[key] = numbers
        elif kind == 'int':
            low, high = RANGES[key]
            try:
                number = int(text)
            except ValueError:
                errors.append((key, get('ft_err_int').format(label)))
                continue
            if not low <= number <= high:
                errors.append((key, get('ft_err_range').format(label, low, high)))
                continue
            new[key] = number
        elif kind == 'hours':
            if text and not _HOURS.match(text):
                errors.append((key, get('ft_pb_err_hours').format(label)))
                continue
            new[key] = text
        elif kind == 'path':
            path = tx_path(text)
            if text and not path:
                errors.append((key, get('ft_pb_err_path').format(label)))
                continue
            new[key] = path
        elif kind == 'dest':
            items = [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]
            entries = dest_entries(items)
            if len(entries) != len(items) or len(items) > PB_MAX_DEST:
                errors.append((key, get('ft_pb_err_dest').format(label)))
                continue
            new[key] = entries
    return normalize_ft_cfg(new), errors
