"""
NETX building blocks for the regular exchange and its change update (doc/protokolle/bbs_netx.md 2.2, 3.2, 3.2.1;
KOORDINATION>BBS-252, R82: pure parts only - no night job, no sending, no GUI).

* routes_rows(paths, partners, now, own_call): the `routes` rows from the stored forward ways (fwdPaths rows) -
  one row per target: a BBS target where its way has n30 >= 2, the other BBS under the row of their region.
* links_rows(candidates, is_infra, tell_ip): the `links` rows - calls of rule I only (UserDB/sync/infra.infra_kind
  is the caller's is_infra), never an IP address; medium 'I' only with netx_tell_ip_links.
* snapshot(kind, rows) / diff(kind, old, rows): what counts as a change (3.2.1); the drift fields age_d, n30 and
  ok_pct never do.
* ChangeThrottle: quiet time, one change update per partner and UTC day, an interval run due within 24 h first.
* plan(kind, rows, old_snapshot, base_seq): ('none' | 'delta' | 'whole', block rows); a delta bigger than half a
  whole run goes whole.
All calls and targets in upper case; values only from the pattern of 2.2. No Tk, no DB, no I/O.
"""
import re
import time
from datetime import datetime

from bbs import bbs_netx

DAY = 86400
QUIET_MIN = (10, 240)                   # netx_change_quiet_min
QUIET_DEFAULT = 30
PER_DAY = 1                             # netx_change_per_day, fixed (3.2.1)
INTERVAL_AHEAD = DAY                    # a whole run due within 24 h makes the change update wait for it
N30_MIN = 2
TARGET_RE = re.compile(r'^[A-Z0-9#]{1,12}(\.[A-Z0-9#]{1,12})*\Z')
TARGET_MAX = 30
LTYPE_ORDER = ('F', 'N', 'D')           # one link row per call: forward partner before NET/ROM before digi
CHANGE_FIELDS = {'routes': (1, 2, 3), 'links': (1, 2, 3)}     # routes: tkind, via, hops; links: ltype, medium, state


def _call(value) -> str:
    call = str(value or '').strip().upper()
    return call if bbs_netx.CALL_RE.match(call.split('-')[0]) and len(call) <= 9 else ''


def _when(value):
    """ lastUpdate of fwdPaths (local SQL text) or an epoch / datetime -> epoch seconds, None when unreadable """
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        return value.timestamp()
    try:
        return datetime.strptime(str(value)[:19], '%Y-%m-%d %H:%M:%S').timestamp()
    except (TypeError, ValueError):
        return None


def _median(values) -> int:
    vals = sorted(int(v) for v in values)
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) // 2


def _region(regions) -> str:
    """ destR1-6 of fwdPaths -> '#AB.DEU.EU' ('' when none or not of the pattern) """
    text = '.'.join(str(r).strip().upper() for r in regions or () if str(r or '').strip())
    return text if text and len(text) <= TARGET_MAX and TARGET_RE.match(text) else ''


