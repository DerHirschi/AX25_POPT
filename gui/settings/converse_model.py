"""
Tk-free model of the settings tab "Converse" (gui/settings/guiConverseSettings.py, DEV-Converse).

The tab edits POPT_CFG['converse'] (cfg/converse_cfg.py): the flood limit of the local converse
and the conversd host links (TNN permlinks, PRIO 9). Checks use the same rules as the config
(normalize_*), so what the tab accepts is what the config keeps.

    form = form_from_cfg(cfg)
    entry, errors = parse_partner(name, call, mode, port_text, via_text, enabled, port_ids)
    links, errors = set_partner(links, entry, old_name)
    values, errors = parse_main(texts)
    cfg = build_cfg(old_cfg, values, links)       # unknown keys and other host_limits kept
    limits, errors = parse_limits(texts)          # U7-8: the link limits of LIMIT_KEYS (values['host_limits'])

An error is (field, string key, format args), as in gui/settings/settings_base.py.
"""
import re

from cfg.converse_cfg import (LIMITS, HOST_LIMIT_RANGES, LINK_MODES, MAX_HOST_LINKS, FALLBACK_MODES, base_call,
                              normalize_converse_cfg, normalize_host_link, normalize_hostname,
                              normalize_station_call, normalize_nodes_alias, parse_tcp_target,
                              tcp_target_text, normalize_bind, normalize_tcp_addr, TCP_PORT_DEFAULT)

_SPLIT = re.compile(r'[\s,;]+')
# U7-8: the host link limits the settings show - those LocalConverse takes over (_HOST_LIMIT_KEYS of
# cli/LocalConverse.py; a test keeps both equal), in the order of the form
# R73 (gap audit L2): links_max, host_timeout, link_fwd_lines, link_fwd_len too (every key of HOST_LIMIT_RANGES)
LIMIT_KEYS = ('links_max', 'host_timeout', 'link_rate_lines', 'link_rate_window', 'link_fwd_lines', 'link_fwd_len',
              'link_queue', 'dump_max', 'remote_users_max', 'dests_max', 'chan_per_remote', 'remote_members_link')
MAIN_KEYS = ('rate_lines', 'rate_window', 'host_enabled', 'hostname', 'host_ssid', 'station_call', 'trace',
             'web_hostnet', 'nodes_alias', 'tcp_listen', 'tcp_bind', 'tcp_listen_port')


def form_from_cfg(cfg) -> dict:
    """ Normalized copy: {'rate_lines', ..., 'links': [entries]} """
    clean = normalize_converse_cfg(cfg)
    form = {k: clean[k] for k in MAIN_KEYS}
    form['links'] = [dict(link, via=list(link['via'])) for link in clean['host_links']]
    form['host_limits'] = {k: clean['host_limits'].get(k, limit_default(k)) for k in LIMIT_KEYS}
    return form


def limit_default(key: str) -> int:
    """ built-in value of a host link limit (converse/hostcmds.py HOST_LIMITS) """
    from cfg.converse_const import HOST_LIMITS     # pure (R61)
    return HOST_LIMITS[key]


def parse_limits(texts: dict):
    """ {key: text} of LIMIT_KEYS -> (overrides, errors): only values that differ from the built-in one are
    kept (a later change of the built-in value reaches every station that did not set its own). An error is
    (field 'limit_<key>', 'cv_err_limit', (label key, low, high)). """
    result, errors = {}, []
    for key in LIMIT_KEYS:
        low, high = HOST_LIMIT_RANGES[key]
        try:
            number = int(str(texts.get(key, '')).strip())
        except (TypeError, ValueError):
            number = None
        if number is None or not low <= number <= high:
            errors.append(('limit_' + key, 'cv_err_limit', ('cv_lim_' + key, low, high)))
        elif number != limit_default(key):
            result[key] = number
    return result, errors


def _int_text(text, key: str, field: str, errors: list):
    low, high = LIMITS[key]
    try:
        number = int(str(text).strip())
    except (TypeError, ValueError):
        number = None
    if number is None or not low <= number <= high:
        errors.append((field, 'cv_err_range', (low, high)))
        return None
    return number


