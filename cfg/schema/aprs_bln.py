"""
Own APRS bulletins (N128, doc/protokolle/aprs_bulletins.md): the pure rules - ids, text, lifetimes, the config
check of 7.1, path and info field. No area of the settings tree (cfg/cfg_schema.HELPER_MODULES): the settings
page 'Bulletins (send)' checks the sysop lines with these rules also without a core (7.4), and the station
(ax25aprs/aprs_bln_tx, aprs_bln_users, aprs_bln_core) uses the same ones. Standard library only, no state.

    parse_id(token)              'BLN3' / '3' / '2CLUB' / 'A' -> (id, group); BlnError with a reason
    addressee(bid, group)        the 9 characters of the APRS addressee ('BLN2CLUB ')
    check_text(text)             3.2: cleaned text or BlnError (never cut)
    sysop_limits(bid) / user_timing(bid, hours)     4.1
    normalize_line(line, strict) / normalize_cfg(cfg)   7.1: bad -> factory (or BlnError when strict)
    tx_path(port_path, station_call)                3.3: cleaned path, user lines with '<station>*' first
    info_field(bid, group, text)                    3.1/3.2: the APRS info field
"""
import re
from collections.abc import Mapping

TEXT_MAX = 67
GROUP_MAX = 5
INET_PORT_IDS = ('I-NET',)

# 4.1 (minutes): (factory, min, max)
BLN_INTERVAL = (30, 10, 240)
BLN_DURATION = (240, 60, 1440)
ANN_INTERVAL = (60, 30, 1440)
ANN_DURATION = (2880, 60, 5760)
USER_BLN_INTERVAL = 30
USER_BLN_DURATION = 240
USER_ANN_INTERVAL = 60
USER_ANN_DURATION_MAX = 1440

SYSOP_ACTIVE_MAX = 10

