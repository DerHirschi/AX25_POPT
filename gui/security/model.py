"""
Security window: Tk-free model (texts, rows, graph data, input parsing).

Everything the tabs show is built here from the engine snapshot (core/security/engine.py
publish_snapshot) or from archive records (store.load_range), so it can be tested without a
display. Texts come from cfg/string_tab_security.py through the translator `s` (key -> text);
tests pass `lambda k: k`.

Design: berichte/DESIGN_SECURITY_GUI.md (watch strip, event groups, state as a sentence).
"""
import time

from cfg.popt_config import POPT_CFG
from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security.cli_view import fmt_bytes, fmt_duration
from core.security.config import parse_net
from core.security.incoming import MODE_ALLOW as INCOMING_ALLOW, norm_mode as norm_incoming_mode
from core.security.rules import ANY, RULE_DEFS, TCP_SERVICES
from core.security.stats import EVENT_GROUPS, GROUP_IDS, KIND_GROUP, group_of  # noqa: F401 (used by the tabs)
from fnc.str_fnc import get_strTab

# Event groups of the watch strip and the statistics (kinds: core/security/stats.py): symbol, stipple
_GROUP_LOOK = {'garbage': ('░', 'gray50'), 'probe': ('◇', 'gray75'), 'login': ('✕', ''), 'flood': ('≋', 'gray25'),
               'calls': ('☎', 'gray50'), 'knock': ('○', 'gray12')}
GROUPS = tuple((group, kinds) + _GROUP_LOOK.get(group, ('•', '')) for group, kinds in EVENT_GROUPS)
GROUP_SYMBOL = {group: sym for group, _k, sym, _st in GROUPS}
GROUP_STIPPLE = {group: st for group, _k, _sym, st in GROUPS}

# Colour pairs (light theme, dark theme); see DESIGN_SECURITY_GUI.md
SEC_COLORS = {
    'garbage': ('#9a5b00', '#f2b955'),
    'probe':   ('#6a4fa0', '#b9a3e6'),
    'login':   ('#a8231a', '#ff8f85'),
    'flood':   ('#b3461d', '#ff9e6b'),
    'calls':   ('#34588a', '#94b8e8'),
    'knock':   ('#7c7c7c', '#9d9d9d'),
    'ok':      ('#1d6b3a', '#7fcf95'),
    'other':   ('#0e6670', '#62c7d1'),
}
STATE_SYMBOL = {'ok': '●', 'busy': '◐', 'off': '○', 'down': '✕'}

RULE_GROUP = {'axip_garbage': 'garbage', 'flood': 'flood', 'protocol_probe': 'probe', 'conn_flood': 'probe',
              'login_fail': 'login', 'login_fail_series': 'login', 'cmd_probe': 'probe', 'not_whitelisted': 'probe',
              'mcast_new_member': 'other'}
BUSY_EVENTS_HOUR = 100          # more events in the last hour = "noticeable"
MAX_EVENT_ROWS = 2000           # events table (live + archive)
RANGES = {'24h': (86400, 3600), '7d': (7 * 86400, 6 * 3600), '30d': (30 * 86400, 86400),
          '180d': (180 * 86400, 86400)}           # range -> (span, bucket) in seconds
WHITELIST_SERVICES = tuple(s for s in TCP_SERVICES)
PROXY_SERVICES = ('web_bbs', 'web_sys')     # services that can run behind a reverse proxy (A4)


def tr(key: str) -> str:
    """ Text in the GUI language (cfg/string_tab_security.py). """
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


# ---------------------------------------------------------------------- small formatters
def fmt_clock(ts, now=None) -> str:
    """ HH:MM today, else DD.MM. HH:MM """
    if not ts:
        return '-'
    now = now or time.time()
    loc = time.localtime(ts)
    if loc[:3] == time.localtime(now)[:3]:
        return time.strftime('%H:%M', loc)
    return time.strftime('%d.%m. %H:%M', loc)


def fmt_ago(ts, now, s=tr) -> str:
    if not ts:
        return '-'
    return s('sec_ago').format(fmt_duration(max(now - ts, 1)))


def fmt_until(until, now, s=tr) -> str:
    """ 'until 14:20 (9m left)' / 'permanent' """
    if not until:
        return s('sec_permanent')
    return s('sec_until_left').format(fmt_clock(until, now), fmt_duration(max(until - now, 0)))


def login_wait_rows(snap: dict, s=tr) -> list:
    """ [(iid, values, tags)] of the calls that wait after failed logins (L25). iid 'service|call'. """
    rows = []
    for ent in (snap or {}).get('login_waits') or []:
        service, call = ent.get('service', ''), ent.get('call', '')
        rows.append((f'{service}|{call}', (call, service_label(service, s), str(ent.get('fails', 0)),
                                           fmt_duration(ent.get('left', 0))), ('garbage',)))
    return rows


def kind_label(kind: str, s=tr) -> str:
    return s(f'sec_kind_{kind}')


def detail_text(detail) -> str:
    """ Short info of an event: call/user, protocol, attempt, reason. """
    if not detail:
        return ''
    parts = []
    for key in ('call', 'user', 'probe', 'action', 'reason', 'attempt', 'old_ip', 'size', 'suppressed', 'dropped'):
        val = detail.get(key)
        if val in (None, ''):
            continue
        parts.append(f'#{val}' if key == 'attempt' else (f'{val} B' if key == 'size' else str(val)))
    return ' '.join(parts)


