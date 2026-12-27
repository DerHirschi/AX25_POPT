"""
Security lines of the system schema without language (KOORDINATION>SECURITY-117, Fern-S2): what the security window
(gui/security/model.line_states) and the query security.lines (core/security/security_ui_port.py) show, as keys and
numbers only. The window builds its sentences from them; the core never needs the GUI package (B-0049).

    line_rows(snap, cfg, now)       one dict per line: service, port_id, proto, group, level, alarm, reason, num,
                                    events_1h, alerts_1h, bans, last_event, rules, whitelist
    system_facts(snap, now)         the centre node: state ok|busy|off|down and the numbers of its sentence

No addresses: the local address of a registered service is only added with with_local=True (the local window).
Tk-free, standard library and core.security only (Python >= 3.8).
"""
import time

from core.security.incoming import MODE_ALLOW as INCOMING_ALLOW, norm_mode as norm_incoming_mode
from core.security.rules import (ANY, CLIENT_PROTO, CLIENT_STATES, MAIL_GROUP, MAIL_SERVICES, MQTT_EVENTS, RULE_DEFS,
                                 TCP_SERVICES)

BUSY_EVENTS_HOUR = 100          # more events in the last hour = "noticeable"
WHITELIST_SERVICES = tuple(s for s in TCP_SERVICES)

