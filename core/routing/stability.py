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
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.routing.config import getNew_stability_cfg, normalize_stability_cfg
from core.routing.constants import HORIZON, LOCAL, MEASURED_LOCAL

INT31 = 2147483647              # P1: a number outside 0..2^31-1 is the trace of a negative 32-bit value
UNKNOWN_HOPS = (10, 11)         # P4: the usual 'unknown' hop counts (finding LB5) never count
COUNT_KEYS = ('tnn64', 'p3', 'p4', 'p5', 'out_refused', 'flood', 'hold_unreach', 'hold_s')
SUSPECT_KEYS = ('tnn64', 'p3', 'p4', 'p5')     # stage D: the counts that demote a neighbour (§7.1)
CHANGE_BY_S = 30                # a noted writer counts only for a configure this soon after (CORE-60)
STATE_MAX = 20000               # stage C/D: destinations / (neighbour, destination) pairs with state
NBR_MAX = 2000                  # neighbours with counters kept (more: the oldest hour is dropped first)
ERR_KEYS_MAX = 5000             # (neighbour, destination, rule) keys of the ERROR line per hour
FLIPS_TOP = 50                  # hour record: destinations with the most changes of the best way
ALIAS_BAD = set(':') | {chr(c) for c in range(32)} | {chr(127)}
QUARANTINE_FACTOR = HORIZON     # audit B15 (M5 stage 3): a way over it counts only without another way (HORIZON-1)
PN_WAIT_MAX = 50                # B15 7.6: sysop PNs waiting for the routing minute task
PN_DAY_S = 86400                # at most one PN per neighbour call in this time (sketch F5)
PN_CALL = re.compile(r'[A-Z0-9](?:[A-Z0-9-]{0,7}[A-Z0-9])?')     # CORE>PRP-22: only [A-Z0-9-], at most 9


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
    """ one per routing engine (engine.stability); worker thread, a lock for the snapshot readers.
    Lock order (Security KANN, CORE-58): db.lock -> self._lock. Under self._lock never take db.lock. """

    def __init__(self, clock=None):
        self._clock = clock or (lambda: time.time())       # looked up at each call (tests patch time.time)
        self._lock = threading.RLock()
        self.cfg = getNew_stability_cfg()
        self._configured = False    # the first configure (start) is no change (9.4 audit)
        self._change_by = None      # (who, normalized cfg) announced by the writer (9.4: who in the audit)
        self._counts = {}           # (call, port_id) -> {key: n} of the current hour
        self._hour = None           # clock hour of _counts
        self._flood = {}            # (call, port_id) -> [hour, new destinations taken, warned]
        self._err = {}              # (neighbour, rule) -> [clock hour of its last line, refusals since]
        self._err_full_hour = None  # clock hour in which the note 'further refusals not logged' was written
        self._flips = {}            # destination -> changes of the best way in the current hour
        self.last_hour = {}         # the record of the last finished hour (history.py takes it)
        self._cd_clear()

    def _cd_clear(self):
        """ stage C/D state (memory only, §6/§7) """
        self._cur = {}              # destination -> {options: call of the best neighbour chosen last} (6.1)
        self._hold = {}             # destination -> echo hold-down after the loss of its best way (6.2)
        self._impr = {}             # (call, port_id, destination) -> time of the last improvement taken (6.3)
        self._demoted = {}          # (call, port_id) -> last time its suspect counts reached demote_hits (7.1)
        self._dem_h = set()         # (call, port_id) demoted at some time in the current clock hour (9.3)
        self._quar = {}             # (call, port_id) -> last time its suspect counts reached quarantine_hits (B15)
        self._quar_warned = set()   # (call, port_id) with the WARNING of the current clock hour (CORE>PRP-20 KANN)
        self._pn_wait = []          # B15 7.6: sysop PN events for take_pn (the routing minute task)
        self._pn_day = {}           # neighbour call -> time of its last PN event (in memory: a restart starts anew)

    # ---- settings ----------------------------------------------------------------------------------------------
    def configure(self, cfg):
        prev = self.cfg
        old = prev.get('mode')
        new = normalize_stability_cfg(cfg)
        with self._lock:
            self.cfg = new
            if new['mode'] != old:
                self._cd_clear()    # 'active' starts fresh; observe keeps only the counters of 6.2
            elif not new['quarantine'] and self._quar:
                self._quar.clear()  # B15: the switch off ends every automatic quarantine at once
            if not new['sysop_pn']:
                self._pn_wait = []  # B15 7.6: switched off - nothing waiting goes out any more
            first = not self._configured
            self._configured = True
            pending, self._change_by = self._change_by, None
        if not first:
            fresh = pending is not None and 0 <= time.time() - pending[2] <= CHANGE_BY_S
            by = pending[0] if fresh and pending[1] == new else 'system'
            _audit_changes(prev, new, by)

    def change_by(self, who: str, stab_cfg):
        """ 9.4: the writer of routing.stability (UI command: its user or 'local'); the next configure with this
        value names it in the audit. Without it: 'system' (internal or automatic) """
        try:
            with self._lock:
                self._change_by = (str(who or 'system')[:40], normalize_stability_cfg(stab_cfg), time.time())
        except Exception as ex:     # principle 4: the audit entry then says 'system'
            log_throttled(logger, logging.WARNING, ('stab_by',), f'Routing stability: writer not noted: {ex!r}')

    @property
    def on(self) -> bool:
        return self.cfg['mode'] != 'off'

    @property
    def active(self) -> bool:
        return self.cfg['mode'] == 'active'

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
            self._dem_h = set(getattr(self, '_demoted', {}))      # still demoted: this hour counts too
            self._quar_warned = set()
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
                if key in SUSPECT_KEYS and self.active:
                    hits = sum(row.get(x, 0) for x in SUSPECT_KEYS)
                    self._check_demote(peer, k, hits)
                    self._check_quarantine(peer, k, hits)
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
        keys = {k for k, row in self._counts.items() if any(row.values())} | set(self._dem_h)
        nbr = {f'{c}|{p}': dict({k: int(self._counts.get((c, p), {}).get(k, 0)) for k in COUNT_KEYS},
                                demoted=int((c, p) in self._dem_h))
               for (c, p) in keys}
        return {'nbr': nbr, 'flips': flips, 'mode': self.cfg['mode'], 'hour': self._hour}

    def snapshot(self) -> dict:
        """ 9.1: the running clock hour for the routing window (read only); {} when off """
        if not self.on:
            return {}
        with self._lock:
            self._roll()
            nbr = self._record()['nbr']
            hand = set(self.cfg['quarantine_calls'])
            for key, row in nbr.items():
                c, _sep, p = key.rpartition('|')
                row['demoted'] = (c, int(p)) in self._demoted
                row['quarantined'] = (c, int(p)) in self._quar or c in hand
            return {'mode': self.cfg['mode'], 'nbr': nbr, 'held': len(self._hold), 'demoted': len(self._demoted)}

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


    # ==== stage C: damping the choice (§6) ======================================================================
    def choose(self, db, call: str, options: int, cands: list, excluded: bool):
        """ the choice of find_best: cands = [(quality, peer, entry)] of the usable ways (factors applied), in peer
        order. Returns (quality, peer). Fails open: the plain choice (lowest value, first wins) """
        plain = _lowest(cands)
        if not self.on:
            return plain
        try:
            with self._lock:
                return self._choose(db, call, options, cands, excluded, plain)
        except Exception as ex:     # principle 4: never an exception into the routing, plain choice
            log_throttled(logger, logging.WARNING, ('stab_choose',), f'Routing stability: choice not damped: {ex!r}')
            return plain

    def _choose(self, db, call, options, cands, excluded, plain):
        now = self._clock()
        cfg = self.cfg
        active = cfg['mode'] == 'active'
        hold = self._hold.get(call)
        if hold is not None and now - hold['t'] >= cfg['echo_hold_s']:
            self._close_hold(call, hold, now)
            hold = None
            self._cur.pop(call, None)       # after the hold-down: 6.1 from scratch
        cur = self._cur.get(call, {}).get(options)
        if hold is None and cur is not None and not excluded and cfg['echo_hold_s'] \
                and all(c[1].call != cur for c in cands):
            lost = next((p for p in db.peers if p.call == cur), None)
            if lost is not None and not db.getquality(getattr(lost.routes.get(call), 'quality', 0), lost):
                hold = self._start_hold(db, lost, call, now)        # the link of the best way went down
        if hold is not None:
            allowed = [c for c in cands if self._allowed(hold, c)]
            if allowed and hold['since'] is not None:
                self._add(hold['lost'], 'hold_s', int(now - hold['since']))
                hold['since'] = None                                # a way would be allowed again
            if active:
                cands = allowed
        best = _lowest(cands) if active else plain
        if active and cur is not None and best[1] is not None and best[1].call != cur:
            q_cur = next((c[0] for c in cands if c[1].call == cur), 0)
            q_new = best[0]
            if q_cur and not (q_new * 100 <= q_cur * (100 - cfg['hyst_pct']) and q_cur - q_new >= cfg['hyst_min']):
                best = (q_cur, next(c[1] for c in cands if c[1].call == cur))       # 6.1: the current way stays
        if not excluded:
            if best[1] is not None:
                if call in self._cur or len(self._cur) < STATE_MAX:
                    self._cur.setdefault(call, {})[options] = best[1].call
            elif hold is None:
                by_opt = self._cur.get(call)
                if by_opt is not None:
                    by_opt.pop(options, None)
                    if not by_opt:
                        del self._cur[call]
        return best

    def forget(self, calls):
        """ destinations that left the table (engine._on_nodes_lost, R68 review K4): their 6.1 state goes - else _cur
        grew up to STATE_MAX with nodes long gone (with echo_hold_s 0 nothing else removed them) and new
        destinations got no hysteresis. A running hold-down (6.2) stays: an echo of the lost node is still held;
        6.3 marks end in minute(). O(1) per destination. Never raises """
        try:
            with self._lock:
                for call in calls or ():
                    self._cur.pop(call, None)
        except Exception as ex:     # principle 4: the state then stays until the destination comes back
            log_throttled(logger, logging.WARNING, ('stab_forget',), f'Routing stability: forget lost: {ex!r}')

    def route_lost(self, db, peer, call: str):
        """ the way to call over peer became unusable (routing_db._set_route): if it was the best one, 6.2 starts """
        if not self.on or not self.cfg['echo_hold_s']:
            return
        try:
            with self._lock:
                # Security SOLL (CORE-58): per destination, O(1) - a big neighbour lost is no scan under db.lock
                by_opt = self._cur.get(call)
                if not by_opt or peer.call not in by_opt.values():
                    return
                for opt in [o for o, c in by_opt.items() if c == peer.call]:
                    del by_opt[opt]
                if not by_opt:
                    del self._cur[call]
                if call not in self._hold:
                    self._start_hold(db, peer, call, self._clock())
        except Exception as ex:     # principle 4: no hold-down, the choice as before
            log_throttled(logger, logging.WARNING, ('stab_hold',), f'Routing stability: hold-down lost: {ex!r}')

    def _start_hold(self, db, lost, call: str, now: float):
        if any(p.call == call for p in db.peers):
            return None             # CORE-128: a destination that is a direct neighbour is never held down
        if call not in self._hold and len(self._hold) >= STATE_MAX:
            return None
        before, down = {}, set()
        for p in db.peers:
            if not p.quality:
                down.add(p.call)
            if p is lost:
                continue
            entry = p.routes.get(call)
            q = db.getquality(entry.quality, p) if entry is not None else 0
            if q and q < HORIZON:
                before[p.call] = q
        hold = self._hold[call] = dict(t=now, lost=lost, before=before, down=down, since=None)
        if not before:
            hold['since'] = now     # unreachable from the start of the hold-down (counted in observe too)
            self._add(lost, 'hold_unreach')
        return hold

    @staticmethod
    def _allowed(hold, cand) -> bool:
        q, peer, entry = cand
        ref = hold['before'].get(peer.call)
        if ref is not None:
            return q >= ref         # usable before the loss and not better since (lower = better)
        # CORE-128: a link that came up during the hold-down, reporting the destination directly (hops 1; the
        # table keeps the hops from us, INP: reported + 1 -> 2)
        return (peer.call in hold['down'] and peer is not hold['lost'] and bool(peer.quality)
                and 1 <= int(getattr(entry, 'lt', 0) or 0) <= 2)

    def _close_hold(self, call, hold, now):
        self._hold.pop(call, None)
        if hold['since'] is not None:
            end = min(now, hold['t'] + self.cfg['echo_hold_s'])
            self._add(hold['lost'], 'hold_s', max(0, int(end - hold['since'])))

    def take_route(self, peer, call: str, old: int, new: int) -> bool:
        """ 6.3: False = an improvement within report_min_s, not stored. Fails open """
        if not self.active or not self.cfg['report_min_s']:
            return True
        try:
            if not old or not new or old >= HORIZON or new >= old:
                return True         # first report, after unreachable, worsening, loss: at once
            with self._lock:
                now = self._clock()
                k = self._key(peer) + (call,)
                last = self._impr.get(k)
                if last is not None and now - last < self.cfg['report_min_s']:
                    return False
                if k in self._impr or len(self._impr) < STATE_MAX:
                    self._impr[k] = now
            return True
        except Exception as ex:     # principle 4: the report is stored
            log_throttled(logger, logging.WARNING, ('stab_smooth',), f'Routing stability: smoothing lost: {ex!r}')
            return True

    # ==== stage D: neighbour factor (§7) ========================================================================
    @staticmethod
    def _never(peer) -> bool:
        """ 7.1: internal and local links (L / L+) are never demoted nor put into quarantine automatically """
        typs = {getattr(peer, 'typ', None), getattr(peer, 'soll_typ', None)}
        return bool(getattr(peer, 'internal', False) or LOCAL in typs or set(MEASURED_LOCAL) & typs)

    def _check_demote(self, peer, k, hits: int):
        """ under _lock """
        cfg = self.cfg
        if hits < cfg['demote_hits'] or cfg['demote_factor'] <= 1 or k[0] in cfg['trusted']:
            return
        if self._never(peer):
            return
        if k not in self._demoted:
            if len(self._demoted) >= NBR_MAX:
                return
            self._dem_h.add(k)
            logger.warning(f'Routing stability: neighbour {k[0]} (port {k[1]}) demoted: {hits} suspect reports '
                           f'this hour, its ways count {cfg["demote_factor"]} times worse')
            self._note_pn(k, 'demoted', hits, cfg['demote_hits'])
        self._demoted[k] = self._clock()

    def _check_quarantine(self, peer, k, hits: int):
        """ under _lock; B15 (sketch M5 stage 3): only with the switch quarantine (off by default), mode active """
        cfg = self.cfg
        if not cfg['quarantine'] or hits < cfg['quarantine_hits'] or k[0] in cfg['trusted'] or self._never(peer):
            return
        if k not in self._quar:
            if len(self._quar) >= NBR_MAX:
                return
            self._note_pn(k, 'quarantine', hits, cfg['quarantine_hits'])
            if k not in self._quar_warned:      # CORE>PRP-20 KANN: once per neighbour and clock hour
                self._quar_warned.add(k)
                logger.warning(f'Routing stability: neighbour {k[0]} (port {k[1]}) in quarantine: {hits} suspect '
                               f'reports this hour, its ways count only without another way and are never '
                               f'reported on')
        self._quar[k] = self._clock()

    @staticmethod
    def pn_call(call) -> str:
        """ CORE>PRP-22: the neighbour call (from the net) as it may go into a PN; '' = not a valid call """
        call = str(call or '').strip().upper()
        return call if PN_CALL.fullmatch(call) else ''

    def _note_pn(self, k, cause: str, hits: int, threshold: int):
        """ under _lock; B15 7.6: one sysop PN event per neighbour call and PN_DAY_S (switch sysop_pn, off) """
        if not self.cfg['sysop_pn']:
            return
        call = self.pn_call(k[0])
        if not call:
            log_throttled(logger, logging.INFO, 'stab_pn_call', 'Routing stability: no sysop PN, not a valid call')
            return
        for event in self._pn_wait:
            if event['call'] == call:       # still waiting: one PN, the stronger state named
                if cause == 'quarantine':
                    event.update(cause=cause, hits=hits, threshold=threshold, port=k[1])
                return
        now = self._clock()
        last = self._pn_day.get(call)
        if last is not None and now - last < PN_DAY_S:
            return
        if len(self._pn_wait) >= PN_WAIT_MAX:
            log_throttled(logger, logging.WARNING, 'stab_pn_full', 'Routing stability: sysop PN dropped, too many')
            return
        self._pn_day[call] = now
        self._pn_wait.append(dict(call=call, port=k[1], cause=cause, hits=hits, threshold=threshold,
                                  quiet=self.cfg['release_quiet']))

    def take_pn(self) -> list:
        """ B15 7.6: the waiting sysop PN events (the routing minute task sends them), the day list pruned """
        with self._lock:
            out, self._pn_wait = self._pn_wait, []
            now = self._clock()
            self._pn_day = {c: t for c, t in self._pn_day.items() if now - t < PN_DAY_S}
            return out

    def quarantined(self, peer) -> bool:
        """ B15: by hand (quarantine_calls, any mode but 'off'; never an internal link) or automatic (the switch
        quarantine, mode active); an error: not in quarantine (principle 4: counting never acts) """
        try:
            if not self.on or getattr(peer, 'internal', False):
                return False
            k = self._key(peer)
            if k[0] in self.cfg['quarantine_calls']:
                return True
            return self.active and self.cfg['quarantine'] and k in self._quar
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            return False

    def mark(self, peers):
        """ B15: peer.stab_quarantine for the export filter (routing_db.export_blocked, flexnet_l3); at the start
        (load_config) and once a minute, so a new automatic quarantine acts on the export within a minute """
        for peer in peers:
            peer.stab_quarantine = self.quarantined(peer)

    def factor(self, peer) -> int:
        """ 7.1: the factor of ways over peer in the choice (1 = none); B15 quarantine: QUARANTINE_FACTOR """
        if self.quarantined(peer):
            return QUARANTINE_FACTOR
        if not self.active or not self._demoted:
            return 1
        try:
            return self.cfg['demote_factor'] if self._key(peer) in self._demoted else 1
        except Exception:           # noqa: BLE001  stability: counting never acts, send checks fail closed
            return 1

    def minute(self):
        """ once a minute (engine): releases (7.2), ends of hold-downs and old smoothing marks """
        try:
            with self._lock:
                now = self._clock()
                quiet = self.cfg['release_quiet'] * 60
                for k, t in list(self._demoted.items()):
                    if now - t >= quiet:
                        del self._demoted[k]
                        logger.info(f'Routing stability: neighbour {k[0]} (port {k[1]}) released after '
                                    f'{self.cfg["release_quiet"]} quiet minutes')
                for k, t in list(self._quar.items()):
                    if now - t >= quiet:     # B15: back one stage only - demoted until its own release
                        del self._quar[k]
                        logger.info(f'Routing stability: neighbour {k[0]} (port {k[1]}) out of quarantine after '
                                    f'{self.cfg["release_quiet"]} quiet minutes')
                for call, hold in list(self._hold.items()):
                    if now - hold['t'] >= self.cfg['echo_hold_s']:
                        self._close_hold(call, hold, now)
                old = now - self.cfg['report_min_s']
                self._impr = {k: t for k, t in self._impr.items() if t > old}
        except Exception as ex:     # principle 4: the next minute tries again
            log_throttled(logger, logging.WARNING, ('stab_minute',), f'Routing stability: minute task: {ex!r}')