# ---------------------------------------------------------------------- overview
def state_sentence(snap: dict, now=None, s=tr):
    """ (text, state) – state: ok | busy | off | down (symbol and colour in the window). """
    now = now or time.time()
    st = (snap or {}).get('status') or {}
    if not st or not st.get('running', True):
        return s('sec_state_down'), 'down'
    if not st.get('enabled', True):
        text, state = s('sec_state_off'), 'off'
    else:
        text, state = _state_parts(snap, st, now, s)
    incoming = st.get('incoming_mode')
    if incoming is not None and norm_incoming_mode(incoming) != INCOMING_ALLOW:
        # R43: a station that takes no new connects says so first - also with the system off (a port setting)
        text = s('sec_incoming_state_' + norm_incoming_mode(incoming)) + ' ' + text
        state = 'busy' if state == 'ok' else state
    if state == 'off':
        return text, state
    failed = [str(n) for n in st.get('load_problems') or []]
    if failed:      # L29: stored bans missing since the start - never 'calm' (B-0318: an error is no all-fine)
        return s('sec_state_load_failed').format(', '.join(failed)) + ' ' + text, 'down'
    return text, state


def _state_parts(snap: dict, st: dict, now: float, s) -> tuple:
    alerts_1h = sum(1 for a in snap.get('alerts', []) if a.get('t', 0) >= now - 3600)
    busy = alerts_1h > 0 or st.get('events_1h', 0) > BUSY_EVENTS_HOUR
    parts = [s('sec_state_busy' if busy else 'sec_state_calm').format(st.get('events_1h', 0))]
    parts.append(s('sec_state_bans').format(st.get('bans', 0)))
    last_ban = max((b.get('start', 0) for b in snap.get('bans', [])), default=0)
    if last_ban:
        parts.append(s('sec_state_last_ban').format(fmt_ago(last_ban, now, s)))
    if alerts_1h:
        parts.append(s('sec_state_alerts').format(alerts_1h))
    if st.get('notices_open'):
        parts.append(s('sec_state_notices').format(st['notices_open']))
    return s('sec_state_on') + ' ' + ', '.join(parts) + '.', 'busy' if busy else 'ok'


def strip_hours(snap: dict, now=None, hours: int = 24) -> list:
    """ Watch strip: one entry per hour (oldest first, the running hour last):
        {'t': hour start, 'groups': {group: n}, 'bans': n, 'total': n, 'current': bool} """
    now = now or time.time()
    cur = now - now % 3600
    by_t = {}
    for hour in (snap or {}).get('hours', []):
        by_t[hour.get('t', 0) - hour.get('t', 0) % 3600] = hour
    ret = []
    for idx in range(hours - 1, -1, -1):
        start = cur - idx * 3600
        hour = by_t.get(start, {})
        groups = dict.fromkeys(GROUP_IDS, 0)
        for key, num in (hour.get('events') or {}).items():
            group = KIND_GROUP.get(key.split(':', 1)[-1])
            if group:
                groups[group] += num
        ret.append({'t': start, 'groups': groups, 'bans': hour.get('bans', 0),
                    'total': sum(groups.values()), 'current': idx == 0})
    return ret


def group_totals(buckets: list) -> dict:
    tot = dict.fromkeys(GROUP_IDS, 0)
    for bucket in buckets:
        for group, num in bucket['groups'].items():
            tot[group] = tot.get(group, 0) + num
    return tot


def strip_tooltip(bucket: dict, s=tr) -> str:
    start = time.strftime('%H:%M', time.localtime(bucket['t']))
    end = time.strftime('%H:%M', time.localtime(bucket['t'] + 3600))
    lines = [f'{start} – {end}']
    for group in GROUP_IDS:
        if bucket['groups'].get(group):
            lines.append(f"{GROUP_SYMBOL[group]} {s('sec_group_' + group)}: {bucket['groups'][group]}")
    if bucket.get('bans'):
        lines.append(f"◆ {s('sec_bans_count').format(bucket['bans'])}")
    if len(lines) == 1:
        lines.append(s('sec_strip_quiet'))
    return '\n'.join(lines)


def overview_facts(snap: dict, s=tr) -> list:
    """ Quiet list under the strip: (label, value) """
    st = (snap or {}).get('status') or {}
    return [
        (s('sec_fact_bans'), str(st.get('bans', 0))),
        (s('sec_fact_calls'), str(st.get('calls', 0))),
        (s('sec_fact_protect'), str(st.get('protect', 0))),
        (s('sec_fact_events'), f"{st.get('events_1h', 0)} / {st.get('events_24h', 0)}"),
        (s('sec_fact_alerts'), str(st.get('alerts_24h', 0))),
        (s('sec_fact_knocks'), f"{st.get('banned_hits_24h', 0)} / {st.get('tx_blocked_24h', 0)}"),
        (s('sec_fact_allow'), '?' if st.get('allow_ports', 0) is None else
         f"{st.get('allow_ports', 0)} / {st.get('allow_refused', 0)}"),
    ]


def service_lines(snap: dict, s=tr) -> list:
    rows = []
    for svc in sorted((snap or {}).get('services', []), key=lambda x: (x.get('service', ''), x.get('port_id', -1))):
        local = svc.get('local') or ()
        local = f'{local[0]}:{local[1]}' if len(local) >= 2 else ''
        port = svc.get('port_id', -1)
        port = s('sec_port_n').format(port) if port is not None and port >= 0 else ''
        rows.append(' '.join(p for p in (svc.get('service', ''), port, (svc.get('proto') or '').upper(), local) if p))
    return rows or [s('sec_no_services')]