# Lines of the schema: transport services (one per registered instance), the radio side ('ax25'),
# logins/console as one node with a small circle each, and IP clients PoPT does not watch (roadmap S8).
LOGIN_SERVICES = ('sys_login', 'prp', 'bbs_login', 'cli')
RADIO_SERVICE = 'ax25'
UNWATCHED_CLIENTS = ('kiss_tcp', 'tnc_emu_cl', 'agwpe', 'aprs_is', 'mqtt')   # tnc_emu_cl: port type TNC-EMU-TCP-CL
# Event kinds a service can produce: decides which rules for all services ('*') matter for its line.
# A service not listed here gets every rule for all services.
SERVICE_EVENTS = {
    'axip': ('crc_error', 'decode_error', 'oversize', 'flood', 'protocol_probe'),
    'mcast': ('crc_error', 'decode_error', 'oversize', 'flood', 'mcast_new_member', 'mcast_notice_limit', 'ip_change',
              'mcast_member_rate'),
    'sys_login': ('login_fail', 'login_fail_series'),
    'prp': ('login_fail',),
    'bbs_login': ('login_fail',),
    'web_bbs': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'http_bad', 'slow_client'),
    'web_sys': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'http_bad', 'slow_client'),
    'cli': ('cmd_unknown', 'cmd_denied'),
    'ax25': (),
    # S2: host links without password (TNN/conversd); login_fail comes with S4 (user clients)
    'converse_tcp': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'decode_error'),
    # mail servers (spec bbs_pop3 6.5): the TCP set plus decode_error (a USER line that is no call, no PASS)
    **{svc: ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'decode_error')
       for svc in MAIL_SERVICES},
    # PRIO 74 S8: failed logins slow down (login_wait_ip), login_fail only warns by default
    'aprs_srv': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'decode_error'),
    # remote GUI (fern_gui, R66 S3.1): the web set plus the token and ticket misuse
    'gui': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'http_bad', 'slow_client',
            'token_reuse', 'ticket_bad'),
    # MQTT client (PRIO 107, SECURITY>WEB-53 MUSS 1): only its own kinds, so no rule for all services ('*') counts
    # for its line; its rules warn, never ban
    'mqtt': MQTT_EVENTS,
}
for _svc in TCP_SERVICES:
    SERVICE_EVENTS.setdefault(_svc, ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail'))
# Rules that do not make a line "full": protocol_probe bans at once on every service by default,
# a full circle everywhere would say nothing (decision KOORDINATION>SECURITY-19).
NOT_FULL_RULES = ('protocol_probe',)

LEVELS = ('empty', 'half', 'full')
ALARMS = ('calm', 'busy', 'alert')
GROUPS = ('transport', 'radio', 'login', MAIL_GROUP, 'unwatched',   # mail: spec bbs_pop3 6.1
          'client')                     # PRIO 107: a registered outgoing client (proto tcp_client, MQTT)
# reason keys of a line (string table keys of the window: cfg/string_tab_security)
REASONS = ('sec_line_unwatched', 'sec_line_down', 'sec_line_off', 'sec_line_calls', 'sec_line_radio',
           'sec_line_bans', 'sec_line_whitelist', 'sec_line_warns', 'sec_line_no_rule',
           # outgoing clients (PRIO 107 MQTT, group 'client'): the state the client set (CLIENT_STATES)
           'sec_line_client_connected', 'sec_line_client_waiting', 'sec_line_client_auth_failed',
           'sec_line_client_tls_failed')
# client state -> alarm of its line: a refused login or certificate needs the sysop, waiting is calm (it retries)
CLIENT_ALARM = {'connected': 'calm', 'waiting': 'calm', 'auth_failed': 'alert', 'tls_failed': 'alert'}
STATES = ('ok', 'busy', 'off', 'down')


def rules_of_service(service: str, cfg: dict) -> list:
    """ [(rule_id, mode)] of the rules that can fire on this service (modes from cfg['rules']). """
    known = SERVICE_EVENTS.get(service)
    modes = (cfg or {}).get('rules') or {}
    ret = []
    for rule_id, base in RULE_DEFS.items():
        services = base['services']
        if service in services:
            pass
        elif ANY in services:
            if known is not None and not set(base['events']) & set(known):
                continue
        else:
            continue
        ent = modes.get(rule_id) or {}
        own = (ent.get('per_service') or {}).get(service) or {}
        ret.append((rule_id, own.get('mode', ent.get('mode', base['mode']))))
    return ret


def line_level(service: str, rules: list, cfg: dict, calls: int):
    """ (level, reason key, number) – what the system would do on this line. """
    if service == RADIO_SERVICE:
        return ('full', 'sec_line_calls', calls) if calls else ('half', 'sec_line_radio', 0)
    banning = [r for r, mode in rules if mode == 'ban' and r not in NOT_FULL_RULES]
    if banning:
        return 'full', 'sec_line_bans', len(banning)
    white = ((cfg or {}).get('whitelist') or {}).get(service) or {}
    if white.get('enabled'):
        return 'full', 'sec_line_whitelist', 0
    if any(mode != 'off' for _r, mode in rules):
        return 'half', 'sec_line_warns', 0
    return 'empty', 'sec_line_no_rule', 0


def _counts(snap: dict, st: dict, now: float):
    per = st.get('per_service')
    lines_cnt = (per or {}).get('lines', {})
    bans_cnt = (per or {}).get('bans', {})
    if isinstance(lines_cnt, (list, tuple)):
        # R63: over the facade (security.window) the keys (service, port) come as rows [service, port, counts]
        lines_cnt = {(str(row[0]), row[1]): row[2] for row in lines_cnt
                     if isinstance(row, (list, tuple)) and len(row) == 3}
    if per is None:
        # older engine without per_service: count from the live lists of the snapshot
        lines_cnt, bans_cnt = {}, {}
        for ev in snap.get('events', []):
            if ev.get('t', 0) >= now - 3600:
                ent = lines_cnt.setdefault((ev.get('service', ''), ev.get('port', -1)),
                                           {'events_1h': 0, 'alerts_1h': 0, 'last': 0})
                ent['events_1h'] += 1
                ent['last'] = max(ent['last'], ev.get('t', 0))
        for al in snap.get('alerts', []):
            if al.get('t', 0) >= now - 3600:
                ent = lines_cnt.setdefault((al.get('service', ''), al.get('port', -1)),
                                           {'events_1h': 0, 'alerts_1h': 0, 'last': 0})
                ent['alerts_1h'] += 1
        for ban in snap.get('bans', []):
            name = ban.get('service') or ''
            bans_cnt[name] = bans_cnt.get(name, 0) + 1
    return lines_cnt, bans_cnt


def line_rows(snap: dict, cfg: dict, now=None, with_local: bool = False) -> list:
    """ One dict per line of the system schema (read only, from the published snapshot):

        service, port_id, proto, group ('transport' | 'radio' | 'login' | 'mail' | 'unwatched'; mail: the mail
                servers of the BBS, one line per registered server like transport; client: an outgoing client
                registered with proto 'tcp_client' (PRIO 107 MQTT), with 'client_state' and its reason),
        level   'empty' | 'half' | 'full'   what the system would do on this line
                (full: a rule other than protocol_probe bans, or the whitelist is on; half: rules only
                warn; empty: system off/not running, all rules off, or the service is not watched),
        alarm   'calm' | 'busy' | 'alert'   what happens now (alert: rule hit in the last hour;
                busy: more than BUSY_EVENTS_HOUR events in the last hour),
        reason, num   the key of the state sentence and its number (REASONS),
        events_1h, alerts_1h, bans, last_event, rules [[rule_id, mode]], whitelist (True/False/None);
        with_local: also 'local' ('address:port' of the listener, the local window only).
    """
    now = now or time.time()
    snap = snap or {}
    st = snap.get('status') or {}
    running = bool(st) and st.get('running', True)
    enabled = running and st.get('enabled', True)
    lines_cnt, bans_cnt = _counts(snap, st, now)

    regs = {(v.get('service', ''), v.get('port_id', -1)): v for v in snap.get('services', [])}
    keys = set(regs)
    keys |= {k for k in lines_cnt if k[0] not in LOGIN_SERVICES and k[0] != RADIO_SERVICE}
    entries = [(k, MAIL_GROUP if k[0] in MAIL_SERVICES else
                ('client' if (regs.get(k) or {}).get('proto') == CLIENT_PROTO else 'transport'))
               for k in sorted(keys, key=lambda k: (k[0], k[1] if k[1] is not None else -1))]
    entries.append(((RADIO_SERVICE, -1), 'radio'))
    entries += [((svc, -1), 'login') for svc in LOGIN_SERVICES]
    entries += [((svc, -1), 'unwatched') for svc in UNWATCHED_CLIENTS if not any(k[0] == svc for k in keys)]

    ret = []
    for (service, port_id), group in entries:
        if group in ('radio', 'login'):
            counts = [v for k, v in lines_cnt.items() if k[0] == service]
        else:
            counts = [lines_cnt.get((service, port_id))] if (service, port_id) in lines_cnt else []
        events_1h = sum(c.get('events_1h', 0) for c in counts)
        alerts_1h = sum(c.get('alerts_1h', 0) for c in counts)
        last = max((c.get('last', 0) for c in counts), default=0)
        reg = regs.get((service, port_id)) or {}
        rules = rules_of_service(service, cfg) if group != 'unwatched' else []
        white = None
        if service in WHITELIST_SERVICES:
            white = bool((((cfg or {}).get('whitelist') or {}).get(service) or {}).get('enabled'))
        if group == 'unwatched':
            level, reason, num = 'empty', 'sec_line_unwatched', 0
        elif not running:
            level, reason, num = 'empty', 'sec_line_down', 0
        elif not enabled:
            level, reason, num = 'empty', 'sec_line_off', 0
        else:
            level, reason, num = line_level(service, rules, cfg, st.get('calls', 0))
        client_state = ''
        if group == 'client':
            # the client's own state: no listener, no 'local' - never 'down' for the missing address (Q1)
            client_state = reg.get('state') if reg.get('state') in CLIENT_STATES else ''
            if running and enabled and client_state:
                reason = f'sec_line_client_{client_state}'
        row = {
            'service': service, 'port_id': port_id, 'proto': reg.get('proto', ''), 'group': group,
            'level': level, 'alarm': 'alert' if alerts_1h else ('busy' if events_1h > BUSY_EVENTS_HOUR else 'calm'),
            'reason': reason, 'num': num, 'events_1h': events_1h, 'alerts_1h': alerts_1h,
            'bans': bans_cnt.get(service, 0) if group != 'unwatched' else 0,
            'last_event': last, 'rules': rules, 'whitelist': white,
        }
        if group == 'client':
            row['client_state'] = client_state
            if CLIENT_ALARM.get(client_state) == 'alert':
                row['alarm'] = 'alert'
        if with_local:
            local = reg.get('local') or ()
            row['local'] = f'{local[0]}:{local[1]}' if len(local) >= 2 else ''
        ret.append(row)
    return ret


def system_facts(snap: dict, now=None) -> dict:
    """ The centre node of the schema (the same as the overview's state sentence), keys and numbers only:
        state ok|busy|off|down, running, enabled, incoming (mode when it is not 'allow', else ''),
        load_failed [names of stored lists missing since the start], events_1h, alerts_1h, bans, last_ban,
        notices_open. B-0318: a load problem is never 'ok' (state down). """
    now = now or time.time()
    snap = snap or {}
    st = snap.get('status') or {}
    running = bool(st) and st.get('running', True)
    out = {'state': 'down', 'running': running, 'enabled': bool(running and st.get('enabled', True)),
           'incoming': '', 'load_failed': [], 'events_1h': 0, 'alerts_1h': 0, 'bans': 0, 'last_ban': 0,
           'notices_open': 0}
    if not running:
        return out
    if not out['enabled']:
        state = 'off'
    else:
        alerts_1h = sum(1 for a in snap.get('alerts', []) if a.get('t', 0) >= now - 3600)
        busy = alerts_1h > 0 or st.get('events_1h', 0) > BUSY_EVENTS_HOUR
        state = 'busy' if busy else 'ok'
        out.update(events_1h=int(st.get('events_1h', 0) or 0), alerts_1h=alerts_1h, bans=int(st.get('bans', 0) or 0),
                   last_ban=max((b.get('start', 0) for b in snap.get('bans', [])), default=0),
                   notices_open=int(st.get('notices_open', 0) or 0))
    incoming = st.get('incoming_mode')
    if incoming is not None and norm_incoming_mode(incoming) != INCOMING_ALLOW:
        # R43: a station that takes no new connects says so first - also with the system off (a port setting)
        out['incoming'] = norm_incoming_mode(incoming)
        state = 'busy' if state == 'ok' else state
    if state != 'off':
        failed = [str(n) for n in st.get('load_problems') or []]
        if failed:
            out['load_failed'] = failed
            state = 'down'
    out['state'] = state
    return out
