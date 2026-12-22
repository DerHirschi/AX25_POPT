"""
    PoPT - station alarm (successor of the DX alarm; R41 S2, DEV-UserDB/berichte/SKIZZE_MH_USERDB_GUI.md
    version 4, sections 3 and 3a, user decisions F1/F2/F6/Q9).

    One decision per heard frame, per BASE call (all SSIDs one station) over every source, without any DB or
    file access (tasker thread, receive path):
      list     white list hit (alarms even if no other reason applies and on ports whose alarm is off)
      new      no SSID of the base call in the MH (all ports) and no heard day in the day mask
      back     not heard for at least N days; the time PoPT was off before this start does not count (as
               the DX alarm did: StationAlarm.set_downtime)
      rare     heard on at most K of the last W running days (this frame not counted); only once W running
               days are recorded (run-in), so an update does not make every call 'rare'
      dx       distance known for the first time and >= X km, only direct if set
      unknown  entry without any data and never connected (the caller tells, off by default)
    Never: own calls, black list hits (the more specific pattern wins, a tie goes to the black list;
    core/call_pattern of DEV-UserDB), APRS-IS (user decision F2). Limits: at most one alarm per base call within
    per_call_h hours, flood brake flood_h alarms per hour (more are counted and reported once, 'more').

    Day masks count in UTC days (like net_seen_day): {base: [day0, mask, last_ts]} - bit i = heard on day0 - i,
    WINDOW days kept; a second mask holds the days PoPT ran. Both are saved by the MH (to_state/from_state).

    Source free: decide(call, source, port_id, ts, km, direct, known, dist_known_before, unknown, port_on).
    The MH (process_frame) and the APRS-RF hook of DEV-APRS call it. Core module: no Tk, Python >= 3.8.
"""
import time
from dataclasses import dataclass, field
from typing import Optional

try:
    from core.call_pattern import CallPatterns, list_verdict
except ImportError:                 # older trees without the shared pattern function: no lists
    CallPatterns = None
    list_verdict = None

WINDOW = 64                         # days kept per mask (a threshold of 30 running days fits with off days)
DAY = 86400
REASONS = ('list', 'new', 'back', 'rare', 'dx', 'unknown')
NEVER_SOURCES = ('aprs_is',)        # F2: APRS-IS never alarms and has no option
DEFAULTS = {
    'new': True,
    'back_days': 30,                # 0 = off
    'rare': True,
    'rare_days': 2,                 # at most this many heard days ...
    'rare_window': 30,              # ... of the last running days
    'dx_km': 150,                   # 0 = off
    'dx_direct_only': True,
    'unknown': False,
    'white': [],
    'black': [],
    'per_call_h': 6,
    'flood_h': 20,
}


