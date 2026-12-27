"""
User lines of the own APRS bulletins (N128, doc/protokolle/aprs_bulletins.md 6.2-6.4, 7.2): who may send,
the limits per user and per station, start/change/stop/delete. Pure: no core, no clock of its own, no I/O.
The state is one plain dict (stored by the caller in data/aprs_runtime.popt, key 'aprs_bln_tx_state'):

    {'lines': [{'call', 'id', 'group', 'text', 'ports', 'via', 'started', 'duration_min', 'interval_min',
                'active', 'stopped_at', 'changes'}],
     'counters': {base call: {'day': 'YYYY-MM-DD' (UTC), 'starts': n}}}

Every check of 6.3 and 6.4 is done here, whatever the CLI checked before. Python >= 3.8, standard library.
"""
import re
import time

from ax25aprs.aprs_bln_tx import BlnError, check_text, user_timing
from ax25aprs.aprs_constant import APRS_CQ_ADDRESSES, is_special_addressee

USER_ACTIVE_MAX = 2
USER_STARTS_PER_DAY = 4
USER_CHANGES_MAX = 3
STATION_USER_ACTIVE_MAX = 6
USER_DELETE_AFTER_S = 24 * 3600
COUNTERS_MAX = 500          # S8 KANN: calls with a start today; full -> a new call is refused (fail-closed)
STOPPED_MAX = 50            # S8: stopped user lines kept at most (all users); the oldest go first

# reasons (short, no text of the user, no config): the CLI turns them into its answers
R_OFF = 'off'
R_LOCKED = 'locked'
R_UNPROVEN = 'unproven'
R_CALL = 'call'
R_OWN = 'own call'
R_BLOCKED = 'blocked'
R_NOT_ALLOWED = 'not allowed'
R_NO_PORT = 'no port'
R_LIMIT_USER = 'limit user'
R_LIMIT_DAY = 'limit day'
R_LIMIT_CHANGES = 'limit changes'
R_LIMIT_STATION = 'limit station'
R_TEXT = 'text'
R_NO_LINE = 'no line'
R_ACTIVE = 'active'

_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}\Z')
_NO_USER_CALLS = ('NOCALL', 'ID', 'BEACON', 'MAIL')     # plus APRS_CQ_ADDRESSES and is_special_addressee (R65 B20)


def new_state() -> dict:
    # 'sysop': {'<id>|<group>': {'started': ts, 'text': text}} of the active sysop lines (7.2, A1: survives a restart)
    return {'lines': [], 'counters': {}, 'sysop': {}}


def base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def utc_day(now: float) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(now))


def valid_user_call(base: str) -> bool:
    """ an amateur base call: 1-6 letters/digits with at least one digit and one letter, not a bulletin or
    broadcast address """
    if (not _CALL_RE.match(base) or base in _NO_USER_CALLS or base in APRS_CQ_ADDRESSES
            or is_special_addressee(base)):
        return False
    return any(ch.isdigit() for ch in base) and any(ch.isalpha() for ch in base)


def sender_refusal(call, proven: bool, cfg: dict, own_calls=(), locked: bool = False) -> str:
    """ 6.3 for ABTX and ABLN MY ('' = may send). cfg: normalize_cfg() output; own_calls: the station's calls
    (any SSID); locked: remote lock (stops user lines, Q1) or the beacon switch off. """
    if not proven:
        return R_UNPROVEN
    base = base_call(call)
    if not valid_user_call(base):
        return R_CALL
    if base in {base_call(c) for c in own_calls}:
        return R_OWN
    if not cfg.get('aprs_bln_tx_active') or not cfg.get('aprs_bln_user_tx') or not cfg.get('aprs_bln_user_ports'):
        return R_OFF
    if locked:
        return R_LOCKED
    if base in cfg.get('aprs_bln_user_block', []):
        return R_BLOCKED
    allow = cfg.get('aprs_bln_user_allow', [])
    if allow and base not in allow:
        return R_NOT_ALLOWED
    return ''


def _key(line) -> tuple:
    return line['call'], line['id'], line['group']


def find(state: dict, call, bid, group):
    base = base_call(call)
    for line in state.get('lines', []):
        if _key(line) == (base, bid, group):
            return line
    return None


def active_lines(state: dict, call=None) -> list:
    base = base_call(call) if call is not None else None
    return [ln for ln in state.get('lines', []) if ln.get('active') and (base is None or ln['call'] == base)]


def sweep(state: dict, now: float) -> list:
    """ lines past their lifetime become inactive; inactive lines older than 24 h are removed, and of the rest
    only the newest STOPPED_MAX stay (S8: changing calls must not grow the state); day counters of other days
    than today (UTC) are dropped. -> [(why, line)] for the log ('expired' | 'removed') """
    events, keep = [], []
    for line in state.get('lines', []):
        if line.get('active') and now >= line['started'] + line['duration_min'] * 60:
            line['active'], line['stopped_at'] = False, now
            events.append(('expired', line))
        if not line.get('active'):
            # an inactive line without stopped_at ages from its start, else it would stay for ever (Security SOLL 2)
            line['stopped_at'] = float(line.get('stopped_at') or line.get('started') or now)
        if not line.get('active') and now - line['stopped_at'] >= USER_DELETE_AFTER_S:
            events.append(('removed', line))
            continue
        keep.append(line)
    stopped = sorted((ln for ln in keep if not ln.get('active')), key=lambda ln: ln['stopped_at'])
    for line in stopped[:max(0, len(stopped) - STOPPED_MAX)]:
        keep.remove(line)
        events.append(('removed', line))
    state['lines'] = keep
    day = utc_day(now)
    counters = state.get('counters')
    if isinstance(counters, dict):
        for base in [b for b, c in counters.items() if not isinstance(c, dict) or c.get('day') != day]:
            del counters[base]
    return events


