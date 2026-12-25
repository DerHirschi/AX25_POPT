"""
Positions of APRS stations into the User-DB (N161, user decision 25.12. via coordination: "immer").

Before R58 only the APRS monitor window wrote them (aprs_dec.format_aprs_msg, while the window was open), so
APRS-IS stations reached the DB only then. Now the core writes them for every received packet with a
position (RF and APRS-IS), in the APRS RX path (never in the Tk thread):

- only for valid AX.25 calls, and only into an existing entry (add_new=False, as the monitor did);
- objects and items are left out: their position is not the sender's;
- at most once per THROTTLE_S per call (the last offer counts, a lookup also for calls without an entry).

Receive side only: nothing here sends a packet. Tk-free.

    feed = UserDbPositionFeed(get_db)       get_db() -> USER_DB (or None)
    feed.offer(aprs_pack)                   True if an entry was written
"""
import math
import time

from fnc.ax25_fnc import validate_ax25Call
from fnc.loc_fnc import coordinates_to_locator

THROTTLE_S = 600.0          # N161: at most once per 10 min per call
CALLS_MAX = 50000           # calls remembered for the throttle; past it the older half is forgotten
_NO_POSITION = ('object', 'item')
_TYP_WX = 'APRS-WX'
_TYP_TELEMETRY = 'APRS-TELEMETRIE'


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


class UserDbPositionFeed:
    def __init__(self, get_db, clock=time.monotonic):
        self._get_db = get_db
        self._clock = clock
        self._last = {}             # call -> clock() of the last lookup

    def offer(self, pack) -> bool:
        if not isinstance(pack, dict) or pack.get('format') in _NO_POSITION:
            return False
        lat, lon = _num(pack.get('latitude')), _num(pack.get('longitude'))
        if lat is None or lon is None or not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return False
        call = str(pack.get('from') or '').strip().upper()
        if not call or not validate_ax25Call(call):
            return False
        now = self._clock()
        last = self._last.get(call)
        if last is not None and now - last < THROTTLE_S:
            return False
        self._remember(call, now)
        db = self._get_db()
        entry = db.get_entry(call, add_new=False) if db is not None else None
        if entry is None:
            return False
        entry.LOC = str(pack.get('locator') or '') or coordinates_to_locator(latitude=lat, longitude=lon)
        entry.Lat = lat
        entry.Lon = lon
        dist = _num(pack.get('distance'))
        if dist is not None and dist >= 0:
            entry.Distance = dist
        if not getattr(entry, 'TYP', ''):
            if pack.get('weather') or pack.get('format') == 'wx':
                entry.TYP = _TYP_WX
            elif pack.get('telemetry') or pack.get('format') == 'telemetry':
                entry.TYP = _TYP_TELEMETRY
        return True

    def _remember(self, call, now):
        if len(self._last) >= CALLS_MAX and call not in self._last:
            for old in sorted(self._last, key=self._last.get)[:CALLS_MAX // 2]:
                del self._last[old]
        self._last[call] = now