def parse_main(texts: dict):
    """ Texts/bools of the main fields -> (values, errors). Hostname '' = node call. """
    errors = []
    values = {
        'rate_lines':   _int_text(texts.get('rate_lines', ''), 'rate_lines', 'rate_lines', errors),
        'rate_window':  _int_text(texts.get('rate_window', ''), 'rate_window', 'rate_window', errors),
        'host_ssid':    _int_text(texts.get('host_ssid', ''), 'host_ssid', 'host_ssid', errors),
        'host_enabled': texts.get('host_enabled') is True,
        'trace':        texts.get('trace') is True,
        'web_hostnet':  texts.get('web_hostnet') is True,
        'tcp_listen':   texts.get('tcp_listen') is True,
    }
    # TCP server (PRIO 56 S2): an IP address to listen on, a port 1..65535
    bind = str(texts.get('tcp_bind', '127.0.0.1') or '').strip() or '127.0.0.1'
    if not is_ip(bind):
        errors.append(('tcp_bind', 'cv_err_bind', ()))
    values['tcp_bind'] = normalize_bind(bind)
    try:
        port = int(str(texts.get('tcp_listen_port', TCP_PORT_DEFAULT)).strip())
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        errors.append(('tcp_listen_port', 'cv_err_range', (1, 65535)))
    values['tcp_listen_port'] = port if 1 <= port <= 65535 else TCP_PORT_DEFAULT
    hostname = str(texts.get('hostname', '') or '').strip().lower()
    if hostname and not normalize_hostname(hostname):
        errors.append(('hostname', 'cv_err_hostname', ()))
    values['hostname'] = hostname
    # PRIO 55: '' = node call with host_ssid (choice 'none' of the list)
    values['station_call'] = normalize_station_call(texts.get('station_call', ''))
    # NODES alias of the converse station: '' = off; only with a converse station
    alias = ''.join(str(texts.get('nodes_alias', '') or '').split()).upper()
    if alias and normalize_nodes_alias(alias) != alias:
        errors.append(('nodes_alias', 'cv_err_nodes_alias', ()))
    elif alias and not values['station_call']:
        errors.append(('nodes_alias', 'cv_err_nodes_alias_station', ()))
    values['nodes_alias'] = normalize_nodes_alias(alias)
    return values, errors


def is_ip(text: str) -> bool:
    import ipaddress
    try:
        ipaddress.ip_address(str(text))
        return True
    except ValueError:
        return False


def station_choices(conv_calls, current: str) -> list:
    """ Calls for the converse station list: the CONV stations, sorted, and the set one even when it is
    no CONV station (any more), so the form never changes it unasked; '' (node call) is not in it """
    calls = sorted({str(c).upper() for c in conv_calls if c})
    if current and current not in calls:
        calls.append(current)
    return calls


def parse_via(text: str) -> list:
    return [part.upper() for part in _SPLIT.split(str(text or '').strip()) if part]


def tcp_text(link: dict) -> str:
    """ 'addr:port' of a 'tcp' partner for the editor field, the address of an 'accept' partner that
    may come over TCP (S2), '' for the others """
    if link.get('mode') == 'tcp':
        return tcp_target_text(link['addr'], link['tcp_port'])
    return link.get('addr', '') if link.get('mode') == 'accept' else ''