_ID_RE = re.compile(r'^(?:BLN)?([0-9A-Z])([A-Z0-9]{0,%d})$' % GROUP_MAX)
_TEXT_FORBIDDEN = set('|~{')
_UMLAUTS = (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss'))

CFG_DEFAULTS = {
    'aprs_bln_tx_active': False,
    'aprs_bln_tx': [],
    'aprs_bln_user_tx': False,
    'aprs_bln_user_ports': [],
    'aprs_bln_user_allow': [],
    'aprs_bln_user_block': [],
}


class BlnError(ValueError):
    """ a refused input; str(ex) is a short reason without the text (safe for logs and the CLI) """


def parse_id(token) -> tuple:
    """ 'BLN3', '3', 'BLN2CLUB', '2club', 'A' -> (id, group). A group only after a digit id. """
    raw = str(token or '').strip().upper()
    match = _ID_RE.match(raw)
    if not match:
        raise BlnError('invalid id')
    bid, group = match.group(1), match.group(2)
    if group and not bid.isdigit():
        raise BlnError('group only after a digit id')
    if group and not any(ch.isalpha() for ch in group):
        raise BlnError('group needs a letter')      # 'BLN10' is no group bulletin (spec B1)
    if raw.startswith('BLN') and len(raw) == 3:
        raise BlnError('invalid id')
    return bid, group


def addressee(bid: str, group: str = '') -> str:
    """ the 9 characters of the addressee; BlnError (a ValueError) for anything that is no valid id/group """
    bid, group = str(bid or ''), str(group or '')
    if len(bid) != 1 or not re.fullmatch(r'[0-9A-Za-z]', bid) or not re.fullmatch(r'[0-9A-Za-z]{0,%d}' % GROUP_MAX, group):
        raise BlnError('invalid id')
    bid, group = parse_id(bid + group)
    return ('BLN' + bid + group).ljust(9)


def is_announcement(bid: str) -> bool:
    return str(bid).isalpha()


def check_text(text) -> str:
    """ 3.2: umlauts to ASCII, line breaks and tabs to one space, ends stripped; refused (never cut) when
    longer than 67, empty or with a character outside 0x20-0x7E or one of | ~ { """
    out = str(text if text is not None else '')
    for old, new in _UMLAUTS:
        out = out.replace(old, new)
    out = re.sub(r'[\r\n\t]+', ' ', out).strip()
    if not out:
        raise BlnError('empty text')
    if any(not (0x20 <= ord(ch) <= 0x7E) or ch in _TEXT_FORBIDDEN for ch in out):
        raise BlnError('forbidden character')
    if len(out) > TEXT_MAX:
        raise BlnError(f'text longer than {TEXT_MAX}')
    return out


def sysop_limits(bid: str) -> tuple:
    """ ((interval factory, min, max), (duration factory, min, max)) in minutes """
    return (ANN_INTERVAL, ANN_DURATION) if is_announcement(bid) else (BLN_INTERVAL, BLN_DURATION)


def user_timing(bid: str, hours=None) -> tuple:
    """ (interval_min, duration_min) of a user line; hours (1-24) only shortens an announcement """
    if not is_announcement(bid):
        if hours is not None:
            raise BlnError('/H only for announcements')
        return USER_BLN_INTERVAL, USER_BLN_DURATION
    if hours is None:
        return USER_ANN_INTERVAL, USER_ANN_DURATION_MAX
    if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= 24:
        raise BlnError('hours 1-24')
    return USER_ANN_INTERVAL, hours * 60


def _in(value, limits) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and limits[1] <= value <= limits[2]


def _port_list(value) -> list:
    """ RF port ids (int); None when the value is no list or holds anything else (I-NET included) """
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    for port in value:
        if isinstance(port, bool) or str(port) in INET_PORT_IDS:
            return None
        try:
            port = int(port)
        except (TypeError, ValueError):
            return None
        if port < 0:
            return None
        if port not in out:
            out.append(port)
    return out


def _call_list(value) -> list:
    if not isinstance(value, (list, tuple)):
        return None
    out = []
    for call in value:
        if not isinstance(call, str) or not re.fullmatch(r'[A-Za-z0-9]{1,6}(-[0-9]{1,2})?', call.strip()):
            return None
        base = call.strip().upper().split('-')[0]
        if base not in out:
            out.append(base)
    return out


def normalize_line(line, strict: bool = False) -> dict:
    """ one sysop line of 'aprs_bln_tx' -> clean dict, or None (bad id or text). 'inet' is dropped (N128).
    Not strict (the stored config, 7.1): a bad interval or lifetime gets its factory value, I-NET and bad ports are
    left out. strict (aprs.bln_tx_set): any of them refuses the line. """
    if not isinstance(line, Mapping):         # also a frozen config (MappingProxyType)
        return None
    try:
        bid, group = parse_id(str(line.get('id', '')) + str(line.get('group', '') or ''))
        text = check_text(line.get('text', ''))
    except BlnError:
        return None
    interval_l, duration_l = sysop_limits(bid)
    interval = line.get('interval_min', interval_l[0])
    duration = line.get('duration_min', duration_l[0])
    raw_ports = line.get('ports', [])
    if strict or not isinstance(raw_ports, (list, tuple)):
        ports = _port_list([p for p in raw_ports if str(p) not in INET_PORT_IDS]
                           if isinstance(raw_ports, (list, tuple)) else raw_ports)
    else:       # A4: a bad port drops out alone, the good ones stay
        ports = []
        for port in raw_ports:
            for good in _port_list([port]) or []:
                if good not in ports:
                    ports.append(good)
    if strict and (not _in(interval, interval_l) or not _in(duration, duration_l) or ports is None
                   or (isinstance(raw_ports, (list, tuple)) and len(ports) != len(raw_ports))):
        return None
    out = {'id': bid, 'group': group, 'text': text, 'ports': ports or [],
           'interval_min': interval if _in(interval, interval_l) else interval_l[0],     # 7.1: bad -> factory
           'duration_min': duration if _in(duration, duration_l) else duration_l[0],
           'active': line.get('active', False) is True}
    started = line.get('started')
    if isinstance(started, (int, float)) and not isinstance(started, bool):
        out['started'] = float(started)
    return out


def _reset(line: dict, clean: dict) -> bool:
    """ True if normalize_line set a value back (interval, lifetime) or left a port out; I-NET does not count """
    if any(k in line and line[k] != clean[k] for k in ('interval_min', 'duration_min')):
        return True
    raw = line.get('ports', [])
    raw = [p for p in raw if str(p) not in INET_PORT_IDS] if isinstance(raw, (list, tuple)) else raw
    return _port_list(raw) != clean['ports'] and not (raw == [] and clean['ports'] == [])


def normalize_cfg(cfg) -> tuple:
    """ 7.1 -> (clean dict of the six keys, [keys that were bad and got their factory value]).
    Sysop lines: a bad line is dropped (key 'aprs_bln_tx' named once); 'inet' of an old line is dropped
    without counting as bad (11.1, the caller logs it once). Duplicate ids: the first one stays. """
    cfg = cfg if isinstance(cfg, Mapping) else {}       # also a frozen config (MappingProxyType)
    out, bad = {}, []
    for key in ('aprs_bln_tx_active', 'aprs_bln_user_tx'):
        value = cfg.get(key, CFG_DEFAULTS[key])
        out[key] = value if isinstance(value, bool) else CFG_DEFAULTS[key]
        if not isinstance(value, bool):
            bad.append(key)
    ports = _port_list(cfg.get('aprs_bln_user_ports', []))
    out['aprs_bln_user_ports'] = ports if ports is not None else []
    if ports is None:
        bad.append('aprs_bln_user_ports')
    for key in ('aprs_bln_user_allow', 'aprs_bln_user_block'):
        calls = _call_list(cfg.get(key, []))
        out[key] = calls if calls is not None else []
        if calls is None:
            bad.append(key)
    lines, seen, broken = [], set(), False
    raw = cfg.get('aprs_bln_tx', [])
    for line in raw if isinstance(raw, (list, tuple)) else []:
        clean = normalize_line(line)
        if clean is None or (clean['id'], clean['group']) in seen:
            broken = True
            continue
        seen.add((clean['id'], clean['group']))
        lines.append(clean)
        if _reset(line, clean):
            broken = True               # A5: a value of the line got its factory value or a port fell out
    if not isinstance(raw, (list, tuple)) or broken:
        bad.append('aprs_bln_tx')
    active = [ln for ln in lines if ln['active']]
    for line in active[SYSOP_ACTIVE_MAX:]:
        line['active'] = False
    if len(active) > SYSOP_ACTIVE_MAX:
        bad.append('aprs_bln_tx')
    out['aprs_bln_tx'] = lines
    return out, bad


def has_old_inet(cfg) -> bool:
    raw = cfg.get('aprs_bln_tx', []) if isinstance(cfg, Mapping) else []
    return any(isinstance(ln, Mapping) and 'inet' in ln for ln in (raw if isinstance(raw, (list, tuple)) else []))


def tx_path(port_path, station_call: str = '') -> list:
    """ 3.3: the port's message path without '*', TCPIP/TCPXX and q-constructs; a user line gets the marked
    station call first (added after the cleaning, which would remove the '*') """
    out = []
    skip = False
    for elm in port_path or []:
        call = str(elm or '').strip().replace('*', '')
        if not call:
            continue
        if skip:
            skip = False
            continue
        if len(call) == 3 and call.startswith('qA'):
            skip = True
            continue
        if call.upper() in ('TCPIP', 'TCPXX'):
            continue
        out.append(call)
    if station_call:
        out = [str(station_call).upper().replace('*', '') + '*'] + out
    return out


def info_field(bid: str, group: str, text: str) -> str:
    """ the APRS info field ':BLN3     :text' (no message number) """
    return f":{addressee(bid, group)}:{text}"
