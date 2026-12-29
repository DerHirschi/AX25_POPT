"""User-DB model v2 (A3 S0, DEV-UserDB/berichte/SKIZZE_USERDB_SYNC.md section 4): source and time per public field.

Tk-free, stdlib only. The UserDB keeps on each Client:
    meta = {key: [ts, src, origin, hops, crc]}   only for the public fields (FIELDS below)
        ts      Unix seconds UTC of the value
        src     source rank letter (RANKS)
        origin  call of the station that recorded the value ('' = this station)
        hops    number of hand-overs (sync, later)
        crc     CRC32 (8 hex) of the value: a value changed by an old writer (direct attribute
                assignment, older PoPT) is noticed and recorded with source 'I'
    rev  = local change number of the last public change (for deltas)

Rank rule per field (report section 6.7, sketch 4.1):
    M (sysop here) always wins and is never replaced by anything else;
    U (the person) is only replaced by a newer U;
    otherwise the higher rank wins, on the same rank the newer time, then the smaller origin.
An empty value deletes only a value of the same origin (never an M of an other source).
Older PoPT versions load a v2 file without error: they ignore meta and rev (set_obj_att_fm_dict only takes known
attributes) and drop them when saving; the values themselves stay. The next start of a new version records the
values again (source I) - nothing is lost but the source.
"""
import time
import zlib

from cfg.constant import STATION_TYPS

# source ranks, highest first (report 6.7 + plan 3)
RANKS = 'MUWCFRBAKI'
SOURCE_NAMES = {'M': 'sysop', 'U': 'self', 'W': 'wp', 'C': 'directory', 'F': 'from', 'R': 'r-line', 'B': 'wp-bulletin',
                'A': 'aprs', 'K': 'ctext', 'I': 'import'}
# public fields with meta: key -> (Client attribute, max length); same keys as PUBLIC_*_FIELDS of UserDBmain
FIELDS = {
    'name': ('Name', 20), 'qth': ('QTH', 40), 'loc': ('LOC', 10), 'zip': ('ZIP', 10), 'land': ('Land', 30),
    'home_bbs': ('PRmail', 64), 'http': ('HTTP', 80),
    'typ': ('TYP', 15), 'software': ('Software', 30),
    'axip_reported': ('AXIP_reported', 80),         # PRIO 122 S2: UDS1 field A (UserDB/sync/axip_pub), never relayed
    'heard_reported': ('heard_reported', 6),        # PRIO 122 S3a: UDS1 field G, YYMMDD a partner last heard it
}
NOT_RELAYED = frozenset(('axip_reported', 'heard_reported'))         # sent only in the own record, never on, never in UDB GET
PERSONAL_KEYS = frozenset(('name', 'qth', 'loc', 'zip', 'land', 'home_bbs', 'http', 'axip_reported'))   # belong to the base call
ORIGIN_MAX = 9
NEVER_CUT = frozenset(('home_bbs', 'http', 'loc', 'axip_reported', 'heard_reported'))     # refused when too long (SECURITY>USERDB-1 MUSS-2)


def rank(src: str) -> int:
    """ 0 = highest; unknown sources rank below I """
    pos = RANKS.find(src) if isinstance(src, str) and len(src) == 1 else -1
    return pos if pos >= 0 else len(RANKS)


def capped(src: str, cap) -> str:
    """ The lower of source and cap (a cap of None changes nothing). """
    if cap is None or rank(cap) <= rank(src):
        return src
    return cap


def value_crc(value) -> str:
    return format(zlib.crc32(str(value if value is not None else '').encode('utf-8', 'replace')) & 0xFFFFFFFF, '08x')


EMPTY_CRC = value_crc('')
TOMBSTONE_AGE = 180 * 86400     # rule 5a: a clearing (meta with an empty value) is kept and passed on this long


def is_tombstone(item) -> bool:
    """ Meta item of a cleared field (rule 5a): source, time and origin of the clearing, value ''. """
    return item is not None and item[4] == EMPTY_CRC


def tombstone_expired(item, now_ts=None) -> bool:
    return is_tombstone(item) and item[0] + TOMBSTONE_AGE <= (now() if now_ts is None else now_ts)


def clean_meta(raw) -> dict:
    """ Stored meta -> valid dict (broken items dropped: their values are recorded again as I). """
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, item in raw.items():
        if key not in FIELDS or not isinstance(item, (list, tuple)) or len(item) != 5:
            continue
        ts, src, origin, hops, crc = item
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or src not in RANKS \
                or not isinstance(origin, str) or len(origin) > ORIGIN_MAX \
                or isinstance(hops, bool) or not isinstance(hops, int) or hops < 0 \
                or not isinstance(crc, str) or len(crc) != 8:
            continue
        out[key] = [int(ts), src, origin, hops, crc]
    return out