def parse_partner(name: str, call: str, mode: str, port_id, via_text: str, enabled: bool, port_ids,
                  host: str = '', tcp: str = '', fallback: str = '', to_radio: bool = False):
    """ Editor fields -> (entry, errors). port_id None = no port chosen. host: converse name of the
    partner, '' = automatic (taken at the first link). Mode 'tcp' (PRIO 56): tcp = 'addr[:port]',
    fallback '' | 'l2' | 'l4' (needs the call, 'l2' a port), to_radio = its lines may go on the air;
    the call may stay empty without a fallback (conversd has none). """
    errors = []
    host = str(host or '').strip().lower()
    call = str(call or '').strip().upper()
    name = str(name or '').strip().lower() or base_call(call).lower()
    via = parse_via(via_text)
    fallback = str(fallback or '') if mode == 'tcp' else ''
    target = None
    if mode not in LINK_MODES:
        errors.append(('mode', 'cv_err_mode', ()))
    probe = {'name': 'x', 'call': call, 'mode': 'accept', 'port_id': -1, 'via': []}
    tcp = str(tcp or '').strip()
    accept_addr = normalize_tcp_addr(tcp) if mode == 'accept' and tcp else ''
    if mode == 'accept' and tcp and not accept_addr:
        errors.append(('tcp', 'cv_err_tcp', ()))
    # conversd has no call: a 'tcp' partner without a fallback, an 'accept' partner with a TCP address
    no_call_ok = not call and ((mode == 'tcp' and not fallback) or bool(accept_addr))
    if not no_call_ok and normalize_host_link(probe) is None:
        errors.append(('call', 'cv_err_call', ()))
    elif not name or normalize_host_link(dict(probe, call='MD1AAA', name=name)) is None:
        errors.append(('name', 'cv_err_name', ()))
    if normalize_host_link(dict(probe, call='MD1AAA', via=via)) is None:
        errors.append(('via', 'cv_err_via', ()))
    if (mode == 'l2' or fallback == 'l2') and port_id not in port_ids:
        errors.append(('port', 'cv_err_port', ()))
    if host and normalize_host_link(dict(probe, call='MD1AAA', host=host)) is None:
        errors.append(('host', 'cv_err_name', ()))
    if mode == 'tcp':
        target = parse_tcp_target(tcp)
        if target is None:
            errors.append(('tcp', 'cv_err_tcp', ()))
        if fallback not in FALLBACK_MODES:
            errors.append(('fallback', 'cv_err_mode', ()))
    if errors:
        return None, errors
    l2_way = mode == 'l2' or fallback == 'l2'
    raw = {'name': name, 'call': call, 'mode': mode, 'port_id': port_id if port_id is not None else -1,
           'via': via if l2_way else [], 'enabled': enabled is not False, 'host': host}
    if mode == 'tcp':
        raw.update(addr=target[0], tcp_port=target[1], fallback=fallback, to_radio=bool(to_radio))
    elif accept_addr:
        raw.update(addr=accept_addr, to_radio=bool(to_radio))
    entry = normalize_host_link(raw)
    if entry is None:                       # not reached: every rule is checked above
        return None, [('call', 'cv_err_call', ())]
    return entry, []


def set_partner(links: list, entry: dict, old_name: str = None):
    """ Add entry or replace the partner old_name (or the one with the same name). (links, errors) """
    links = [dict(link) for link in links]
    names = [link['name'] for link in links]
    if old_name in names and old_name != entry['name'] and entry['name'] in names:
        return links, [('name', 'cv_err_name_used', (entry['name'],))]
    if old_name in names:
        links[names.index(old_name)] = dict(entry)
    elif entry['name'] in names:
        links[names.index(entry['name'])] = dict(entry)
    elif len(links) >= MAX_HOST_LINKS:
        return links, [('name', 'cv_err_too_many', (MAX_HOST_LINKS,))]
    else:
        links.append(dict(entry))
    return links, []


def remove_partner(links: list, name: str) -> list:
    return [dict(link) for link in links if link['name'] != name]


def build_cfg(old_cfg, values: dict, links: list) -> dict:
    """ New converse config: old one (unknown keys, host_limits) with the form values """
    cfg = dict(old_cfg) if isinstance(old_cfg, dict) else {}
    cfg.update({k: values[k] for k in MAIN_KEYS if k in values})
    cfg['host_links'] = [dict(link, via=list(link['via'])) for link in links]
    if isinstance(values.get('host_limits'), dict):
        # LIMIT_KEYS from the form, other keys (set with --set-cfg) kept
        old = cfg.get('host_limits') if isinstance(cfg.get('host_limits'), dict) else {}
        merged = {k: v for k, v in old.items() if k not in LIMIT_KEYS}
        merged.update(values['host_limits'])
        cfg['host_limits'] = merged
    return normalize_converse_cfg(cfg)