# ---------------------------------------------------------------------- bans
def ban_sentence(ban: dict, s=tr) -> str:
    """ Reason as a sentence in the GUI language. """
    count = ban.get('count', 1)
    if ban.get('source') == 'auto':
        rule = ban.get('rule', '')
        text = s('sec_ban_auto').format(s(f'sec_rule_{rule}') if rule in RULE_DEFS else rule)
    else:
        text = s('sec_ban_manual').format(ban.get('reason') or s('sec_no_reason'))
    if count > 1:
        text += ' ' + s('sec_ban_repeat').format(count)
    return text


def ban_tag(ban: dict) -> str:
    if not ban.get('until'):
        return 'login'
    if ban.get('source') == 'auto':
        return RULE_GROUP.get(ban.get('rule', ''), 'other')
    return 'calls'


def ban_rows(bans: list, now=None, s=tr) -> list:
    """ (iid, values, tags): target, until, count, reason sentence, source """
    now = now or time.time()
    rows = []
    for ban in sorted(bans, key=lambda b: b.get('start', 0), reverse=True):
        rows.append((ban.get('key', ''), (
            ban.get('key', ''),
            fmt_until(ban.get('until'), now, s),
            str(ban.get('count', 1)),
            ban_sentence(ban, s),
            s('sec_source_' + (ban.get('source') or 'manual')),
        ), (ban_tag(ban),)))
    return rows


def ban_detail(ban: dict, now=None, s=tr, calls=None) -> list:
    """ Lines (text, tag) for the detail pane. calls: call list of the snapshot (link call <-> IP). """
    now = now or time.time()
    if not ban:
        return [(s('sec_select_ban'), '')]
    lines = [
        (f"{ban.get('key', '')}{' ' + s('sec_is_net') if ban.get('is_net') else ''}", ban_tag(ban)),
        (ban_sentence(ban, s), ''),
        (s('sec_detail_since').format(fmt_clock(ban.get('start'), now)) + ', ' +
         fmt_until(ban.get('until'), now, s), ''),
    ]
    if ban.get('reason') and ban.get('source') == 'auto':
        lines.append((s('sec_detail_technical').format(ban['reason']), 'off'))
    if ban.get('service'):
        lines.append((s('sec_detail_service').format(ban['service']), ''))
    if ban.get('note'):
        lines.append((s('sec_detail_note').format(ban['note']), ''))
    linked = sorted({c['call'] for c in (calls or []) if ban.get('key') in c.get('ips', [])})
    if linked:
        lines.append((s('sec_detail_calls').format(', '.join(linked)), 'calls'))
    evidence = ban.get('evidence') or []
    if evidence:
        lines.append(('', ''))
        lines.append((s('sec_detail_evidence'), ''))
        for ev in evidence:
            port = ev.get('port', -1)
            lines.append((f"  {fmt_clock(ev.get('t'), now)}  {ev.get('service', '')}"
                          f"{' ' + s('sec_port_n').format(port) if port is not None and port >= 0 else ''}  "
                          f"{GROUP_SYMBOL.get(group_of(ev.get('kind')), '·')} {kind_label(ev.get('kind', ''), s)}",
                          group_of(ev.get('kind', ''))))
    return lines


def parse_duration(text: str):
    """ Ban duration input -> seconds, None (= next step of the increasing ban time) or 0 (= permanent).
        '' -> None, '30' / '30m' -> 1800, '2h', '1d', 'P' / 'perm' -> 0. Raises ValueError. """
    text = str(text or '').strip().lower().replace(' ', '')
    if not text:
        return None
    if text in ('p', 'perm', 'permanent', 'dauerhaft', '0'):
        return 0
    unit = 60
    if text[-1] in 'mhdw':
        unit = {'m': 60, 'h': 3600, 'd': 86400, 'w': 7 * 86400}[text[-1]]
        text = text[:-1]
    if not text.isdigit() or int(text) <= 0:
        raise ValueError('duration')
    return int(text) * unit


# ---------------------------------------------------------------------- call block list
def call_rows(calls: list, now=None, s=tr) -> list:
    now = now or time.time()
    rows = []
    for c in calls:
        state = c.get('state', 0)
        rows.append((f"{c.get('port_id')}|{c.get('call')}", (
            c.get('call', ''),
            str(c.get('port_id', '')),
            ('⊘ ' if state == 2 else '◌ ') + s('sec_call_state_%d' % state),
            fmt_until(c.get('until'), now, s) if c.get('until') else s('sec_no_end'),
            str(c.get('hits', 0)),
            fmt_clock(c.get('last_hit'), now) if c.get('last_hit') else '-',
            c.get('reason') or s('sec_source_' + (c.get('source') or 'manual')),
        ), ('login' if state == 2 else 'calls',)))
    return rows


def call_detail(entry: dict, now=None, s=tr, bans=None) -> list:
    now = now or time.time()
    if not entry:
        return [(s('sec_select_call'), '')]
    state = entry.get('state', 0)
    lines = [
        (f"{entry.get('call', '')} – {s('sec_port_n').format(entry.get('port_id'))}", 'calls'),
        (s('sec_call_sentence_%d' % state), 'login' if state == 2 else ''),
        (s('sec_detail_since').format(fmt_clock(entry.get('since'), now)) + ', ' +
         (fmt_until(entry.get('until'), now, s) if entry.get('until') else s('sec_no_end')), ''),
        (s('sec_call_hits').format(entry.get('hits', 0), fmt_clock(entry.get('last_hit'), now)), ''),
    ]
    if entry.get('reason'):
        lines.append((s('sec_detail_reason').format(entry['reason']), ''))
    if entry.get('note'):
        lines.append((s('sec_detail_note').format(entry['note']), ''))
    if entry.get('source') == 'legacy':
        lines.append((s('sec_call_legacy'), 'off'))
    banned = {b.get('key') for b in (bans or [])}
    for ip in entry.get('ips', []):
        lines.append((s('sec_call_ip').format(ip) + (' – ' + s('sec_banned') if ip in banned else ''),
                      'login' if ip in banned else ''))
    return lines


