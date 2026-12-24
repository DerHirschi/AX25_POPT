"""
NETROM-107 (KOORDINATION, operation 2.127.63): several node programs behind one AXIP address.

Two node programs of one sysop on the same IP and the same UDP port get our frames in turn: each link breaks
(L3RTT timeouts, both links down together, L3 frames of the other program on a link). PoPT detects it, warns and
locks the links concerned, with rechecks at growing intervals.

Rules (decision KOORDINATION 23.12., conditions a-c):
- a call counts only when the neighbour sends NODES / INP / TNN broadcasts itself (a PoPT instance with node and
  box on one address never counts: the box sends none); base calls, not SSIDs; the key is (port, IP, UDP port), so
  NAT with a changing source port gives one call at several addresses, never two calls at one
- two or more base calls at one address within the window: warning (log, change log, routing window)
- lock only after `anomalies` (factory 3) anomalies within the window and since the warning: L3RTT timeout,
  downs of two of the links within CROSS_DOWN_S, L3 frames of the other call on a link; one of them must be a
  crossing one (downs, frames), L3RTT timeouts alone only warn. A plain down (failed) does not count
- a neighbour whose broadcasts come from a new address (NAT without a fixed port) never counts as shared within
  the window; addresses in `allow` (bridges with several nodes) get neither warning nor lock
- links entered in the config are never locked (only the warning) unless `lock_fixed`; auto links are locked
  when `lock` is on
- locked: we set up no link, incoming ones are ended with the reason; recheck after recheck_1, recheck_2, then
  every recheck_3 minutes, without traffic: has only one base call sent there since the last check, the lock ends.
  Manual release: unlock() (CLI ROUTING UNLOCK, GUI action 'axip_unlock')

Worker thread (engine events and the second tick); only locked_call() is also called from the port thread
(claim_auto_link): plain dict reads. The snapshot fields are plain values.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from ax25.ax25_netrom.codec import norm_call, split_call
from cfg.logger_config import logger
from core.routing import lock_log
from core.routing.config import getNew_axip_share_cfg, norm_share_addr, normalize_axip_share_cfg

CROSS_DOWN_S = 60           # two links of one address down within this many seconds: one anomaly
RELAPSE_S = 24 * 3600       # a new lock within this time after a release goes on with the next step
HINT_DE = 'zwei Node-Programme hinter derselben IP:Port – beim Sysop um getrennte UDP-Ports bitten'
HINT_EN = 'two node programs behind the same IP:port - ask the sysop for separate UDP ports'
CROSSING = ('cross_down', 'foreign_l3')     # a lock needs one of these; L3RTT timeouts alone only warn
PROBE_STAGE = 2             # from this step on a recheck frees the address on trial (heard frames can be forged)
PRUNE_S = 60


def _base(call: str) -> str:
    return split_call(norm_call(call))[0]


def addr_key(port_id, axip) -> tuple | None:
    """(port, IP, UDP port) of an AXIP address, None when there is none. Only IP literals (normalized): a host
    name is resolved by the caller (AxipShare.resolve), never compared as text (Testwache H48-CORE-3)"""
    import ipaddress
    try:
        ip, udp = str(axip[0] or '').strip(), int(axip[1] or 0)
        ip = str(ipaddress.ip_address(ip[1:-1] if ip.startswith('[') else ip))
    except (TypeError, ValueError, IndexError):
        return None
    if not 0 < udp < 65536:
        return None
    return int(port_id), ip, udp


def fmt_addr(key) -> str:
    return f'{key[1]}:{key[2]}' if key else ''


def fmt_axip(key) -> tuple:
    return key[1], key[2]


class AxipShare:

    def __init__(self, engine):
        self.e = engine
        self.cfg = getNew_axip_share_cfg()
        # Security R48 (SECURITY>NETROM-15): calls are bound to an address only by broadcasts over their own L2
        # link from that address (the engine checks it, see broadcast_ui), never by a NODES UI alone; anomalies
        # count at the address of the link they happen on; a lock keeps its calls and its key
        self._calls = {}        # key -> {base: (call, last time of a broadcast)}
        self._heard = defaultdict(dict)     # key -> {base: last frame}: locked keys and their calls only
        self._addr_of = {}      # (port, base) -> key of its last broadcast
        self._events = {}       # key -> deque((time, kind, call))
        self._down_at = {}      # (key, base) -> time of its last down
        self._pruned = 0.0
        # host name -> IP (configured outgoing links often name a DynDNS host): the engine sets the port's cache
        # lookup (no DNS here, also called from the port thread); without it host names give no key
        self.resolve = None
        self._warned = {}       # key -> time of the warning of this episode
        self.locks = {}         # key -> dict(calls, since, stage, next_check, checked_from, reason)
        self._released = {}     # key -> (time, stage) of the last release (relapse)
        self._moved = {}        # (port, base) -> time its broadcasts came from a new address (NAT, no fixed port)
        self._allow = set()     # 'ip:port' of allowed addresses (bridges)

    def configure(self, cfg):
        self.cfg = normalize_axip_share_cfg(cfg)
        self._allow = set(self.cfg['allow'])
        if not self.cfg['enabled'] or not self.cfg['lock']:
            # H48F-CORE-4: lock switched off frees running locks at once, not only at the next recheck
            for key in list(self.locks):
                self._release(key, 'detection off' if not self.cfg['enabled'] else 'lock off')
        if not self.cfg['enabled']:
            self._warned.clear()            # H48-CORE-4: no warning left on display
        for key in list(self.locks):
            if self.allowed(key):
                self._release(key, 'address allowed')
        for key in [key for key in self._warned if self.allowed(key)]:
            self._warned.pop(key, None)

    def _key(self, port_id, axip):
        """the key of an address; a host name via the port's cache (H48-CORE-3)"""
        key = addr_key(port_id, axip)
        if key is None and self.resolve is not None and axip:
            try:
                ip = self.resolve(port_id, str(axip[0] or ''))
                key = addr_key(port_id, (ip, axip[1])) if ip else None
            except Exception:           # a broken port cache must not break the check: no key, no count
                key = None
        return key

    def allowed(self, key) -> bool:
        """the sysop allows several nodes behind this address (bridge)"""
        return bool(key) and norm_share_addr(fmt_addr(key)) in self._allow

    # ---- input (worker thread) --------------------------------------------------------------------------
    def broadcast_ui(self, peer, port_id, axip, now: float | None = None):
        """a NODES UI of this neighbour: counts only when its L2 link stands and comes from the same address
        (a UI alone is no proof: source call and UDP sender can be forged, SECURITY>NETROM-15)"""
        conn = getattr(peer, 'conn', None)
        key = self._key(port_id, axip)
        if conn is None or key is None or self._key(port_id, getattr(conn, 'axip_add', None)) != key:
            return
        self.broadcast(peer.call, port_id, axip, now)

    def broadcast(self, call: str, port_id, axip, now: float | None = None):
        """a NODES / INP / TNN broadcast of this neighbour came over its link from this AXIP address
        (callers: broadcast_ui and the engine for broadcasts in I-frames of the link)"""
        key = self._key(port_id, axip)
        if key is None or not self.cfg['enabled']:
            return
        now = time.time() if now is None else now
        base = _base(call)
        old = self._addr_of.get((int(port_id), base))
        if old is not None and old != key:
            # NAT without a fixed port (KOORDINATION 23.12.): the address of this neighbour is not stable, it
            # never counts as shared; it lives at one address only (its old one may go to another station)
            self._moved[(int(port_id), base)] = now
            self._calls.get(old, {}).pop(base, None)
        self._calls.setdefault(key, {})[base] = (norm_call(call), now)
        self._heard.setdefault(key, {})[base] = now
        self._addr_of[(int(port_id), base)] = key
        self._evaluate(key, now)

    def heard(self, call: str, port_id, axip, now: float | None = None):
        """any frame of this call from this address (UI, SABM): counts for the recheck only, so only the calls
        of a locked address are kept (bounded)"""
        key = self._key(port_id, axip)
        lock = self.locks.get(key) if key is not None else None
        base = _base(call)
        if lock is not None and base in lock['all']:
            self._heard[key][base] = time.time() if now is None else now

    def _key_for(self, call: str, port_id, axip):
        """the address of a link event: the link's own address; a call that was never bound there does not count"""
        key = self._key(port_id, axip) if axip else self._addr_of.get((int(port_id), _base(call)))
        if key is None or _base(call) not in self._calls.get(key, {}):
            return None
        return key

    def anomaly(self, call: str, port_id, kind: str, now: float | None = None, axip=None, other: str = ''):
        """axip: address of the link it happened on (None: the bound address of the call)"""
        key = self._key_for(call, port_id, axip)
        if key is None or not self.cfg['enabled']:
            return
        now = time.time() if now is None else now
        self._events.setdefault(key, deque(maxlen=100)).append((now, kind, norm_call(call), _base(other) if other else ''))
        self._evaluate(key, now)

    def link_down(self, call: str, port_id, now: float | None = None, axip=None):
        """a link went down: with another link of the same address down within CROSS_DOWN_S, one anomaly"""
        now = time.time() if now is None else now
        base = _base(call)
        key = self._key_for(call, port_id, axip)
        if key is None:
            return
        self._down_at[(key, base)] = now
        for other in self._calls.get(key, {}):
            if other != base and now - self._down_at.get((key, other), -1e9) <= CROSS_DOWN_S:
                self.anomaly(call, port_id, 'cross_down', now, axip=fmt_axip(key), other=other)
                return

    def foreign_l3(self, peer, origin: str, now: float | None = None):
        """an L3 frame of another neighbour's call came on this neighbour's link (the other program answered).
        Counted at the address of this link, and only when both calls are bound there by their own links"""
        conn = getattr(peer, 'conn', None)
        key = self._key(peer.port_id, getattr(conn, 'axip_add', None)) if conn is not None else None
        if key is None:
            return
        bound = self._calls.get(key, {})
        if _base(origin) in bound and _base(peer.call) in bound and _base(origin) != _base(peer.call):
            self.anomaly(peer.call, peer.port_id, 'foreign_l3', now, axip=fmt_axip(key))

    # ---- decision -----------------------------------------------------------------------------------------
    def _window(self) -> float:
        return float(self.cfg['window']) * 60.0

    def _bases(self, key, now: float) -> dict:
        since = now - self._window()
        return {base: call for base, (call, t) in self._calls.get(key, {}).items()
                if t >= since and self._moved.get((key[0], base), -1e18) < since}

    def _evaluate(self, key, now: float):
        bases = self._bases(key, now)
        if len(bases) < 2 or key in self.locks or self.allowed(key):
            return
        if key not in self._warned:
            self._warned[key] = now
            calls = ', '.join(sorted(bases.values()))
            logger.warning(f'Routing: {calls} send broadcasts from the same AXIP address {fmt_addr(key)} '
                           f'(port {key[0]}): {HINT_EN}')
            self.e.db.log_change('link', f'{calls} port {key[0]}: same AXIP address, {HINT_EN}')
        # only anomalies since the second call showed up (Testwache N107-T2): old ones of a node alone on a
        # shaky path do not lock at once, there is always a warning first
        since = max(now - self._window(), self._warned[key])
        events = [ev for ev in self._events.get(key, ()) if ev[0] >= since]
        if len(events) < int(self.cfg['anomalies']) or not self.cfg['lock']:
            return
        if not any(ev[1] in CROSSING for ev in events):
            return              # KOORDINATION 23.12.: L3RTT timeouts alone only warn (radio bridges)
        # decision KOORDINATION 23.12. (SECURITY>NETROM-16, variant b): only calls with anomalies on their own link
        # are locked and their links ended; the other calls of the address are held (no new link while the
        # address is locked) but not ended - a blind link with a forged sender cannot cut a healthy one
        hit = ({_base(ev[2]) for ev in events} | {ev[3] for ev in events if len(ev) > 3 and ev[3]}) & set(bases)
        peers = [peer for peer in self.lockable(key) if _base(peer.call) in hit and not self._elsewhere(peer, key)]
        if not peers:
            return              # only configured links and lock_fixed off: the warning stays
        stage = 0
        released = self._released.get(key)
        if released is not None and now - released[0] < RELAPSE_S:
            stage = released[1] + 1
        kinds = ', '.join(sorted({ev[1] for ev in events}))
        self._heard.pop(key, None)
        self.locks[key] = dict(calls=sorted(c for b, c in bases.items() if b in hit), bases=set(hit),
                               held=set(bases) - hit, all=set(bases), since=now, stage=stage, checked_from=now,
                               next_check=now + self._interval(stage), reason=f'{len(events)} anomalies ({kinds})')
        calls = ', '.join(sorted(bases.values()))
        logger.warning(f'Routing: links {", ".join(p.call for p in peers)} port {key[0]} locked: {HINT_EN}; '
                       f'{len(events)} anomalies ({kinds}), next check in {self._interval(stage) // 60} min')
        self.e.db.log_change('link', f'{calls} port {key[0]}: locked, {HINT_EN}, next check in '
                                     f'{self._interval(stage) // 60} min')
        # NETROM-119 lock log: calls and port only, never the address
        lock_log.record(self.e.db, lock_log.SRC_AXIP, '', ', '.join(self.locks[key]['calls']), 'free', 'locked',
                        'axip_lock', HINT_EN,
                        port=key[0], n=len(events))
        for peer in peers:
            if peer.conn is not None:
                self.e.links.disconnect(peer, f'locked: {HINT_EN}')

    def _interval(self, stage: int) -> int:
        names = ('recheck_1', 'recheck_2', 'recheck_3')
        return int(self.cfg[names[min(stage, 2)]]) * 60

    def lockable(self, key) -> list:
        bases = set(self._calls.get(key, {}))
        return [peer for peer in self.e.db.peers
                if int(peer.port_id) == key[0] and _base(peer.call) in bases and not peer.internal
                and (peer.auto or self.cfg['lock_fixed'])]

    def _lock_of(self, call: str, port_id, member: str = 'bases'):
        """the lock this call is part of (its calls are fixed when it is set: later broadcasts move nothing);
        member 'bases': locked calls, 'held': the other calls of the address, 'all': both"""
        port_id, base = int(port_id), _base(call)
        for key, lock in list(self.locks.items()):          # list(): locked_call runs in the port thread
            if key[0] == port_id and base in lock[member]:
                return key, lock
        return None, None

    def _peer_key(self, peer):
        """address key of this link: of its running connection, else its known AXIP address; None: unknown"""
        conn = getattr(peer, 'conn', None)
        axip = getattr(conn, 'axip_add', None) if conn is not None else None
        if not axip:
            known = getattr(peer, 'axip', None)
            axip = known if known and known[0] else None
        return self._key(peer.port_id, axip) if axip else None

    def _elsewhere(self, peer, key) -> bool:
        """H48F-CORE-2: the link is at another address than the locked one (same base call, other SSID or other
        station): it has nothing to do with this lock and is neither ended nor held"""
        own = self._peer_key(peer)
        return own is not None and own != key

    def _peer_lock(self, peer, member: str):
        """the lock of this link: one with its base call AND its address (the base call may be in two locks of
        the same port); address unknown: the first lock with its base call, as before"""
        own = self._peer_key(peer)
        port_id, base = int(peer.port_id), _base(peer.call)
        for key, lock in list(self.locks.items()):
            if key[0] == port_id and base in lock[member] and (own is None or own == key):
                return key, lock
        return None, None

    def locked(self, peer) -> bool:
        """this link is ended and must not come up now (anomalies on its own link)"""
        _key, lock = self._peer_lock(peer, 'bases')
        return lock is not None and (peer.auto or self.cfg['lock_fixed'])

    def held(self, peer) -> bool:
        """another call of a locked address: its running link stays, a new one is not set up (variant b)"""
        _key, lock = self._peer_lock(peer, 'held')
        return lock is not None and (peer.auto or self.cfg['lock_fixed'])

    def no_new_link(self, peer) -> bool:
        return self.locked(peer) or self.held(peer)

    def locked_call(self, call: str, port_id, axip=None) -> bool:
        """for a call that is no link yet (incoming, port thread): refused when it is a call of a locked address
        (locked or held) and comes from that address (axip; None: from anywhere)"""
        port_id, base = int(port_id), _base(call)
        keys = [key for key, lock in list(self.locks.items()) if key[0] == port_id and base in lock['all']]
        if not keys:
            return False
        return axip is None or self._key(port_id, axip) in keys    # the base call may be in two locks of a port

    # ---- rechecks and release -----------------------------------------------------------------------------
    def tick(self, now: float | None = None):
        now = time.time() if now is None else now
        if now - self._pruned >= PRUNE_S:
            self._prune(now)
        for key, lock in list(self.locks.items()):
            if now < lock['next_check']:
                continue
            if lock['stage'] >= PROBE_STAGE:
                # heard frames can be forged (SECURITY>NETROM-15): from here on the address is freed on trial; if
                # the two programs are still there, the links show it again (relapse: next step)
                self._release(key, 'recheck: free on trial', now)
                continue
            # only the locked calls count (Testwache N107-T1): users that connect through the node that is left
            # are heard at the address too and must not keep the lock for ever
            sent = {base for base, t in self._heard.get(key, {}).items()
                    if t >= lock['checked_from'] and base in lock['all']}
            if len(sent) <= 1:
                self._release(key, f'recheck: {len(sent)} call(s) sent there', now)
                continue
            lock['stage'] += 1
            lock['checked_from'] = now
            lock['next_check'] = now + self._interval(lock['stage'])
            self.e.db.log_change('link', f'{", ".join(lock["calls"])} port {key[0]}: still locked, '
                                         f'{len(sent)} calls sent there, next check in '
                                         f'{self._interval(lock["stage"]) // 60} min')

    def _prune(self, now: float):
        """drop what is older than the window (the tables only hold calls bound by their own links)"""
        self._pruned = now
        since = now - self._window()
        for key in list(self._calls):
            calls = {b: v for b, v in self._calls[key].items() if v[1] >= since}
            if calls:
                self._calls[key] = calls
            elif key not in self.locks:
                del self._calls[key]
        for table in (self._moved, self._down_at):
            for item in [item for item, t in table.items() if t < since]:
                del table[item]
        for item in [item for item, key in self._addr_of.items() if key not in self._calls]:
            del self._addr_of[item]
        for key in [key for key in self._events if key not in self._calls and key not in self.locks]:
            del self._events[key]
        for key in [key for key in self._warned if key not in self.locks and len(self._bases(key, now)) < 2]:
            del self._warned[key]           # H48-CORE-4: cause gone (second call away longer than the window)
        for key in [key for key in self._heard if key not in self.locks]:   # H48F-CORE-5: no growth (NAT)
            del self._heard[key]
        for key in [key for key, (t, _s) in self._released.items() if now - t >= RELAPSE_S]:
            del self._released[key]

    def _release(self, key, why: str, now: float | None = None):
        now = time.time() if now is None else now
        lock = self.locks.pop(key, None)
        if lock is None:
            return
        self._released[key] = (now, lock['stage'])
        self._heard.pop(key, None)
        self._events.pop(key, None)
        self._warned.pop(key, None)
        self._calls.pop(key, None)          # learned again from the next broadcasts
        logger.info(f'Routing: links of {", ".join(lock["calls"])} port {key[0]} free again ({why})')
        self.e.db.log_change('link', f'{", ".join(lock["calls"])} port {key[0]}: lock ended ({why})')
        lock_log.record(self.e.db, lock_log.SRC_AXIP, '', ', '.join(lock['calls']), 'locked', 'free',
                        'sysop' if why.startswith('by ') else 'axip_free', why, port=key[0])

    def unlock(self, what: str, port_id=None, by: str = 'sysop') -> list:
        """release by hand: `what` is a call of the lock or its address 'ip:port'; port_id None: every port.
        Returns the released keys."""
        addr = norm_share_addr(what) if ':' in str(what) else ''
        base = '' if addr else _base(what)
        keys = [key for key, lock in list(self.locks.items())
                if (port_id is None or key[0] == int(port_id))
                and ((addr and norm_share_addr(fmt_addr(key)) == addr) or (base and base in lock['all']))]
        for key in keys:
            self._release(key, f'by {by}')
        return keys

    # ---- display ------------------------------------------------------------------------------------------
    def snapshot(self, peer) -> dict:
        """fields for the link row of the routing window (GUI-2): share_state '' / 'warn' / 'locked',
        share_reason, share_calls (calls at the address), share_next_check (epoch s, 0 = none), share_hint"""
        _lkey, lock = self._peer_lock(peer, 'bases')     # H48F-CORE-2: only a lock at this link's address
        if lock is not None and (peer.auto or self.cfg['lock_fixed']):
            return dict(share_state='locked', share_reason=lock['reason'], share_calls=list(lock['calls']),
                        share_next_check=float(lock['next_check']), share_hint=HINT_DE)
        _hkey, lock = self._peer_lock(peer, 'held')
        if lock is not None:
            return dict(share_state='warn', share_reason='address locked, link kept', share_calls=list(lock['calls']),
                        share_next_check=float(lock['next_check']), share_hint=HINT_DE)
        key = self._addr_of.get((int(peer.port_id), _base(peer.call)))
        own = self._peer_key(peer)
        if own is not None and own != key:
            key = None          # H48F-CORE-2: the warning belongs to another address of the base call
        if (key is not None and key in self._warned and self.cfg['enabled'] and not self.allowed(key)
                and len(self._bases(key, time.time())) >= 2):     # H48-CORE-4: the warning ends with its cause
            calls = sorted(call for call, _t in self._calls.get(key, {}).values())
            return dict(share_state='warn', share_reason='same AXIP address', share_calls=calls,
                        share_next_check=0, share_hint=HINT_DE)
        return dict(share_state='', share_reason='', share_calls=[], share_next_check=0, share_hint='')