def same_cfg(a, b) -> bool:
    return normalize_converse_cfg(a) == normalize_converse_cfg(b)


def state_key(row) -> str:
    """ Row of LocalConverse.link_rows -> string key of its state for the list """
    if not row:
        return 'cv_state_new'
    if row.get('state') == 'held':
        return 'cv_state_held'          # the sysop's hold comes first (converse window)
    if row.get('locked'):
        return 'cv_state_locked'
    if row.get('no_l4'):
        return 'cv_state_no_l4'
    if wrong_host(row) and row.get('state') != 'up':
        return 'cv_state_wrong_host'
    return {'up': 'cv_state_up', 'connecting': 'cv_state_connecting',
            'off': 'cv_state_off', 'held': 'cv_state_held'}.get(row.get('state'), 'cv_state_idle')


def wrong_host(row) -> str:
    """ The name a partner announced when it was refused for its name, else '' """
    reason = str((row or {}).get('reason', '') or '')
    return reason[len('wrong host: '):] if reason.startswith('wrong host: ') else ''


def master_off_partners(host_enabled: bool, links) -> int:
    """ Active partners that do nothing because the master switch is off (0 = nothing to warn) """
    if host_enabled:
        return 0
    return sum(1 for link in links or [] if link.get('enabled'))


def is_tcp_partner(link) -> bool:
    """ Dials over TCP, or may come over TCP (S2: 'accept' with an address) """
    return bool(link) and (link.get('mode') == 'tcp' or (link.get('mode') == 'accept' and bool(link.get('addr'))))


def off_air_partners(links) -> list:
    """ Names of active TCP partners without 'may go on air' (radio boundary): their radio users do
    not reach ours - the tab says so (KOORDINATION, PRIO 56 S1) """
    return [link['name'] for link in links or []
            if is_tcp_partner(link) and link.get('enabled') and not link.get('to_radio')]


def asks_to_radio(entry: dict, old) -> bool:
    """ Ask about 'may go on air' when a TCP partner is set without it, unless it was so already """
    if not is_tcp_partner(entry) or entry.get('to_radio'):
        return False
    return not (is_tcp_partner(old) and not old.get('to_radio'))


_SEVERITY = {'alarm': 0, 'warn': 1, 'info': 2}
_LOOK = {'alarm': 'down', 'warn': 'wait', 'info': 'up'}


def condition_line(conds) -> tuple:
    """ LocalConverse.conditions() -> (look, title_key, params, more) for the warning line of the tab:
    the most severe one first, more = how many others. None when there is none. """
    conds = [c for c in conds or [] if isinstance(c, dict) and c.get('title_key')]
    if not conds:
        return None
    first = min(conds, key=lambda c: (_SEVERITY.get(c.get('severity'), 1), c.get('since') or 0))
    return (_LOOK.get(first.get('severity'), 'wait'), first['title_key'], tuple(first.get('params') or ()),
            len(conds) - 1)


def summary(status) -> tuple:
    """ LocalConverse.host_status() -> (look, string key, format args) of the state line.
    look is a state of gui/settings/port_settings/common.show_state (up, wait, down, off). """
    if not isinstance(status, dict):
        return 'off', 'cv_sum_nodata', ()
    state = status.get('state')
    up, active = int(status.get('up', 0) or 0), int(status.get('active', 0) or 0)
    if state == 'up':
        return 'up', 'cv_sum_up', (up, active)
    if state == 'connecting':
        return 'wait', 'cv_sum_connecting', (up, active)
    if state == 'error':
        return 'down', 'cv_sum_error', (up, active, status.get('reason') or '?')
    if state == 'none':
        return 'off', 'cv_sum_none', ()
    return 'off', 'cv_sum_off', ()
