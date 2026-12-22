"""
    PoPT - filters of the built-in APRS server (PRIO 74, SKIZZE_APRS_SERVER.md §2). Tk-free, pure.

    Subset of the APRS-IS server filter syntax (javAPRSSrvr / aprsc), parts separated by blanks:
        r/lat/lon/km     range around a point          m/km            range around the own position
        p/aa/bb          from call starts with          b/call/call*    from call (wildcard *)
        o/name/name*     object / item name             t/poimqstunw    packet types
        s/pri/alt/over   symbols (primary / alternate table, overlay chars)
        d/digi/digi*     digipeater in the path         u/dest/dest*    destination (tocall)
        g/call/call*     message / bulletin addressee
    A part starting with '-' excludes (e.g. -t/w). No part with a positive filter = everything, minus exclusions.
    Unknown parts are ignored and returned to the caller ('# filter part ignored').
    Input is foreign: at most MAX_LEN characters and MAX_PARTS parts, numbers range-checked, no regex built
    from user text (wildcards are compared by prefix).
"""
import math

MAX_LEN = 512
MAX_PARTS = 32
MAX_ARGS = 9            # values per part (as aprsc)
KINDS = 'rmpbotsdug'
TYPE_LETTERS = 'poimqstunw'

# aprslib 'format' -> APRS-IS type letter
_FORMAT_TYPE = {
    'uncompressed': 'p', 'compressed': 'p', 'mic-e': 'p',
    'object': 'o', 'item': 'i', 'message': 'm', 'bulletin': 'm', 'status': 's',
    'telemetry': 't', 'telemetry-message': 't', 'wx': 'w', 'user-defined': 'u', 'thirdparty': '',
}


def _num(text: str, lo: float, hi: float):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if math.isnan(value) or not lo <= value <= hi:
        return None
    return value


def _calls(args) -> tuple:
    return tuple(a.upper() for a in args if a and len(a) <= 12 and a.isprintable())


def _call_match(call: str, patterns) -> bool:
    call = (call or '').upper()
    for pat in patterns:
        if pat.endswith('*'):
            if call.startswith(pat[:-1]):
                return True
        elif call == pat:
            return True
    return False


def parse_filter(text: str):
    """ -> (parts, ignored): parts = [(negative, kind, args)], ignored = list of the parts not understood """
    text = str(text or '')[:MAX_LEN]
    parts, ignored = [], []
    for raw in text.split()[:MAX_PARTS]:
        neg = raw.startswith('-')
        body = raw[1:] if neg else raw
        fields = body.split('/')
        kind = fields[0].lower()
        args = fields[1:1 + MAX_ARGS]
        parsed = None
        if len(kind) == 1 and kind in KINDS and args:
            parsed = _parse_part(kind, args)
        if parsed is None:
            ignored.append(raw)
        else:
            parts.append((neg, kind, parsed))
    return parts, ignored


def _parse_part(kind: str, args):
    if kind == 'r':
        if len(args) != 3:
            return None
        lat, lon, km = _num(args[0], -90, 90), _num(args[1], -180, 180), _num(args[2], 0, 20100)
        return None if None in (lat, lon, km) else (lat, lon, km)
    if kind == 'm':
        km = _num(args[0], 0, 20100)
        return None if km is None else (km,)
    if kind == 't':
        letters = ''.join(ch for ch in args[0].lower() if ch in TYPE_LETTERS)
        return letters or None
    if kind == 's':
        return tuple(args[:3])
    calls = _calls(args)
    if kind == 'p':
        return tuple(c for c in calls if '*' not in c) or None
    return calls or None


def distance_km(lat1, lon1, lat2, lon2) -> float:
    rlat1, rlat2 = math.radians(lat1), math.radians(lat2)
    dlat, dlon = rlat2 - rlat1, math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def packet_type(pack: dict) -> str:
    letter = _FORMAT_TYPE.get(pack.get('format', ''), '')
    if letter == 'p' and pack.get('weather'):
        return 'w'
    return letter


def _match_part(kind: str, args, pack: dict, own_pos) -> bool:
    if kind in ('r', 'm'):
        lat, lon = pack.get('latitude'), pack.get('longitude')
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return False
        if kind == 'r':
            return distance_km(args[0], args[1], lat, lon) <= args[2]
        if own_pos is None:
            return False
        return distance_km(own_pos[0], own_pos[1], lat, lon) <= args[0]
    if kind == 'p':
        frm = (pack.get('from') or '').upper()
        return any(frm.startswith(p) for p in args)
    if kind == 'b':
        return _call_match(pack.get('from', ''), args)
    if kind == 'o':
        return _call_match((pack.get('object_name') or '').strip(), args)
    if kind == 't':
        return packet_type(pack) in args if packet_type(pack) else False
    if kind == 's':
        table, code = pack.get('symbol_table', ''), pack.get('symbol', '')
        if not code:
            return False
        pri, alt = args[0], args[1] if len(args) > 1 else ''
        over = args[2] if len(args) > 2 else ''
        if table == '/':
            return code in pri
        if code not in alt:
            return False
        return not over or table in over
    if kind == 'd':
        path = [str(p).rstrip('*').upper() for p in pack.get('path', []) or []]
        return any(_call_match(p, args) for p in path)
    if kind == 'u':
        return _call_match(pack.get('to', ''), args)
    if kind == 'g':
        return _call_match((pack.get('addresse') or '').strip(), args)
    return False


class APRSServerFilter:
    """ One client's filter. match(pack, own_pos) with an aprslib-like dict. """

    def __init__(self, text: str = ''):
        self.text = ''
        self.parts = []
        self.ignored = []
        self.set(text)

    def set(self, text: str) -> list:
        """ new filter; returns the ignored parts """
        self.parts, self.ignored = parse_filter(text)
        self.text = ' '.join(raw for raw in str(text or '')[:MAX_LEN].split()[:MAX_PARTS])
        return list(self.ignored)

    def match(self, pack: dict, own_pos=None) -> bool:
        positive = [p for p in self.parts if not p[0]]
        hit = not positive or any(_match_part(kind, args, pack, own_pos) for _neg, kind, args in positive)
        if not hit:
            return False
        return not any(_match_part(kind, args, pack, own_pos) for neg, kind, args in self.parts if neg)
