"""Network inventory: check what a supplier delivers (DATENMODELL_NETZINVENTAR.md section 4).

Pure functions, no thread, no DB. A batch is taken as a whole or not at all when it is too big; single entries
that fail a check are dropped and counted by reason. Optional fields that fail are dropped, the entry stays.
"""
import math
from collections import Counter

from core.net_inventory import catalog as cat

TS_FUTURE_S = 300           # ts at most this far in the future
TS_PAST_S = 7 * 86400       # ... and at most this old
BAD_CALLS_MAX = 20          # rejected call values kept per batch for the log
_DIGITS = frozenset('0123456789')
_CALL_CHARS = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')


def normalize_call(value) -> str:
    """ AX.25 call 'BASE[-SSID]' in upper case without '-0', or '' if it is no valid call.
        Base 1-6 letters/digits, SSID 0-15 - what AX.25/NET/ROM take (fnc.ax25_fnc.validate_ax25Call,
        ax25_netrom.codec.is_valid_call). No digit or letter is required: CB nodes like 'FRNOD' are
        legitimate (KOORDINATION>USERDB-55, before every such NR entry was dropped as 'call'). """
    if not isinstance(value, str) or not value.isascii():
        return ''               # H48F-CORE-7: upper()/isdigit() take Unicode ('ı' -> 'I', '²' is a digit)
    text = value.strip().upper()
    if not text or len(text) > 9:
        return ''
    base, sep, ssid = text.partition('-')
    if not 1 <= len(base) <= 6 or not set(base) <= _CALL_CHARS:
        return ''
    if sep:
        if not 1 <= len(ssid) <= 2 or not set(ssid) <= _DIGITS or int(ssid) > 15:
            return ''
        if int(ssid):
            return f'{base}-{int(ssid)}'
    return base


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _text(value, max_len: int) -> str:
    """ Printable one-line text, '' if none. Longer text is cut. """
    if not isinstance(value, str):
        return ''
    text = ''.join(ch for ch in value if ch.isprintable())
    return ' '.join(text.split())[:max_len]


def _port(value, ports):
    """ Port id or NO_PORT; None if the port is unknown. """
    if value is None:
        return cat.NO_PORT
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value == cat.NO_PORT:
        return value
    if value < 0 or (ports is not None and value not in ports):
        return None
    return value


def _ts(value, now):
    ts = _number(value)
    if ts is None or ts > now + TS_FUTURE_S or ts < now - TS_PAST_S:
        return None
    return int(ts)


def _locator(value) -> str:
    from fnc.loc_fnc import clean_locator, is_valid_locator
    if not isinstance(value, str):
        return ''
    loc = clean_locator(value)
    if len(loc) not in (4, 6, 8) or not is_valid_locator(loc):
        return ''
    return loc


def _position(entry: dict, out: dict):
    lat, lon = _number(entry.get('lat')), _number(entry.get('lon'))
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0):
        out['lat'], out['lon'] = float(lat), float(lon)
    if 'loc' in entry:
        loc = _locator(entry.get('loc'))
        if loc:
            out['loc'] = loc


class CheckResult:
    """ Checked entries of one batch plus counters. """

    def __init__(self):
        self.sights = []
        self.links = []
        self.rejected = Counter()       # reason -> number of entries
        self.unknown_keys = set()
        self.bad_calls = []             # rejected call values (repr, at most BAD_CALLS_MAX) for the log

    def reject(self, reason: str, n: int = 1):
        self.rejected[reason] += n

    def bad_call(self, *values):
        for value in values:
            if len(self.bad_calls) < BAD_CALLS_MAX:
                self.bad_calls.append(repr(value)[:24])