def utc_day(ts: float) -> int:
    return int(float(ts) // DAY)


def mark(rec, day: int):
    """ rec [day0, mask, ...]: set the bit of day (shifts the mask when day is newer than day0) """
    day0, mask = rec[0], rec[1]
    if day > day0:
        shift = day - day0
        mask = (mask << shift) & ((1 << WINDOW) - 1) if shift < WINDOW else 0
        day0 = day
    offset = day0 - day
    if 0 <= offset < WINDOW:
        mask |= 1 << offset
    rec[0], rec[1] = day0, mask


def days_set(rec, first: int, last: int) -> int:
    """ number of days first <= d <= last with the bit set """
    if not rec:
        return 0
    day0, mask = rec[0], rec[1]
    count = 0
    for day in range(max(first, day0 - WINDOW + 1), min(last, day0) + 1):
        if mask >> (day0 - day) & 1:
            count += 1
    return count


def last_days(rec, before: int, n: int) -> list:
    """ the last n days < before with the bit set, newest first (within the window) """
    out = []
    if not rec:
        return out
    day0, mask = rec[0], rec[1]
    for day in range(min(before - 1, day0), day0 - WINDOW, -1):
        if mask >> (day0 - day) & 1:
            out.append(day)
            if len(out) >= n:
                break
    return out


@dataclass
class Decision:
    reason: str                     # one of REASONS, or 'more' (flood brake summary)
    call: str
    base: str
    source: str = ''
    port_id: Optional[int] = None
    ts: float = 0.0
    km: Optional[float] = None
    days: int = 0                   # back: running days not heard; rare: heard days in the window
    pattern: str = ''               # list: the white list pattern
    more: int = 0                   # 'more': alarms held back by the flood brake
    extra: dict = field(default_factory=dict)


EVENT_NAME = 'station_alarm'
EVENT_FIELDS = ('event', 'ts', 'call', 'base', 'reason', 'port', 'source', 'km', 'bearing', 'locator', 'path',
                'days', 'pattern', 'more')


def station_alarm_event(call='', reason='', port=None, source='', km=None, bearing=None, locator='', path=(),
                        days=0, pattern='', more=0, ts=None) -> dict:
    """ the fixed event of one station alarm (doc/specs/station_alarm.txt section 5): always every key of
    EVENT_FIELDS, plain types only (str, int, float, None, list of str) """
    try:
        km = float(km) if km is not None and float(km) > 0 else None
    except (TypeError, ValueError):
        km = None
    try:
        bearing = float(bearing) % 360.0 if bearing is not None else None
    except (TypeError, ValueError):
        bearing = None
    return {
        'event': EVENT_NAME,
        'ts': float(time.time() if ts is None else ts),
        'call': str(call or '').upper(),
        'base': base_of(call),
        'reason': str(reason or ''),
        'port': int(port) if isinstance(port, int) and port >= 0 else None,
        'source': str(source or ''),
        'km': km,
        'bearing': bearing,
        'locator': str(locator or ''),
        'path': [str(p) for p in (path or ())],
        'days': int(days or 0),
        'pattern': str(pattern or ''),
        'more': int(more or 0),
    }


def base_of(call: str) -> str:
    return str(call or '').split('-')[0].strip().upper()


def _int(value, default, low=0, high=10 ** 6):
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return default


class StationAlarm:
    def __init__(self, cfg=None, own_bases=lambda: frozenset(), clock=time.time):
        self._own = own_bases
        self._clock = clock
        self.days = {}              # base -> [day0, mask, last heard ts]
        self.run = None             # [day0, mask]: days PoPT ran
        self._session_start = 0.0   # time of this start and the off time before it (set_downtime)
        self._downtime = 0.0
        self._last_alarm = {}       # base -> ts of its last alarm
        self._hour = (0, 0, 0)      # (hour start, alarms, held back)
        self._pending_more = None   # (hour start, n) to report once
        self._verdicts = {}         # call -> (verdict, pattern)
        self.cfg = {}
        self.white = self.black = None
        self.invalid = []           # list entries refused by call_pattern
        self.configure(cfg)

    # ---------------------------------------------------------------- settings
    def configure(self, cfg):
        """ settings (all keys optional, DEFAULTS); clears the list cache """
        raw = dict(DEFAULTS)
        raw.update({k: v for k, v in (cfg or {}).items() if k in DEFAULTS})
        c = {
            'new': bool(raw['new']), 'rare': bool(raw['rare']), 'unknown': bool(raw['unknown']),
            'dx_direct_only': bool(raw['dx_direct_only']),
            'back_days': _int(raw['back_days'], DEFAULTS['back_days'], 0, 3650),
            'rare_days': _int(raw['rare_days'], DEFAULTS['rare_days'], 0, 30),
            'rare_window': _int(raw['rare_window'], DEFAULTS['rare_window'], 7, WINDOW - 2),
            'dx_km': _int(raw['dx_km'], DEFAULTS['dx_km'], 0, 20000),
            'per_call_h': _int(raw['per_call_h'], DEFAULTS['per_call_h'], 0, 168),
            'flood_h': _int(raw['flood_h'], DEFAULTS['flood_h'], 1, 1000),
        }
        self.cfg = c
        self.invalid = []
        self.white = self.black = None
        if CallPatterns is not None:
            for name in ('white', 'black'):
                pats = CallPatterns([str(p) for p in (raw[name] or []) if isinstance(p, str)])
                self.invalid += list(getattr(pats, 'invalid', []) or [])
                setattr(self, name, pats if len(pats) else None)
        self._verdicts = {}

    def list_verdict(self, call: str):
        """ ('white'|'black'|None, pattern) - cached per call, cleared by configure() """
        hit = self._verdicts.get(call)
        if hit is None:
            hit = (None, None)
            if list_verdict is not None and (self.white or self.black):
                hit = list_verdict(call, self.white, self.black)
            if len(self._verdicts) > 20000:
                self._verdicts.clear()
            self._verdicts[call] = hit
        return hit

    # ---------------------------------------------------------------- days
    def note_running(self, ts: float = None):
        """ today is a running day (called on every decide and by the MH tick) """
        day = utc_day(self._clock() if ts is None else ts)
        if self.run is None:
            self.run = [day, 0]
        mark(self.run, day)

    def heard(self, base: str, ts: float):
        rec = self.days.get(base)
        day = utc_day(ts)
        if rec is None:
            rec = self.days[base] = [day, 0, float(ts)]
        mark(rec, day)
        rec[2] = max(float(rec[2] or 0.0), float(ts))

    def running_days(self, first: int, last: int) -> int:
        return days_set(self.run, first, last)

    def set_downtime(self, session_start: float, downtime_s: float):
        """ PoPT was off for downtime_s seconds before session_start: not counted as 'not heard' """
        self._session_start, self._downtime = float(session_start or 0.0), max(0.0, float(downtime_s or 0.0))

    def gap_days(self, last_ts, ts: float) -> int:
        """ whole days between last_ts and ts without the off time before this start """
        if not last_ts:
            return 0
        gap = float(ts) - float(last_ts)
        if self._downtime and float(last_ts) < self._session_start:
            gap -= self._downtime
        return max(0, int(gap // DAY))

    def _rare(self, rec, today: int):
        """ (is rare, heard days) - None while fewer than rare_window running days are recorded """
        window = self.cfg['rare_window']
        run_days = last_days(self.run, today, window)
        if len(run_days) < window:
            return None                             # run-in
        first = run_days[-1]
        heard = days_set(rec, first, today - 1) if rec else 0
        return heard <= self.cfg['rare_days'], heard

    # ---------------------------------------------------------------- decision
    def decide(self, call: str, source: str = 'ax25', port_id=None, ts: float = None, km=None,
               direct: bool = True, known: bool = False, dist_known_before: bool = False,
               unknown: bool = False, port_on: bool = True, last_seen: float = None) -> Optional[Decision]:
        """ one heard frame: the alarm (Decision) or None; always records the heard day.
        known: an SSID of the base call is in the MH (any port) before this frame;
        dist_known_before: a distance of the station was known before; unknown: caller's 'unknown' test;
        port_on: the alarm is switched on for this port (white list hits alarm anyway);
        last_seen: the caller's last reception of the station (ts), used if it is newer than the day mask's. """
        ts = self._clock() if ts is None else float(ts)
        if source in NEVER_SOURCES:
            return None
        base = base_of(call)
        if not base:
            return None
        self.note_running(ts)
        today = utc_day(ts)
        rec = self.days.get(base)
        try:
            if base in (self._own() or ()):
                return None
            verdict, pattern = self.list_verdict(str(call).upper())
            if verdict == 'black':
                return None
            if not port_on and verdict != 'white':
                return None
            last = max(float(rec[2] or 0.0) if rec else 0.0, float(last_seen or 0.0)) or None
            dec = self._reason(call, base, source, port_id, ts, km, direct, known, dist_known_before, unknown,
                               rec, today, last)
            if dec is None and verdict == 'white':
                dec = Decision('list', call, base, source, port_id, ts, km, pattern=pattern or '')
            if dec is None:
                return None
            if verdict == 'white':
                dec.pattern = pattern or ''
            return self._limit(dec)
        finally:
            self.heard(base, ts)

    def _reason(self, call, base, source, port_id, ts, km, direct, known, dist_known_before, unknown, rec,
                today, last):
        c = self.cfg
        if c['new'] and not known and rec is None:
            return Decision('new', call, base, source, port_id, ts, km)
        if c['back_days'] and last is not None:
            gap = self.gap_days(last, ts)
            if gap >= c['back_days']:
                return Decision('back', call, base, source, port_id, ts, km, days=gap)
        if c['rare'] and (rec is not None or known):
            rare = self._rare(rec, today)
            if rare is not None and rare[0] and not (rec and utc_day(rec[2] or 0) == today):
                return Decision('rare', call, base, source, port_id, ts, km, days=rare[1])
        if (c['dx_km'] and not dist_known_before and km is not None and km > 0 and km >= c['dx_km']
                and (direct or not c['dx_direct_only'])):
            return Decision('dx', call, base, source, port_id, ts, km)
        if c['unknown'] and unknown:
            return Decision('unknown', call, base, source, port_id, ts, km)
        return None

    def _limit(self, dec: Decision) -> Optional[Decision]:
        """ per call at most one alarm in per_call_h hours; at most flood_h alarms per hour """
        per = self.cfg['per_call_h'] * 3600.0
        last = self._last_alarm.get(dec.base)
        if per and last is not None and dec.ts - last < per:
            return None
        hour = dec.ts - dec.ts % 3600.0
        start, n, held = self._hour
        if hour != start:
            if held:
                self._pending_more = (start, held)
            start, n, held = hour, 0, 0
        if n >= self.cfg['flood_h']:
            self._hour = (start, n, held + 1)
            self._last_alarm[dec.base] = dec.ts     # held back counts as alarmed: no repeat right after
            return None
        self._hour = (start, n + 1, held)
        self._last_alarm[dec.base] = dec.ts
        if len(self._last_alarm) > 50000:
            cut = dec.ts - max(per, 3600.0)
            self._last_alarm = {b: t for b, t in self._last_alarm.items() if t >= cut}
        return dec

    def take_more(self, ts: float = None) -> Optional[Decision]:
        """ the flood brake summary of a past hour, once ('+n more'); None if nothing was held back """
        ts = self._clock() if ts is None else float(ts)
        start, n, held = self._hour
        if held and ts - start >= 3600.0:
            self._pending_more = (start, held)
            self._hour = (start, n, 0)
        if self._pending_more is None:
            return None
        start, held = self._pending_more
        self._pending_more = None
        return Decision('more', '', '', ts=start, more=held)

    # ---------------------------------------------------------------- state (saved by the MH)
    def to_state(self) -> dict:
        return {'v': 1, 'run': list(self.run) if self.run else None,
                'days': {b: list(r) for b, r in self.days.items()}}

    def from_state(self, state) -> bool:
        """ load saved masks; False (nothing changed) for unreadable data """
        if not isinstance(state, dict) or state.get('v') != 1:
            return False
        days = {}
        for base, rec in (state.get('days') or {}).items():
            if isinstance(rec, (list, tuple)) and len(rec) == 3:
                try:
                    days[str(base)] = [int(rec[0]), int(rec[1]) & ((1 << WINDOW) - 1), float(rec[2] or 0.0)]
                except (TypeError, ValueError):
                    continue
        run = state.get('run')
        try:
            run = [int(run[0]), int(run[1]) & ((1 << WINDOW) - 1)] if run else None
        except (TypeError, ValueError, IndexError):
            run = None
        self.days, self.run = days, run
        return True

    def seed(self, heard):
        """ first start without saved masks: heard = [(base, last heard ts)] from the MH. Only the day each
        station was last heard is known; running days start today (run-in for 'rare'). """
        for base, ts in heard:
            if base and ts:
                rec = self.days.get(base)
                if rec is None or (rec[2] or 0) < ts:
                    self.heard(base, ts)

    def trim(self, now: float = None):
        """ drop stations not heard within the window (their 'back' then counts calendar days of the
        stored last time - the MH keeps last_seen) """
        today = utc_day(self._clock() if now is None else now)
        old = [b for b, r in self.days.items() if r[0] < today - WINDOW * 4]
        for base in old:
            del self.days[base]
        return len(old)