def _yymmdd(text: str) -> bool:
    if len(text) != 6 or not text.isdigit():
        return False
    try:
        import datetime
        datetime.datetime.strptime(text, '%y%m%d')
    except ValueError:
        return False
    return True


def check_value(key: str, value):
    """ Value of a public field as stored, or None if not acceptable. '' = delete. """
    from UserDB.UserDBmain import _clean_text, plausible_locator     # same cleaning as public_info
    if key not in FIELDS:
        return None
    if value is None:
        return None
    max_len = FIELDS[key][1]
    text = _clean_text(value, max(max_len, 1024))
    if len(text) > max_len:
        # a cut address or link would be wrong (mail to the wrong place): refuse, the old value stays
        if key in NEVER_CUT:
            return None
        text = text[:max_len]
    if not text:
        return '' if str(value).strip() == '' else None
    if key == 'loc':
        return plausible_locator(text) or None
    if key == 'home_bbs':
        # '@...' alone names no station (and is the UDS1 shorthand for the record's call): refuse
        return None if text.startswith('@') else text.upper()
    if key == 'typ':
        return text if text in STATION_TYPS else None
    if key == 'http':
        return text if text.lower().startswith(('http://', 'https://')) else None
    if key == 'axip_reported':
        from UserDB.sync.axip_pub import check
        return check(text)
    if key == 'heard_reported':
        return text if _yymmdd(text) else None
    return text


def wins(cur, src: str, ts: int, origin: str, empty: bool, own: str = '') -> bool:
    """ May a value of (src, ts, origin) replace the field with the meta item cur? own: the base call of this
        station - an origin '' (recorded here) counts as it in a tie, so both stations of a sync decide the same """
    if cur is not None and is_tombstone(cur):
        # rule 5a: the field is empty here; the clearing only beats a value of its origin that is not newer
        if empty:
            return False
        return src == 'M' or tombstone_expired(cur) or origin != cur[2] or ts > cur[0]
    if cur is None:
        return not empty
    cur_ts, cur_src, cur_origin = cur[0], cur[1], cur[2]
    if empty:
        # rule 5 (same origin) and rule 3 (time): a delayed older clearing must not empty a newer value
        return src == 'M' or (cur_src != 'M' and cur_origin == origin and ts >= cur_ts)
    if src == 'M':
        return True
    if cur_src == 'M':
        return False
    if cur_src == 'U':
        return src == 'U' and _newer(ts, origin or own, cur_ts, cur_origin or own)
    r_new, r_cur = rank(src), rank(cur_src)
    if r_new != r_cur:
        return r_new < r_cur
    if ts == cur_ts:
        return (origin or own) < (cur_origin or own)
    return _newer(ts, origin or own, cur_ts, cur_origin or own)


TS_RESOLUTION = 60      # UDS1 S3 sends times in minutes (doc/protokolle/userdb_sync.md 2.2, KOORDINATION 25.12.)


def _newer(ts: int, origin: str, cur_ts: int, cur_origin: str) -> bool:
    """ Rule 3 at the resolution of the sync: two origins within the same minute are a tie, the smaller origin
        call wins - so both stations decide the same, whatever seconds each one knows. Values of the same
        origin (local edits) keep the full seconds. """
    if origin != cur_origin and int(ts) // TS_RESOLUTION == int(cur_ts) // TS_RESOLUTION:
        return origin < cur_origin
    return ts > cur_ts


def keeps_tombstone(cur, src: str, ts: int, origin: str) -> bool:
    """ Rule 5a (doc/protokolle/userdb_sync.md 2.2, decided 2026-12-22): the field is already empty here and a
        clearing comes in. Keep it as our tombstone (so it travels on) when nothing better is known: no meta, an
        expired tombstone, or an older tombstone of no higher rank. A sysop clearing (M) stays. """
    if cur is None or tombstone_expired(cur):
        return True
    if not is_tombstone(cur):
        return wins(cur, src, ts, origin, True)     # stale meta of an empty field: the normal clearing rule
    if cur[1] == 'M' and src != 'M':
        return False
    return ts > cur[0]


def migrated_source(entry, key: str) -> str:
    """ Sketch N2 (decided): values present before v2 count as kept by the sysop (M) for name, QTH, locator and
        home BBS of entries the sysop visibly edited (Info or Sysop call set); everything else is import (I).
        TYP is no sign: the station ident sets it automatically. """
    if key in ('name', 'qth', 'loc', 'home_bbs'):
        info = getattr(entry, 'Info', '')
        sysop = getattr(entry, 'Sysop_Call', '')
        if (isinstance(info, str) and info.strip()) or (isinstance(sysop, str) and sysop.strip()):
            return 'M'
    return 'I'


def now() -> int:
    return int(time.time())
