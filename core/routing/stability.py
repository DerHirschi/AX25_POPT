"""
Routing stability, stages A and B (PRIO 96, doc/protokolle/ROUTING_STABILITAET.md).

Stage A (observe): counters per neighbour (call, port id) and clock hour - tnn64 (P1, L3RTT numbers outside
0..2^31-1), p3/p4 (nearly impossible INP transport times), p5 (jump), out_refused (B), flood (B). Counting never
acts (principle 3); an error inside a counter loses the count, never a frame (principle 4).
Stage B (hard checks, on unless mode 'off'):
  - output check of every entry just before it is encoded (out_check): an entry that fails is not sent, counted
    out_refused at the receiving neighbour, one ERROR per (neighbour, destination, rule) and clock hour; an
    exception inside the check counts as a failure (fail closed for what we send);
  - table flood per neighbour (P8): at most new_dest_max new destinations per neighbour and clock hour; updates
    of known ways and unreachable reports always pass (a loss acts at once, principle 2).
Only node calls, aliases and port numbers are kept - no user call, no address, no text.

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.routing.config import getNew_stability_cfg, normalize_stability_cfg
from core.routing.constants import HORIZON

INT31 = 2147483647              # P1: a number outside 0..2^31-1 is the trace of a negative 32-bit value
UNKNOWN_HOPS = (10, 11)         # P4: the usual 'unknown' hop counts (finding LB5) never count
COUNT_KEYS = ('tnn64', 'p3', 'p4', 'p5', 'out_refused', 'flood')
NBR_MAX = 2000                  # neighbours with counters kept (more: the oldest hour is dropped first)
ERR_KEYS_MAX = 5000             # (neighbour, destination, rule) keys of the ERROR line per hour
FLIPS_TOP = 50                  # hour record: destinations with the most changes of the best way
ALIAS_BAD = set(':') | {chr(c) for c in range(32)} | {chr(127)}


def hour_of(now: float = None) -> int:
    return int((time.time() if now is None else now) // 3600)


def _sendable_call(call) -> bool:
    """ the AX.25 rule for our own frames (CORE-114): 1-6 characters, SSID 0-15 """
    from ax25.ax25_l2.ax25dec_enc import Call
    from fnc.ax25_fnc import call_tuple_fm_call_str
    if not isinstance(call, str) or not call:
        return False
    c = Call()
    c.call, c.ssid = call_tuple_fm_call_str(call)
    return isinstance(c.call, str) and c.validate(sending=True)


def out_check(proto: str, dest, alias, value, hops, to_call: str, max_lt: int, ssid_range=None) -> str:
    """ stage B §4.1: '' when the entry may be sent, else the rule it breaks.
    proto 'nodes' (value: quality 0..255), 'inp' (value: TT 0..HORIZON, hops 0..max_lt) or 'flex' (value: time
    0..HORIZON). An exception here means: not sent (the caller catches it). """
    if proto == 'nodes':
        if type(value) is not int or not 0 <= value <= 255:
            return 'quality'
    else:
        if type(value) is not int or not 0 <= value <= HORIZON:
            return 'time'
        if proto == 'inp' and (type(hops) is not int or not 0 <= hops <= int(max_lt)):
            return 'hops'
    if ssid_range is not None:
        low, high = ssid_range
        if type(low) is not int or type(high) is not int or not 0 <= low <= high <= 15:
            return 'ssid_range'
    if not _sendable_call(dest):
        return 'call'
    if alias is not None:
        if not isinstance(alias, str) or len(alias) > 6 or any(ch in ALIAS_BAD for ch in alias):
            return 'alias'
    if str(dest).upper() == str(to_call).upper():
        return 'to_neighbour'
    return ''


class Stability:
    """ one per routing engine (engine.stability); worker thread, a lock for the snapshot readers """

    def __init__(self, clock=None):
        self._clock = clock or (lambda: time.time())       # looked up at each call (tests patch time.time)
        self._lock = threading.Lock()
        self.cfg = getNew_stability_cfg()
        self._counts = {}           # (call, port_id) -> {key: n} of the current hour
        self._hour = None           # clock hour of _counts
        self._flood = {}            # (call, port_id) -> [hour, new destinations taken, warned]
        self._err = {}              # (neighbour, rule) -> [clock hour of its last line, refusals since]
        self._err_full_hour = None  # clock hour in which the note 'further refusals not logged' was written
        self._flips = {}            # destination -> changes of the best way in the current hour
        self.last_hour = {}         # the record of the last finished hour (history.py takes it)

    # ---- settings ----------------------------------------------------------------------------------------------
    def configure(self, cfg):
        self.cfg = normalize_stability_cfg(cfg)

    @property
    def on(self) -> bool:
        return self.cfg['mode'] != 'off'

    # ---- counters (stage A) ------------------------------------------------------------------------------------
    @staticmethod
    def _key(peer) -> tuple:
        return str(peer.call), int(getattr(peer, 'port_id', 0) or 0)

    def _roll(self, now=None):
        """ under _lock: a new clock hour starts a new record, the last one is kept for the hour record """
        hour = hour_of(self._clock() if now is None else now)
        if self._hour != hour:
            if self._hour is not None:
                self.last_hour = self._record()
            self._hour, self._counts, self._flips = hour, {}, {}
            # pairs with refusals not yet reported stay for their next line ("N more"); the rest is dropped
            self._err = {k: v for k, v in self._err.items() if v[1]}
        return hour

    def _add(self, peer, key: str, n: int = 1):
        try:
            with self._lock:
                self._roll()
                k = self._key(peer)
                row = self._counts.get(k)
                if row is None:
                    if len(self._counts) >= NBR_MAX:
                        return
                    row = self._counts[k] = {}
                row[key] = row.get(key, 0) + n
        except Exception as ex:     # principle 4: a count is lost, never a frame
            log_throttled(logger, logging.WARNING, ('stab_count', key), f'Routing stability: count {key} lost: {ex!r}')

    def count(self, call: str, port_id: int, key: str) -> int:
        with self._lock:
            self._roll()
            return int(self._counts.get((str(call), int(port_id)), {}).get(key, 0))

    def counts(self) -> dict:
        """ {'CALL|port': {key: n}} of the current hour (only neighbours with a count) """
        with self._lock:
            self._roll()
            return {f'{c}|{p}': dict(row) for (c, p), row in self._counts.items() if any(row.values())}

    def _record(self) -> dict:
        """ under _lock: the hour record (spec §3.1) """
        top = sorted(self._flips.items(), key=lambda kv: (-kv[1], kv[0]))
        flips = dict(top[:FLIPS_TOP])
        rest = sum(n for _c, n in top[FLIPS_TOP:])
        if rest:
            flips['...rest'] = rest
        nbr = {f'{c}|{p}': {k: int(row.get(k, 0)) for k in COUNT_KEYS}
               for (c, p), row in self._counts.items() if any(row.values())}
        return {'nbr': nbr, 'flips': flips, 'mode': self.cfg['mode'], 'hour': self._hour}

    def record_for(self, hour: int) -> dict:
        """ the record of that clock hour: the running one, or the one just finished; {} when off or empty """
        if not self.on:
            return {}
        with self._lock:
            self._roll()
            rec = self._record() if self._hour == hour else dict(self.last_hour)
        if rec.get('hour') != hour:
            return {}
        rec.pop('hour', None)
        return rec if rec['nbr'] or rec['flips'] else {}

    def hour_record(self) -> dict:
        """ the record of the current hour so far (history.py writes it with the hour) """
        with self._lock:
            self._roll()
            return self._record()

    # P1
    def rx_l3rtt(self, peer, rtt: dict):
        if not self.on:
            return
        try:
            values = [rtt.get(k) for k in ('tic10', 'srtt', 'rtt', 'maxtime')]
            if any(type(v) is int and not 0 <= v <= INT31 for v in values):
                self._add(peer, 'tnn64')
        except Exception:           # noqa: BLE001  principle 4
            pass

    # P3 / P4 (raw values of the RIP, before our own handling)
    def rx_rip(self, peer, dest: str, hops: int, ttime: int, max_lt: int):
        if not self.on:
            return
        try:
            if ttime >= HORIZON or hops > max_lt:
                return              # an unreachable report (LB6)
            if ttime == 1 and (dest != peer.call or hops >= 2):
                self._add(peer, 'p3')
            elif 2 <= hops < 10 and ttime < hops * self.cfg['min_hop_tt']:
                self._add(peer, 'p4')
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            pass

    # P5: a report updating an existing way over the same neighbour (old and new as stored in routing_db)
    def rx_update(self, peer, old: int, new: int):
        if not self.on:
            return
        try:
            if old and new and old < HORIZON and new < HORIZON and new * self.cfg['jump_factor'] < old:
                self._add(peer, 'p5')
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            pass

    def best_changed(self, dest: str):
        """ BestTracker: the neighbour of the best way to dest changed (from or to 'no way' too) """
        if not self.on:
            return
        try:
            with self._lock:
                self._roll()
                if dest in self._flips or len(self._flips) < 20000:
                    self._flips[dest] = self._flips.get(dest, 0) + 1
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            pass

    # ---- stage B §4.2: flood per neighbour (P8) ---------------------------------------------------------------
    def allow_new(self, peer, dest: str) -> bool:
        """ a new destination (no way over this neighbour yet) from peer: False beyond new_dest_max this hour """
        if not self.on:
            return True
        try:
            with self._lock:
                hour = self._roll()
                k = self._key(peer)
                state = self._flood.get(k)
                if state is None or state[0] != hour:
                    if len(self._flood) >= NBR_MAX:
                        self._flood = {kk: v for kk, v in self._flood.items() if v[0] == hour}
                    state = self._flood[k] = [hour, 0, False]
                if state[1] < self.cfg['new_dest_max']:
                    state[1] += 1
                    return True
                warn = not state[2]
                state[2] = True
        except Exception as ex:     # counting fails open (principle 4), but never silently (Security KANN, CORE-56)
            log_throttled(logger, logging.WARNING, ('stab_flood_err',),
                          f'Routing stability: flood limit not checked, destination taken: {ex!r}')
            return True
        self._add(peer, 'flood')
        if warn:
            logger.warning(f"Routing stability: {peer.call} port {self._key(peer)[1]} reached "
                           f"{self.cfg['new_dest_max']} new destinations this hour, further new ones dropped "
                           f"until the next hour (updates and losses still taken)")
        return False

    # ---- stage B §4.1: output check ---------------------------------------------------------------------------
    def out_ok(self, to_peer, proto: str, dest, alias, value, hops=0, max_lt=30, ssid_range=None) -> bool:
        """ True: the entry may be sent. False: refused, counted, logged once per hour (fail closed) """
        if not self.on:
            return True
        try:
            rule = out_check(proto, dest, alias, value, hops, str(to_peer.call), max_lt, ssid_range)
        except Exception as ex:     # principle 4: a broken check never sends the entry unchecked
            rule = f'check failed {type(ex).__name__}'
        if not rule:
            return True
        self._add(to_peer, 'out_refused')
        bug = rule.startswith('check failed')
        first = full_note = False      # Security KANN (CORE-57): bound even when _roll() raises
        more = 0
        try:
            with self._lock:
                hour = self._roll()
                # 4.1 (CORE-56 b): one line per (receiving neighbour, rule) and hour; the next line of the pair
                # carries the count of further refusals since its last line
                key = (str(to_peer.call), rule)
                entry = self._err.get(key)
                if entry is not None and entry[0] == hour:
                    entry[1] += 1
                elif entry is not None or len(self._err) < ERR_KEYS_MAX:
                    first = True
                    more = entry[1] if entry is not None else 0
                    self._err[key] = [hour, 0]
                elif self._err_full_hour != hour:
                    # Security SOLL (CORE-56): the table is full - one note per hour, refusals only counted
                    full_note = True
                    self._err_full_hour = hour
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            first = True
        if full_note:
            logger.warning(f"Routing stability: more than {ERR_KEYS_MAX} kinds of refused entries this hour, "
                           f"further refusals only counted (out_refused)")
        if first:
            tail = f' (and {more} more before)' if more else ''
            if bug:
                logger.error(f"Routing stability: entry {str(dest)[:12]!r} not sent to {to_peer.call} ({proto}): "
                             f"{rule} - a bug of ours, not of the network{tail}")
            else:
                logger.warning(f"Routing stability: entry {str(dest)[:12]!r} not sent to {to_peer.call} ({proto}): "
                               f"rule {rule}, foreign data{tail}")
        return False


def of_engine(engine) -> Stability:
    """ the engine's routing stability; a stand-in engine without one gets a default instance """
    stab = getattr(engine, 'stability', None)
    if stab is None:
        stab = Stability()
        try:
            engine.stability = stab
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            pass
    return stab


def rx_report(engine, peer, dest: str, quality: int) -> bool:
    """ a received report of dest over peer (NODES, INP, FlexNet; quality as routing_db stores it): P5 counted,
    P8 decided. False: drop this new destination. Fails open (principle 4). """
    try:
        stab = of_engine(engine)
        entry = peer.routes.get(dest)
        old = int(entry.quality) if entry is not None and entry.quality else 0
        quality = int(quality)
        if old:
            stab.rx_update(peer, old, quality)
            return True
        if not quality or quality >= HORIZON:
            return True             # an unreachable report always passes (principle 2)
        return stab.allow_new(peer, dest)
    except Exception:               # noqa: BLE001  stability: counting never acts, send checks fail closed
        return True