# ---------------------------------------------------------------------- events
FIXABLE_HINTS = ('off', 'host_key')       # core/security/setup_check.FIXABLE (one-click fix, C3)
NOTICE_STATE_SYMBOL = {'open': '●', 'seen': '◐', 'done': '○'}       # colour is never the only signal
NOTICE_SEVERITY_TAG = {'info': 'calls', 'warn': 'flood', 'alarm': 'login'}


def notice_text(ntc: dict, s=tr) -> str:
    """ Text of a notice: its translated text_key (with args) or the plain text. """
    key = ntc.get('text_key') or ''
    if key:
        text = s(key)
        if text != key:
            try:
                return text.format(**{k: v for k, v in (ntc.get('args') or {}).items()},
                                   text=ntc.get('text', ''))
            except (KeyError, IndexError, ValueError):
                pass
    return ntc.get('text') or key or ntc.get('kind', '')


def notice_rows(notices: list, now=None, s=tr, with_done: bool = False) -> list:
    """ [(iid=str(id), values, tags)] newest first; done ones only with with_done. """
    now = now or time.time()
    rows = []
    for ntc in notices or []:
        state = ntc.get('state', 'open')
        if state == 'done' and not with_done:
            continue
        rows.append((str(ntc.get('id')), (
            f"{NOTICE_STATE_SYMBOL.get(state, '?')} {s('sec_ntc_state_' + state)}",
            s('sec_ntc_sev_' + ntc.get('severity', 'warn')),
            fmt_clock(ntc.get('last'), now),
            str(ntc.get('count', 1)),
            ntc.get('area', ''),
            notice_text(ntc, s),
        ), (NOTICE_SEVERITY_TAG.get(ntc.get('severity'), 'flood') if state == 'open' else 'knock',)))
    return rows


def notice_target(ref: str):
    """ 'ip:…' / 'call:…' / 'rule:…' / 'service:…' -> (tab, keyword args for window.show) or None. """
    kind, _sep, val = str(ref or '').partition(':')
    if not val:
        return None
    if kind == 'ip':
        return 'events', {'search': val, 'service': ''}
    if kind == 'call':
        return 'calls', {'call': val}
    if kind == 'rule':
        return 'rules', {}
    if kind == 'service':
        return 'events', {'search': '', 'service': val}
    if kind == 'owncall':                       # C7: the observation 'CALL|path' on the tab 'Own calls'
        return 'owncalls', {'select': val}
    return None


SEVERITY_RANK = {'alarm': 0, 'warn': 1, 'info': 2}
TODO_LIMIT = 10             # rows of the "to do" list on the situation tab (C4)
RECENT_AUDIT = 5            # newest audit records on the situation tab


def todo_rows(notices: list, now=None, s=tr, limit: int = TODO_LIMIT):
    """ C4 "to do": open notices, alarm before warn before info, newest first within a level.
        -> (rows [(iid, values, tags)], number left out). Seen/done notices are no longer to do. """
    now = now or time.time()
    todo = [n for n in notices or [] if n.get('state', 'open') == 'open']
    todo.sort(key=lambda n: (SEVERITY_RANK.get(n.get('severity'), 1), -float(n.get('last') or 0)))
    rows = []
    for ntc in todo[:limit]:
        sev = ntc.get('severity', 'warn')
        rows.append((str(ntc.get('id')), (
            f"{NOTICE_STATE_SYMBOL['open']} {s('sec_ntc_sev_' + sev)}",
            fmt_clock(ntc.get('last'), now),
            ntc.get('area', ''),
            notice_text(ntc, s) + (f" ({ntc.get('count')}×)" if (ntc.get('count') or 1) > 1 else ''),
        ), (NOTICE_SEVERITY_TAG.get(sev, 'flood'),)))
    return rows, max(0, len(todo) - limit)


def is_fixable(ntc) -> bool:
    """ setup hint with a one-click fix (C3), or an own call notice ('known device', O2); still open or seen """
    if not ntc or ntc.get('state') == 'done':
        return False
    if ntc.get('area') == 'own_call':
        return ntc.get('kind') in OWN_CALL_KINDS and bool(own_call_of(ntc)[0])
    return ntc.get('area') == 'setup' and ntc.get('kind') in FIXABLE_HINTS


OWN_CALL_KINDS = ('foreign_use', 'foreign_ssid')


def own_call_of(ntc) -> tuple:
    """ O2 notice -> (call, path) from its ref 'owncall:CALL|path' """
    kind, _sep, val = str((ntc or {}).get('ref') or '').partition(':')
    if kind != 'owncall':
        return '', ''
    call, _sep, path = val.partition('|')
    return call, path


# ---------------------------------------------------------------------- own calls tab (C7)
OWN_CALL_DAYS = 7           # observations shown on the tab 'Own calls'
OWN_CALL_AREAS = ('stations', 'node', 'bbs', 'converse', 'pipe')     # known areas first, others after
KNOWN_HOURS = (0, 24, 168, 720)                                        # 'known device' for: always, 1 d, 7 d, 30 d