def check_sight(entry, src: str, now: float, ports, res: CheckResult):
    if not isinstance(entry, dict):
        res.reject('format')
        return None
    res.unknown_keys.update(k for k in entry if k not in cat.SIGHT_KEYS)
    src = entry.get('src', src)
    if src not in cat.SRC:
        res.reject('src')
        return None
    call = normalize_call(entry.get('call'))
    if not call:
        res.reject('call')
        res.bad_call(entry.get('call'))
        return None
    ts = _ts(entry.get('ts'), now)
    if ts is None:
        res.reject('ts')
        return None
    port = _port(entry.get('port'), ports)
    if port is None:
        res.reject('port')
        return None
    out = dict(call=call, src=src, ts=ts, port=port)
    typ = entry.get('typ')
    if typ in cat.TYP:
        out['typ'] = typ
    elif typ not in (None, ''):
        res.reject('typ_value')         # entry stays, the value is dropped
    how = entry.get('how')
    if how in cat.HOW[src]:
        out['how'] = how
    elif how not in (None, ''):
        res.reject('how_value')
    alias = _text(entry.get('alias'), cat.ALIAS_MAX + 1)
    hidden = entry.get('hidden') is True
    if alias.startswith('#'):           # feed before N1: '#ALIAS' means hidden
        alias, hidden = alias[1:], True
    if alias:
        out['alias'] = alias[:cat.ALIAS_MAX].upper()
        out['hidden'] = hidden
    software = _text(entry.get('software'), cat.SOFTWARE_MAX)
    if software:
        out['software'] = software
    first = _number(entry.get('first_seen'))
    if first is not None and now - 10 * 365 * 86400 <= first <= ts:
        out['first_seen'] = int(first)
    _position(entry, out)
    if entry.get('mobile') is True:
        out['mobile'] = True
    for key in ('frames', 'bytes'):
        val = _number(entry.get(key))
        if isinstance(val, int) and val >= 0:
            out[key] = val
    return out


def check_link(entry, src: str, now: float, ports, res: CheckResult):
    if not isinstance(entry, dict):
        res.reject('format')
        return None
    res.unknown_keys.update(k for k in entry if k not in cat.LINK_KEYS)
    src = entry.get('src', src)
    if src not in cat.SRC:
        res.reject('src')
        return None
    a, b = normalize_call(entry.get('a')), normalize_call(entry.get('b'))
    if not a or not b or a == b:
        res.reject('call')
        res.bad_call(*[v for v, ok in ((entry.get('a'), a), (entry.get('b'), b)) if not ok])
        return None
    kind = entry.get('kind')
    if kind not in cat.KIND:
        res.reject('kind')
        return None
    ts = _ts(entry.get('ts'), now)
    if ts is None:
        res.reject('ts')
        return None
    port = _port(entry.get('port'), ports)
    if port is None:
        res.reject('port')
        return None
    out = dict(a=a, b=b, kind=kind, ts=ts, port=port, src=src)
    quality = entry.get('quality')
    if kind in cat.QUALITY_KINDS and isinstance(quality, int) and not isinstance(quality, bool) \
            and 0 <= quality <= 255:
        out['quality'] = quality
    return out


def check_batch(batch, now: float, ports=None, batch_max_items: int = cat.DEFAULTS['batch_max_items'],
                default_src: str = '') -> CheckResult:
    """ One supplier batch {'time', 'src'?, 'sights': [...], 'links': [...]}. ports: set of valid port ids
        or None (not checked). A batch with more than batch_max_items entries is dropped as a whole. """
    res = CheckResult()
    if not isinstance(batch, dict):
        res.reject('format')
        return res
    sights, links = batch.get('sights') or [], batch.get('links') or []
    if not isinstance(sights, list) or not isinstance(links, list):
        res.reject('format')
        return res
    if len(sights) + len(links) > batch_max_items:
        res.reject('batch_too_big', len(sights) + len(links))
        return res
    src = batch.get('src', default_src)
    for entries, check, target in ((sights, check_sight, res.sights), (links, check_link, res.links)):
        for entry in entries:
            try:
                out = check(entry, src, now, ports, res)
            except Exception:   # H48F-CORE-7: one broken entry is dropped and counted, never the whole batch
                res.reject('format')
                continue
            if out is not None:
                target.append(out)
    return res