def _count_start(state, base, now) -> int:
    counter = state.setdefault('counters', {}).get(base)
    day = utc_day(now)
    if not isinstance(counter, dict) or counter.get('day') != day:
        return 0
    return int(counter.get('starts', 0) or 0)


def start(state: dict, call, bid: str, group: str, text, ports, via: str, now: float, hours=None) -> tuple:
    """ start a new line or change the text of an own active line with that id.
    ports: the ports already checked (user ports of the config and user_may_send); via: the station call the
    user is connected to. -> ('started' | 'changed', line) or raises BlnError(reason) """
    base = base_call(call)
    try:
        clean = check_text(text)
        interval, duration = user_timing(bid, hours)
    except BlnError as ex:
        raise BlnError(R_TEXT + ': ' + str(ex))
    if not ports:
        raise BlnError(R_NO_PORT)
    sweep(state, now)
    line = find(state, base, bid, group)
    if line is not None and line.get('active'):
        if int(line.get('changes', 0)) >= USER_CHANGES_MAX:
            raise BlnError(R_LIMIT_CHANGES)
        line['text'] = clean
        line['changes'] = int(line.get('changes', 0)) + 1
        return 'changed', line
    if len(active_lines(state, base)) >= USER_ACTIVE_MAX:
        raise BlnError(R_LIMIT_USER)
    if len(active_lines(state)) >= STATION_USER_ACTIVE_MAX:
        raise BlnError(R_LIMIT_STATION)
    if _count_start(state, base, now) >= USER_STARTS_PER_DAY:
        raise BlnError(R_LIMIT_DAY)
    if base not in state.setdefault('counters', {}) and len(state['counters']) >= COUNTERS_MAX:
        raise BlnError(R_LIMIT_STATION)     # never push out a counter: that would reset its call's day limit
    if line is not None:                    # a stopped line with that id: a new start replaces it
        state['lines'].remove(line)
    line = {'call': base, 'id': bid, 'group': group, 'text': clean, 'ports': list(ports),
            'via': str(via or '').upper(), 'started': now, 'duration_min': duration, 'interval_min': interval,
            'active': True, 'stopped_at': None, 'changes': 0}
    state.setdefault('lines', []).append(line)
    state['counters'][base] = {'day': utc_day(now), 'starts': _count_start(state, base, now) + 1}
    return 'started', line


def stop(state: dict, call, bid: str, group: str, now: float) -> dict:
    line = find(state, call, bid, group)
    if line is None or not line.get('active'):
        raise BlnError(R_NO_LINE)
    line['active'], line['stopped_at'] = False, now
    return line


def delete(state: dict, call, bid: str, group: str) -> dict:
    line = find(state, call, bid, group)
    if line is None:
        raise BlnError(R_NO_LINE)
    if line.get('active'):
        raise BlnError(R_ACTIVE)
    state['lines'].remove(line)
    return line


def drop_port(state: dict, allowed_ports, now: float) -> list:
    """ 9: the sysop took ports out of the user ports: lines lose them; a line with no port left stops """
    allowed = set(allowed_ports or [])
    stopped = []
    for line in active_lines(state):
        line['ports'] = [p for p in line['ports'] if p in allowed]
        if not line['ports']:
            line['active'], line['stopped_at'] = False, now
            stopped.append(line)
    return stopped


def clean_state(raw) -> dict:
    """ a stored state -> a state this module can use (bad entries dropped, never raises) """
    state = new_state()
    if not isinstance(raw, dict):
        return state
    for line in raw.get('lines', []) if isinstance(raw.get('lines'), list) else []:
        try:
            item = {'call': base_call(line['call']), 'id': str(line['id']), 'group': str(line.get('group') or ''),
                    'text': check_text(line['text']), 'ports': [int(p) for p in line.get('ports', [])],
                    'via': str(line.get('via') or ''), 'started': float(line['started']),
                    'duration_min': int(line['duration_min']), 'interval_min': int(line['interval_min']),
                    'active': line.get('active') is True,
                    'stopped_at': None if line.get('stopped_at') is None else float(line['stopped_at']),
                    'changes': int(line.get('changes', 0))}
        except (KeyError, TypeError, ValueError, BlnError):
            continue
        state['lines'].append(item)
    counters = raw.get('counters', {})
    for call, counter in (counters.items() if isinstance(counters, dict) else []):
        if isinstance(counter, dict) and isinstance(counter.get('day'), str):
            try:
                state['counters'][base_call(call)] = {'day': counter['day'], 'starts': int(counter.get('starts', 0))}
            except (TypeError, ValueError):
                continue
    sysop = raw.get('sysop', {})
    for key, item in (sysop.items() if isinstance(sysop, dict) else []):
        try:
            if isinstance(key, str) and '|' in key and isinstance(item, dict):
                state['sysop'][key] = {'started': float(item['started']), 'text': str(item.get('text', ''))}
        except (KeyError, TypeError, ValueError):
            continue
    return state
