"""APRS as supplier of the network inventory (R41 S4, DEV-UserDB/berichte/SKIZZE_MH_USERDB_GUI.md section 7, D0).

Interface agreed with DEV-UserDB (USERDB>APRS-1):
* AprsStation calls offer(aprs_pack) for every received packet (RF and APRS-IS), after locator and distance.
* The inventory pulls take('ARF') / take('AIS') -> [batch] (at most one batch per call) and own_calls();
  register_aprs (core/net_inventory/inventory.py, DEV-UserDB) switches sources on with set_sources().
* Without a source switched on, nothing is collected.
* APRS-IS is fed only with a limiting login filter (is_filter_limited), at most AIS_DAY_MAX new calls per UTC
  day and AIS_TICK_MAX sightings per take (catalog.py of DEV-UserDB).
* Station alarm (S2, DEV-Statistik): only APRS over radio calls the hook. APRS-IS never does, and there is
  no option for it (user decision F2).
Receive side only: nothing here sends a packet. Tk-free, thread-safe, never blocks for long.
"""
import math
import threading
import time
from collections import Counter

from cfg.logger_config import logger
from core.net_inventory import catalog as cat
from .aprs_constant import APRS_INET_PORT_ID
from .aprs_tracer_model import path_digis

SOURCES = ('ARF', 'AIS')
_WX_FORMATS = ('wx',)
_OBJ_FORMATS = ('object', 'item')
_MSG_FORMATS = ('message', 'bulletin', 'telemetry-message')
_DIST_FILTERS = ('r', 'f', 'm')         # the last number is a range in km
_LIMITING = ('b', 'p', 'o', 's', 'e')   # limiting by themselves


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def is_filter_limited(text) -> bool:
    """ True if the APRS-IS login filter limits the feed (USERDB>APRS-1 4a): at least one limiting part, and
        no range part (r/, f/, m/) over AIS_FILTER_MAX_KM. Exclusions (-x/...) and t/ (types, worldwide) do
        not limit. a/, d/, g/, q/, u/ count as not limiting (a box or a digi can still cover the world). """
    limited = False
    for part in str(text or '').split():
        if part.startswith('-'):
            continue
        kind, _, rest = part.partition('/')
        kind = kind.lower()
        if not rest:
            continue
        if kind in _DIST_FILTERS:
            km = _num(rest.split('/')[-1])
            if km is None or km < 0:
                continue                    # broken part: the server ignores it, so it limits nothing
            if km > cat.AIS_FILTER_MAX_KM:
                return False                # a wide range opens the whole feed (filters are a union)
            limited = True
        elif kind in _LIMITING:
            limited = True
    return limited


def _port(pack):
    port = pack.get('port_id')
    if port == APRS_INET_PORT_ID:
        return None
    try:
        return int(port)
    except (TypeError, ValueError):
        return None


def _how(pack):
    fmt = str(pack.get('format', '') or '')
    if fmt in _OBJ_FORMATS:
        return 'obj'
    if fmt in _MSG_FORMATS:
        return 'msg'
    if fmt == 'status':
        return 'status'
    if fmt in _WX_FORMATS or pack.get('weather'):
        return 'wx'
    if _num(pack.get('latitude')) is not None and _num(pack.get('longitude')) is not None:
        return 'pos'
    return None


def sight_of(pack: dict, ts: float, port) -> dict:
    """ One sighting of the sender (the inventory checks and drops what it does not take). Objects and items:
        only the sender with how 'obj', never the object's position or symbol (USERDB>APRS-1 2). """
    entry = {'call': str(pack.get('from', '') or '').upper(), 'ts': ts, 'port': cat.NO_PORT if port is None
             else port, 'frames': 1}
    raw = pack.get('raw')
    if isinstance(raw, (str, bytes)):
        entry['bytes'] = len(raw)
    how = _how(pack)
    if how:
        entry['how'] = how
    if how == 'obj':
        return entry
    if how == 'wx':
        entry['typ'] = 'APRS-WX'
    elif str(pack.get('symbol', '') or '') == '&':
        entry['typ'] = 'IGATE'          # no typ for ordinary stations: a NET/ROM node keeps NODE (rank)
    lat, lon = _num(pack.get('latitude')), _num(pack.get('longitude'))
    if lat is not None and lon is not None:
        entry['lat'], entry['lon'] = lat, lon
        speed = _num(pack.get('speed'))
        if _num(pack.get('course')) or (speed is not None and speed > 0):
            entry['mobile'] = True
    return entry


def links_of(pack: dict, ts: float, port: int) -> list:
    """ RF only: sender -> first used digi -> next used digi (H bit), kind 'aprs_path'. No aliases (WIDEn-N,
        TRACE ...), nothing after a q-construct. """
    chain = [str(pack.get('from', '') or '').upper()] + [d['call'].upper() for d in path_digis(pack.get('path'))]
    return [{'a': a, 'b': b, 'kind': 'aprs_path', 'ts': ts, 'port': port}
            for a, b in zip(chain, chain[1:]) if a and b and a != b]