def _best_way(ways: dict, now: float):
    """ ways {via: [(epoch, hops)]} -> (via, hops median of 30 days, age_d, n30) of the way with most n30 (ties:
        fewer hops, newer, call) or None """
    best = None
    for via, seen in ways.items():
        recent = [(t, h) for t, h in seen if now - t <= 30 * DAY]
        if not recent:
            continue
        n30 = len(recent)
        hops = _median(h for _t, h in recent)
        age = int(max(0.0, now - max(t for t, _h in seen)) // DAY)
        key = (-n30, hops, age, via)
        if best is None or key < best[0]:
            best = (key, (via, hops, age, n30))
    return best[1] if best else None


def routes_rows(paths, partners, now: float = None, own_call: str = ''):
    """ paths: dicts of fwdPaths (destBBS, fromBBS, hops, destR1..destR6 or regions, lastUpdate).
        partners: the base calls of the configured forward partners (the via must be one). -> (rows, trunc):
        rows [(target, tkind, via, hops, age_d, n30)] sorted by n30 (most first), at most ROW_MAX. """
    now = time.time() if now is None else now
    partners = {str(p).upper().split('-')[0] for p in partners or ()}
    own = str(own_call or '').upper().split('-')[0]
    by_bbs, regions = {}, {}
    for p in paths or ():
        dest = _call(p.get('destBBS'))
        via = _call(p.get('fromBBS')).split('-')[0]
        when = _when(p.get('lastUpdate'))
        try:
            hops = int(p.get('hops') or 0)
        except (TypeError, ValueError):
            continue
        if not dest or not via or via not in partners or when is None or dest.split('-')[0] == own or hops < 0:
            continue
        dest = dest.split('-')[0]
        by_bbs.setdefault(dest, {}).setdefault(via, []).append((when, hops))
        reg = _region(p.get('regions') or [p.get(f'destR{n}') for n in range(1, 7)])
        if reg:
            regions.setdefault(dest, reg)
    rows, rest = [], {}
    for dest, ways in by_bbs.items():
        way = _best_way(ways, now)
        if way and way[3] >= N30_MIN:
            rows.append((dest, 'B', *way))
        elif dest in regions:                   # counted under the row of its region
            for via, seen in ways.items():
                rest.setdefault(regions[dest], {}).setdefault(via, []).extend(seen)
    for reg, ways in rest.items():
        way = _best_way(ways, now)
        if way and way[3] >= N30_MIN:
            rows.append((reg, 'R', *way))
    rows.sort(key=lambda r: (-r[5], r[0]))
    limit = bbs_netx.ROW_MAX['routes']
    return rows[:limit], len(rows) > limit


def links_rows(candidates, is_infra, tell_ip: bool = False):
    """ candidates: dicts (call, ltype F/N/D, medium R/I/'', state '1'/'0'/'', ok_pct, age_d). is_infra(call) ->
        bool (rule I). -> (rows, trunc): [(call, ltype, medium, state, ok_pct, age_d)], one per call. """
    best = {}
    for c in candidates or ():
        call = _call(c.get('call'))
        ltype = str(c.get('ltype') or '').upper()
        if not call or ltype not in LTYPE_ORDER or not is_infra(call):
            continue
        medium = str(c.get('medium') or '').upper()
        medium = medium if medium == 'R' or (medium == 'I' and tell_ip) else ''
        state = str(c.get('state') if c.get('state') is not None else '')
        state = state if state in ('1', '0') else ''
        try:
            ok_pct = '' if c.get('ok_pct') is None else str(max(0, min(100, int(c.get('ok_pct')))))
            age = str(max(0, int(c.get('age_d') or 0)))
        except (TypeError, ValueError):
            continue
        row = (call, ltype, medium, state, ok_pct, age)
        old = best.get(call)
        if old is None or LTYPE_ORDER.index(ltype) < LTYPE_ORDER.index(old[1]):
            best[call] = row
    rows = sorted(best.values())
    limit = bbs_netx.ROW_MAX['links']
    return rows[:limit], len(rows) > limit


# ---------------------------------------------------------------- change (3.2.1)
def snapshot(kind: str, rows) -> dict:
    """ the change fields per row id (target / call) - what is kept per partner and kind next to the cursors """
    fields = CHANGE_FIELDS[kind]
    return {str(r[0]): [str(r[i]) for i in fields] for r in rows or ()}


def diff(kind: str, old: dict, rows):
    """ -> (changed rows, gone ids): new rows and rows whose change fields differ; ids of old rows not in rows """
    new = snapshot(kind, rows)
    old = old or {}
    changed = [r for r in rows or () if old.get(str(r[0])) != new[str(r[0])]]
    gone = sorted(k for k in old if k not in new)
    return changed, gone


def encode(kind: str, rows, gone=()) -> list:
    """ block rows [(key, value)] - r.<i>/l.<i> and, for a delta, rx.<i>/lx.<i> """
    prefix, gone_prefix = bbs_netx.ROW_PREFIX[kind], bbs_netx.GONE_PREFIX[kind]
    out = [(f'{prefix}.{n}', ','.join(str(v) for v in r)) for n, r in enumerate(rows or (), 1)]
    out += [(f'{gone_prefix}.{n}', str(g)) for n, g in enumerate(gone or (), 1)]
    return out


def plan(kind: str, rows, old: dict, base_seq):
    """ the change update of one kind (3.2.1): ('none', []) when nothing changed (also a change that went back);
        ('delta', block rows) on top of the whole run base_seq; ('whole', block rows) without a base or when the
        delta is bigger than half of a whole run. The caller adds delta=<seq36 of base_seq> for 'delta'. """
    changed, gone = diff(kind, old, rows)
    if not changed and not gone:
        return 'none', []
    whole = encode(kind, rows)
    if base_seq is None or old is None or 2 * (len(changed) + len(gone)) > len(whole):
        return 'whole', whole
    return 'delta', encode(kind, changed, gone)


class ChangeThrottle:
    """ one partner: a change waits a quiet time without a further change, then at most PER_DAY change updates per
        UTC day; an interval run due within 24 h goes first. State is plain data (to_dict / from_dict) so the caller
        keeps it next to the snapshots. """

    def __init__(self, quiet_min: int = QUIET_DEFAULT):
        low, high = QUIET_MIN
        try:
            quiet_min = int(quiet_min)
        except (TypeError, ValueError):
            quiet_min = QUIET_DEFAULT
        self.quiet = max(low, min(high, quiet_min)) * 60
        self.last_change = None             # epoch of the newest change seen
        self.sent_day = ''                  # UTC day of the last change update
        self.sent_n = 0

    @staticmethod
    def _day(now: float) -> str:
        return time.strftime('%Y-%m-%d', time.gmtime(now))

    def note_change(self, now: float):
        self.last_change = float(now)

    def state(self, now: float, interval_due=None) -> str:
        """ 'idle' (nothing waits), 'change_wait' (quiet time, daily cap or an interval run soon), 'due' """
        if self.last_change is None:
            return 'idle'
        if now - self.last_change < self.quiet:
            return 'change_wait'
        if self.sent_day == self._day(now) and self.sent_n >= PER_DAY:
            return 'change_wait'
        if interval_due is not None and interval_due - now <= INTERVAL_AHEAD:
            return 'change_wait'
        return 'due'

    def went_back(self):
        """ the compare before sending found nothing (a change that went back): the wait ends, nothing counted """
        self.last_change = None

    def sent(self, now: float):
        """ a change update went out: the wait ends, it counts for the UTC day """
        day = self._day(now)
        self.sent_n = self.sent_n + 1 if self.sent_day == day else 1
        self.sent_day = day
        self.last_change = None

    def whole_run_sent(self):
        """ the interval run carries every change: nothing waits any more (the daily count stays) """
        self.last_change = None

    def to_dict(self) -> dict:
        return dict(last_change=self.last_change, sent_day=self.sent_day, sent_n=self.sent_n)

    @classmethod
    def from_dict(cls, data, quiet_min: int = QUIET_DEFAULT, now: float = None):
        """ SECURITY>KOORDINATION-839 KANN 1: every field by its type; a last_change more than a day ahead is
            dropped (a broken state would hold a change back for ever) """
        obj = cls(quiet_min)
        data = data if isinstance(data, dict) else {}
        now = time.time() if now is None else float(now)
        last = data.get('last_change')
        last = float(last) if isinstance(last, (int, float)) and not isinstance(last, bool) else None
        obj.last_change = last if last is not None and last == last and last <= now + 86400 else None
        day = data.get('sent_day')
        obj.sent_day = day if isinstance(day, str) and len(day) == 10 else ''
        n = data.get('sent_n')
        obj.sent_n = n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 0
        return obj