def own_call_sentence(oc, open_notices: int = 0, now=None, s=tr) -> tuple:
    """ C7: state of the own call guard as a sentence -> (text, palette tag). A snapshot without the part
        (old engine, error) says 'not readable', never 'off' or 'all good' (B-0318). """
    now = now or time.time()
    if not isinstance(oc, dict) or 'on' not in oc:
        return s('sec_oc_unreadable'), 'login'
    if not oc.get('on'):
        return s('sec_oc_off'), 'knock'
    seen = own_call_seen(oc, now)
    if oc.get('warn'):
        text = s('sec_oc_warn').format(fmt_clock(oc.get('since'), now), len(seen), open_notices)
        tag = 'flood' if open_notices else 'ok'
    else:
        text = s('sec_oc_measure').format(fmt_clock(oc.get('since'), now), len(seen))
        tag = 'ok'
    failed = [area_label(a, s) for a in oc.get('area_errors') or []]
    if failed:
        text += ' ' + s('sec_oc_area_error').format(', '.join(failed))
        tag = 'login'
    return text, tag


def area_label(area: str, s=tr) -> str:
    text = s(f'sec_oc_area_{area}')
    return area if text.startswith('sec_oc_area_') or not text else text


def own_call_area_rows(oc, s=tr) -> list:
    """ C7: directory of own calls [(iid 'area|CALL', (area, call), tags)]; an area that could not be read
        shows one row 'not readable'. """
    oc = oc if isinstance(oc, dict) else {}
    areas = dict(oc.get('areas') or {})
    errors = list(oc.get('area_errors') or [])
    order = [a for a in OWN_CALL_AREAS if a in areas or a in errors]
    order += sorted(a for a in set(areas) | set(errors) if a not in OWN_CALL_AREAS)
    rows = []
    for area in order:
        label = area_label(area, s)
        if area in errors:
            rows.append((f'{area}|!', (label, s('sec_oc_not_readable')), ('login',)))
            continue
        for call in areas.get(area) or ():
            rows.append((f'{area}|{call}', (label, call), ()))
    return rows


def own_call_seen(oc, now=None, days: int = OWN_CALL_DAYS) -> list:
    """ observations of the last days, newest first (the snapshot keeps them newest first) """
    now = now or time.time()
    since = now - days * 86400
    return [e for e in (oc or {}).get('seen') or [] if float(e.get('last') or 0) >= since]


def own_call_seen_rows(oc, now=None, s=tr) -> list:
    """ C7: [(iid 'CALL|path', (call, path, port, source, strength, n, last), tags)] of the last 7 days.
        Strength: the level, 'check' for a foreign SSID; '!' marks one that gave a notice. """
    now = now or time.time()
    rows = []
    for ent in own_call_seen(oc, now):
        call, path = ent.get('call', ''), ent.get('path', '')
        if ent.get('check'):
            strength, tag = s('sec_oc_level_check'), 'calls'
        else:
            level = ent.get('level', 'weak')
            strength = s(f'sec_oc_level_{level}')
            tag = {'strong': 'login', 'medium': 'flood'}.get(level, 'knock')
        if ent.get('over'):
            strength = '! ' + strength
        port = ent.get('port_id', -1)
        rows.append((f'{call}|{path}', (call, path or '-', '-' if port is None or int(port) < 0 else str(port),
                                        s(f"sec_oc_kind_{ent.get('kind', 'direct')}"), strength,
                                        str(ent.get('n', 0)), fmt_clock(ent.get('last'), now)), (tag,)))
    return rows


def own_call_known_rows(known, now=None, s=tr) -> list:
    """ C7: known devices (A8) [(iid 'CALL|path', (call, path or 'every path', until, note), tags)];
        an expired entry stays listed (it no longer silences anything) until removed. """
    now = now or time.time()
    rows = []
    for ent in known or []:
        call, path, until = ent.get('call', ''), ent.get('path', '') or '', float(ent.get('until') or 0)
        if until and until < now:
            when, tag = s('sec_oc_expired'), 'knock'
        else:
            when, tag = fmt_until(until, now, s), 'ok'
        rows.append((f'{call}|{path}', (call, path or s('sec_oc_every_path'), when, ent.get('note', '')), (tag,)))
    return rows


def split_seen_key(key: str) -> tuple:
    """ 'CALL|path' -> (call, path) """
    call, _sep, path = str(key or '').partition('|')
    return call, path


def fix_label(ntc) -> str:
    """ text of the one-click button for this notice """
    return tr('sec_btn_own_call_known') if (ntc or {}).get('area') == 'own_call' else tr('sec_btn_ntc_fix')


def audit_detail(detail) -> str:
    """ 'key=value' pairs of an audit record; config changes (c1, c2 ...) as their text. """
    parts = []
    for key, val in (detail or {}).items():
        if val in (None, ''):
            continue
        parts.append(str(val) if key[:1] == 'c' and key[1:].isdigit() else f'{key}={val}')
    return '; '.join(parts)


def audit_origins(records: list) -> list:
    return sorted({r.get('service', '') for r in records if r.get('service')})


def audit_rows(records: list, now=None, origin='', text='', limit=MAX_EVENT_ROWS) -> list:
    """ Audit records (snapshot 'audit' or archive), newest first, filtered (C1). IPs in plain text:
        the window is for the sysop only. """
    now = now or time.time()
    text = (text or '').strip().upper()
    rows = []
    for idx in range(len(records) - 1, -1, -1):
        rec = records[idx]
        if origin and rec.get('service') != origin:
            continue
        detail = audit_detail(rec.get('detail'))
        fields = (rec.get('action', ''), rec.get('call', ''), rec.get('ip', ''), detail)
        if text and not any(text in str(f).upper() for f in fields):
            continue
        stamp = fmt_clock(rec.get('t'), now) + (time.strftime(':%S', time.localtime(rec['t'])) if rec.get('t') else '')
        rows.append((f'u{idx}', (stamp, rec.get('service', ''), rec.get('action', ''), rec.get('call', '') or '–',
                                 rec.get('ip', '') or '–', detail), ()))
        if len(rows) >= limit:
            break
    return rows