class AprsInventoryFeed:
    def __init__(self, own_calls_fn=None, clock=time.time):
        self._own_fn = own_calls_fn
        self._clock = clock
        self._lock = threading.Lock()
        self._sources = frozenset()
        self._pending = {src: {'sights': [], 'links': []} for src in SOURCES}
        self._ais_filter_ok = False
        self._ais_day = None
        self._ais_day_calls = set()
        self._alarm_hook = None
        self.counts = Counter()
        self._ais_warned_day = None
        self._ais_day_max = None            # None: cat.AIS_DAY_MAX

    # ---- control (inventory, AprsStation)
    def set_sources(self, sources):
        """ {'ARF', 'AIS'} or part of it; empty: collect nothing and forget what is pending """
        sources = frozenset(s for s in (sources or ()) if s in SOURCES)
        with self._lock:
            self._sources = sources
            for src in SOURCES:
                if src not in sources:
                    self._pending[src] = {'sights': [], 'links': []}

    def set_ais_filter(self, text):
        """ the APRS-IS login filter in use; a not limiting filter stops the IS feed """
        ok = is_filter_limited(text)
        with self._lock:
            self._ais_filter_ok = ok
            if not ok:
                self._pending['AIS'] = {'sights': [], 'links': []}
        if not ok and 'AIS' in self._sources:
            logger.info("APRS inventory: APRS-IS not fed, the login filter does not limit the feed")

    def set_ais_day_max(self, n):
        """ new APRS-IS calls per UTC day (config net_inventory.ais_day_max), never above the hard limit
            cat.AIS_DAY_MAX of DEV-DB; a wrong value keeps the hard limit """
        try:
            n = None if isinstance(n, bool) else int(n)
        except (TypeError, ValueError):
            n = None
        if isinstance(n, int) and n < 1:
            n = 1
        self._ais_day_max = n

    def ais_day_max(self) -> int:
        n = self._ais_day_max
        return cat.AIS_DAY_MAX if n is None else min(n, cat.AIS_DAY_MAX)

    def set_alarm_hook(self, fn):
        """ S2 station alarm: fn(call, src, port, ts, km, direct), called for APRS over radio only """
        self._alarm_hook = fn if callable(fn) else None

    def own_calls(self) -> tuple:
        try:
            return tuple(self._own_fn()) if callable(self._own_fn) else ()
        except Exception as ex:     # config not readable: no own calls from APRS, the inventory knows the bases
            logger.debug(f"APRS inventory: own calls not readable: {ex!r}")
            return ()

    # ---- receive side
    def offer(self, pack: dict):
        """ one received packet (RF or APRS-IS) """
        if not isinstance(pack, dict) or not pack.get('from'):
            return
        port = _port(pack)
        src = 'AIS' if port is None else 'ARF'
        ts = self._clock()
        if src == 'ARF':
            self._alarm(pack, port, ts)
        if src not in self._sources:
            return
        try:
            sight = sight_of(pack, ts, port)
            links = links_of(pack, ts, port) if src == 'ARF' else []
        except Exception as ex:     # a strange packet must not break the receive path
            self.counts['broken'] += 1
            logger.debug(f"APRS inventory: packet not used: {ex!r}")
            return
        warn = None
        with self._lock:
            if src not in self._sources:
                return
            pend = self._pending[src]
            if src == 'AIS':
                warn = self._ais_admit(sight['call'], ts)
                if warn is not False:
                    pend = None
                elif len(pend['sights']) >= cat.AIS_TICK_MAX:
                    self.counts['ais_tick_full'] += 1
                    pend = None
            elif len(pend['sights']) >= cat.AIS_TICK_MAX:
                self.counts['arf_tick_full'] += 1
                pend = None
            if pend is not None:
                pend['sights'].append(sight)
                pend['links'].extend(links)
        if warn:
            logger.warning(f"APRS inventory: more than {self.ais_day_max()} APRS-IS calls today (UTC), the rest "
                           f"is only counted")

    def _ais_admit(self, call, ts):
        """ under self._lock. False: take it; None: dropped quietly; True: dropped, warn once a day """
        if not self._ais_filter_ok:
            self.counts['ais_no_filter'] += 1
            return None
        day = time.strftime('%Y-%m-%d', time.gmtime(ts))
        if day != self._ais_day:
            self._ais_day, self._ais_day_calls = day, set()
        if call in self._ais_day_calls:
            return False
        if len(self._ais_day_calls) >= self.ais_day_max():
            self.counts['ais_day_full'] += 1
            first = self._ais_warned_day != day
            self._ais_warned_day = day
            return True if first else None
        self._ais_day_calls.add(call)
        return False

    def _alarm(self, pack, port, ts):
        hook = self._alarm_hook
        if hook is None:
            return
        try:
            km = _num(pack.get('distance'))
            km = km if km is not None and km >= 0 else None      # -1: own or other locator unknown
            direct = not path_digis(pack.get('path'))
            hook(str(pack.get('from', '')).upper(), 'ARF', port, ts, km, direct)
        except Exception as ex:     # the alarm must never break the receive path
            self.counts['alarm_error'] += 1
            logger.debug(f"APRS inventory: station alarm failed: {ex!r}")

    # ---- inventory side
    def take(self, src: str) -> list:
        """ [dict(src, sights, links)] or [] """
        if src not in SOURCES:
            return []
        with self._lock:
            pend = self._pending[src]
            if not pend['sights'] and not pend['links']:
                return []
            self._pending[src] = {'sights': [], 'links': []}
        return [dict(src=src, sights=pend['sights'], links=pend['links'])]

    def summary(self) -> dict:
        with self._lock:
            return dict(sources=sorted(self._sources), ais_filter_ok=self._ais_filter_ok,
                        ais_day_calls=len(self._ais_day_calls), counts=dict(self.counts),
                        pending={s: len(p['sights']) for s, p in self._pending.items()})