def _calls(values) -> set:
    return {str(c).replace(' ', '').upper() for c in values or () if str(c).strip()}


def _audit_changes(prev: dict, new: dict, by: str = 'system'):
    """ 9.4: one audit entry per changed key of routing.stability (settings, no secrets); never raises.
    trusted is compared as a set of calls (order, case and blanks are no change) """
    try:
        from core.security import get_security
        sec = get_security()
        for key in sorted(set(prev) | set(new)):
            a, b = prev.get(key), new.get(key)
            if key == 'trusted':
                a, b = _calls(a), _calls(b)
                if a == b:
                    continue
                sec.audit('routing', 'stability_set', by=by, key=key,
                          added=' '.join(sorted(b - a)), removed=' '.join(sorted(a - b)))
            elif a != b:
                sec.audit('routing', 'stability_set', by=by, key=key, old=str(a), new=str(b))
            else:
                continue
            logger.info(f'Routing stability: setting {key} changed')
    except Exception as ex:     # principle 4: the setting is applied, only its audit entry is lost
        log_throttled(logger, logging.WARNING, ('stab_audit',), f'Routing stability: audit entry lost: {ex!r}')


def _lowest(cands):
    best_q, best_p = 0, None
    for q, peer, _entry in cands:
        if not best_q or q < best_q:
            best_q, best_p = q, peer
    return best_q, best_p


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