def event_rows(events: list, now=None, s=tr, service='', group='', text='', limit=MAX_EVENT_ROWS) -> list:
    """ Live events (snapshot) or archive minute records ('n' = count). Newest first, filtered. """
    now = now or time.time()
    text = (text or '').strip().upper()
    rows = []
    for idx in range(len(events) - 1, -1, -1):
        ev = events[idx]
        kind = ev.get('kind', '')
        if service and ev.get('service') != service:
            continue
        if group and group_of(kind) != group:
            continue
        detail = detail_text(ev.get('detail'))
        if text and text not in (ev.get('ip') or '').upper() and text not in detail.upper():
            continue
        port = ev.get('port', -1)
        iid = f'a{idx}' if ev.get('m') is not None else f"e{ev.get('n', idx)}"
        rows.append((iid, (
            fmt_clock(ev.get('t'), now) + (time.strftime(':%S', time.localtime(ev['t'])) if ev.get('t') else ''),
            ev.get('service', ''),
            str(port) if port is not None and port >= 0 else '',
            ev.get('ip') or '–',
            f"{GROUP_SYMBOL.get(group_of(kind), '·')} {kind_label(kind, s)}",
            str(ev.get('n', 1)) if ev.get('m') is not None else '1',
            detail,
        ), (group_of(kind),)))
        if len(rows) >= limit:
            break
    return rows


def event_services(events: list) -> list:
    return sorted({ev.get('service', '') for ev in events if ev.get('service')})


# ---------------------------------------------------------------------- statistics
def hour_buckets(hours: list, since: float, until: float, bucket: int) -> list:
    """ Hour records (snapshot 'hours' + archive 'hours') -> buckets for the statistics graph:
        [{'t', 'groups': {group: n}, 'bans', 'alerts', 'connects'}] oldest first, no gaps. """
    start = since - since % bucket
    if bucket >= 86400:                       # local midnight for day buckets
        lt = time.localtime(since)
        start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    count = int((until - start) // bucket) + 1
    buckets = [{'t': start + i * bucket, 'groups': dict.fromkeys(GROUP_IDS, 0), 'bans': 0, 'alerts': 0,
                'connects': 0} for i in range(count)]
    seen = set()
    for hour in hours:
        ts = hour.get('t', 0)
        if ts in seen or not since - 3600 < ts <= until:
            continue
        seen.add(ts)
        idx = int((ts - start) // bucket)
        if not 0 <= idx < count:
            continue
        b = buckets[idx]
        for key, num in (hour.get('events') or {}).items():
            kind = key.split(':', 1)[-1]
            if kind == 'tcp_connect':
                b['connects'] += num
            group = KIND_GROUP.get(kind)
            if group:
                b['groups'][group] += num
        b['bans'] += hour.get('bans', 0)
        b['alerts'] += hour.get('alerts', 0)
    return buckets


def top_counts(records: list, key: str, top: int = 10) -> list:
    """ Archive events (minute records with 'n') -> [(value, count)] """
    counts = {}
    for rec in records:
        val = rec.get(key)
        if val:
            counts[val] = counts.get(val, 0) + int(rec.get('n', 1))
    return sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:top]


def bucket_label(ts: float, bucket: int) -> str:
    if bucket < 86400:
        lt = time.localtime(ts)
        return time.strftime('%H' if lt.tm_hour else '%d.%m.', lt)
    return time.strftime('%d.%m.', time.localtime(ts))


# ---------------------------------------------------------------------- traffic
def traffic_rows(snap: dict, s=tr) -> list:
    traffic = (snap or {}).get('traffic') or {}
    totals = traffic.get('services', {})
    current = (traffic.get('current_minute') or {}).get('data', {})
    minutes = traffic.get('minutes') or []
    last = minutes[-1][1] if minutes else {}
    keys = set(totals)
    regs = {(v.get('service'), v.get('port_id', -1)): v for v in (snap or {}).get('services', [])}
    keys |= set(regs)
    rows = []
    for key in sorted(keys, key=lambda k: (str(k[0]), k[1] if k[1] is not None else -1)):
        tot = totals.get(key, [0, 0, 0, 0])
        lm = last.get(key, [0, 0, 0, 0])
        cur = current.get(key, [0, 0, 0, 0])
        reg = regs.get(key, {})
        local = reg.get('local') or ()
        rows.append((f'{key[0]}|{key[1]}', (
            key[0], str(key[1]) if key[1] is not None and key[1] >= 0 else '',
            (reg.get('proto') or '').upper(), f'{local[0]}:{local[1]}' if len(local) >= 2 else '',
            f'{fmt_bytes(lm[0] / 60)}B/s', f'{fmt_bytes(lm[1] / 60)}B/s',
            fmt_bytes(tot[0]), fmt_bytes(tot[1]), str(tot[2] + tot[3]),
            fmt_bytes(cur[0] + cur[1]),
        ), ('ok' if reg else 'knock',)))
    return rows


def minute_series(snap: dict, key=None) -> list:
    """ Last 60 full minutes (oldest first) of (rx_bytes, tx_bytes) – one service (key) or all.
        The running minute is left out (it would look like a drop). """
    traffic = (snap or {}).get('traffic') or {}
    data = list(traffic.get('minutes') or [])[-60:]
    series = []
    for _ts, values in data:
        rx = tx = 0
        for k, v in values.items():
            if key is None or tuple(k) == tuple(key):
                rx += v[0]
                tx += v[1]
        series.append((rx, tx))
    return [(0, 0)] * (60 - len(series)) + series


def top_ip_rows(snap: dict, now=None, banned=(), s=tr) -> list:
    now = now or time.time()
    traffic = (snap or {}).get('traffic') or {}
    rows = []
    for ent in traffic.get('top_ips', [])[:50]:
        ip = ent.get('ip', '')
        is_banned = ip in banned
        rows.append((ip, (
            ip, ', '.join(ent.get('services', [])), fmt_bytes(ent.get('rx_bytes')), fmt_bytes(ent.get('tx_bytes')),
            str(ent.get('rx_pkts', 0) + ent.get('tx_pkts', 0)), str(ent.get('pps', 0)),
            fmt_ago(ent.get('last'), now, s), s('sec_banned') if is_banned else '',
        ), ('login' if is_banned else '',)))
    return rows


# ---------------------------------------------------------------------- rules / settings
def rule_params(rule_id: str) -> list:
    """ Editable numeric parameters of a rule (beside mode). """
    base = ['count', 'window']
    if 'pps' in RULE_DEFS.get(rule_id, {}):
        base += ['pps', 'pps_window']
    return base


def service_label(service: str, s=tr) -> str:
    return s(f'sec_svc_{service}') if f'sec_svc_{service}' in STR_TABLE_SECURITY else service.upper()


def rule_values(cfg: dict, rule_id: str, service: str = '') -> dict:
    """ Mode and limits of a rule; with `service` its own values over those of the rule (A3). """
    ent = ((cfg or {}).get('rules') or {}).get(rule_id) or {}
    ret = {key: val for key, val in ent.items() if key != 'per_service'}
    if service:
        ret.update((ent.get('per_service') or {}).get(service) or {})
    return ret


def set_rule_service_values(ent: dict, service: str, values: dict):
    """ Store only what differs from the rule, so a later change of the rule still reaches the service. """
    own = {key: val for key, val in values.items() if ent.get(key) != val}
    ent.setdefault('per_service', {})[service] = own


def rule_rows(cfg: dict, s=tr) -> list:
    """ [(iid, (rule, mode, limit), tags)] - one row per rule, below it one per service with own values. """
    rows = []
    for rule_id in RULE_DEFS:
        ent = ((cfg or {}).get('rules') or {}).get(rule_id) or {}
        rows.append((rule_id, _rule_row(rule_values(cfg, rule_id), s(f'sec_rule_{rule_id}'), s)))
        for service in sorted(ent.get('per_service') or {}):
            name = s('sec_rule_for_service').format(service_label(service, s))
            rows.append((f'{rule_id}@{service}', _rule_row(rule_values(cfg, rule_id, service), name, s)))
    return [(iid, values, tags) for iid, (values, tags) in rows]


def _rule_row(ent: dict, name: str, s):
    limit = s('sec_limit').format(ent.get('count'), ent.get('window'))
    if 'pps' in ent:
        limit = s('sec_limit_pps').format(ent['pps'], ent['pps_window'])
    mode = ent.get('mode', 'off')
    tag = {'ban': 'login', 'warn': 'garbage', 'off': 'knock'}[mode]
    sym = {'ban': '⊘', 'warn': '◐', 'off': '○'}[mode]
    return (name, f'{sym} {s("sec_mode_" + mode)}', limit), (tag,)


def merge_cfg(base: dict, edited: dict, current: dict, path: str = ''):
    """ Three-way merge (GUI_LEITFADEN): only what was edited in the window overwrites `current`
        (changes made meanwhile e.g. by the CLI stay). Returns (merged, overwritten_paths). """
    merged = dict(current)
    overwritten = []
    for key in set(edited) | set(base):
        sub = f'{path}.{key}' if path else str(key)
        e_val, b_val, c_val = edited.get(key), base.get(key), current.get(key)
        if isinstance(e_val, dict) and isinstance(b_val, dict) and isinstance(c_val, dict):
            merged[key], over = merge_cfg(b_val, e_val, c_val, sub)
            overwritten += over
            continue
        if e_val == b_val:
            continue                                    # not edited here: keep current
        if c_val != b_val and c_val != e_val:
            overwritten.append(sub)                     # changed elsewhere too: the window wins
        merged[key] = e_val
    return merged, overwritten


def protect_rows(snap: dict, cfg: dict, s=tr) -> list:
    """ Effective protection list: manual entries (removable) and automatic ones (info). """
    manual = {norm_net(e['net']) for e in (cfg or {}).get('protect', [])}
    rows = []
    for ent in (snap or {}).get('protect', []):
        net = ent.get('net', '')
        is_manual = norm_net(net) in manual
        note = ent.get('note', '')
        if note == 'private':
            note = s('sec_protect_private')
        elif note == 'localhost':
            note = s('sec_protect_localhost')
        rows.append((norm_net(net), (net, s('sec_protect_manual') if is_manual else s('sec_protect_auto'), note),
                     ('ok' if is_manual else 'knock',)))
    rows.sort(key=lambda r: r[2] != ('ok',))
    return rows


def norm_net(text) -> str:
    """ '192.0.2.10' and '192.0.2.10/32' -> the same key. """
    net = parse_net(text)
    return str(net) if net is not None else str(text)


def bucket_tooltip(bucket: dict, size: int, s=tr) -> str:
    """ Tooltip of a statistics bar (hour, 6 h or day bucket). """
    if size < 86400:
        return strip_tooltip(bucket, s) if size == 3600 else \
            time.strftime('%d.%m. %H:%M', time.localtime(bucket['t'])) + '\n' + \
            strip_tooltip(bucket, s).split('\n', 1)[1]
    head = time.strftime('%a %d.%m.%Y', time.localtime(bucket['t']))
    return head + '\n' + strip_tooltip(bucket, s).split('\n', 1)[1]


def load_stats(sec, range_key: str, snap_hours: list, now=None) -> dict:
    """ Runner thread: archive hours + events for a range -> everything the statistics tab shows. """
    now = now or time.time()
    span, size = RANGES[range_key]
    since = now - span
    hours = list(snap_hours or [])
    if span > 86400:
        hours = sec.load_archive('hours', since, now + 1, None) + hours
    buckets = hour_buckets(hours, since, now, size)
    for bucket in buckets:
        bucket['total'] = sum(bucket['groups'].values())
    events = sec.load_archive('events', since, now + 1, None)
    actions = sec.load_archive('actions', since, now + 1, None)
    return {
        'range': range_key, 'size': size, 'buckets': buckets,
        'top_ips': top_counts([e for e in events if e.get('kind') not in ('tcp_connect', 'login_ok')], 'ip'),
        'top_kinds': top_counts(events, 'kind'),
        'bans': sum(1 for a in actions if a.get('action') == 'ban'),
        'alerts': sum(1 for a in actions if a.get('action') == 'alert'),
        'connects': sum(b['connects'] for b in buckets),
        'events': sum(b['total'] for b in buckets),
    }


# ---------------------------------------------------------------------- system schema (DEV-GUI frame)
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
    # PRIO 74 S8: failed logins slow down (login_wait_ip), login_fail only warns by default
    'aprs_srv': ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail', 'decode_error'),
}
for _svc in TCP_SERVICES:
    SERVICE_EVENTS.setdefault(_svc, ('tcp_connect', 'protocol_probe', 'flood', 'not_whitelisted', 'login_fail'))
# Rules that do not make a line "full": protocol_probe bans at once on every service by default,
# a full circle everywhere would say nothing (decision KOORDINATION>SECURITY-19).
NOT_FULL_RULES = ('protocol_probe',)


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


def _line_level(service: str, rules: list, cfg: dict, calls: int):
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


def line_states(snap: dict, cfg: dict, now=None, s=tr) -> list:
    """ One dict per line of the system schema (Tk-free, read only, from the published snapshot):

        service, port_id, proto, local, group ('transport' | 'radio' | 'login' | 'unwatched'),
        level   'empty' | 'half' | 'full'   what the system would do on this line
                (full: a rule other than protocol_probe bans, or the whitelist is on; half: rules only
                warn; empty: system off/not running, all rules off, or the service is not watched),
        alarm   'calm' | 'busy' | 'alert'   what happens now (alert: rule hit in the last hour;
                busy: more than BUSY_EVENTS_HOUR events in the last hour),
        events_1h, alerts_1h, bans, last_event, rules [(rule_id, mode)], whitelist (True/False/None),
        sentence  the state as text (colour is never the only signal).
    """
    now = now or time.time()
    snap = snap or {}
    st = snap.get('status') or {}
    running = bool(st) and st.get('running', True)
    enabled = running and st.get('enabled', True)
    per = st.get('per_service')
    lines_cnt = (per or {}).get('lines', {})
    bans_cnt = (per or {}).get('bans', {})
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

    regs = {(v.get('service', ''), v.get('port_id', -1)): v for v in snap.get('services', [])}
    keys = set(regs)
    keys |= {k for k in lines_cnt if k[0] not in LOGIN_SERVICES and k[0] != RADIO_SERVICE}
    entries = [(k, 'transport') for k in sorted(keys, key=lambda k: (k[0], k[1] if k[1] is not None else -1))]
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
            level, reason, num = _line_level(service, rules, cfg, st.get('calls', 0))
        alarm = 'alert' if alerts_1h else ('busy' if events_1h > BUSY_EVENTS_HOUR else 'calm')
        bans = bans_cnt.get(service, 0) if group != 'unwatched' else 0
        local = reg.get('local') or ()
        named = group in ('radio', 'login', 'unwatched') or f'sec_svc_{service}' in STR_TABLE_SECURITY
        name = s(f'sec_svc_{service}') if named else service.upper()
        if port_id is not None and port_id >= 0:
            name = f"{name} {s('sec_port_n').format(port_id)}"
        sentence = f"{name}: {s(reason).format(num)}"
        if (group != 'unwatched' and level != 'empty') or events_1h or alerts_1h:
            sentence += '; ' + s('sec_line_counts').format(events_1h, alerts_1h, bans)
        ret.append({
            'service': service, 'port_id': port_id, 'proto': reg.get('proto', ''),
            'local': f'{local[0]}:{local[1]}' if len(local) >= 2 else '', 'group': group,
            'level': level, 'alarm': alarm, 'events_1h': events_1h, 'alerts_1h': alerts_1h, 'bans': bans,
            'last_event': last, 'rules': rules, 'whitelist': white, 'sentence': sentence + '.',
        })
    return ret


def system_state(snap: dict, now=None, s=tr):
    """ (text, state) of the whole system – the centre node of the schema (same as the overview). """
    return state_sentence(snap, now, s)
