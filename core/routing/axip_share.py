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
from collections import deque

from ax25.ax25_netrom.codec import norm_call, split_call
from cfg.logger_config import logger
from core.routing.config import getNew_axip_share_cfg, norm_share_addr, normalize_axip_share_cfg

CROSS_DOWN_S = 60           # two links of one address down within this many seconds: one anomaly
RELAPSE_S = 24 * 3600       # a new lock within this time after a release goes on with the next step
HINT_DE = 'zwei Node-Programme hinter derselben IP:Port – beim Sysop um getrennte UDP-Ports bitten'
HINT_EN = 'two node programs behind the same IP:port - ask the sysop for separate UDP ports'
CROSSING = ('cross_down', 'foreign_l3')     # a lock needs one of these; L3RTT timeouts alone only warn


def _base(call: str) -> str:
    return split_call(norm_call(call))[0]


def addr_key(port_id, axip) -> tuple | None:
    """(port, IP, UDP port) of an AXIP address, None when there is none"""
    try:
        ip, udp = str(axip[0] or ''), int(axip[1] or 0)
    except (TypeError, ValueError, IndexError):
        return None
    if not ip or not udp:
        return None
    return int(port_id), ip, udp


def fmt_addr(key) -> str:
    return f'{key[1]}:{key[2]}' if key else ''


class AxipShare:

    def __init__(self, engine):
        self.e = engine
        self.cfg = getNew_axip_share_cfg()
        self._calls = {}        # key -> {base: (call, last time of a broadcast)}
        self._heard = {}        # key -> {base: last time of any frame}
        self._addr_of = {}      # (port, base) -> key of its last broadcast
        self._events = {}       # key -> deque((time, kind, call))
        self._down_at = {}      # (port, base) -> time of its last down
        self._warned = {}       # key -> time of the warning of this episode
        self.locks = {}         # key -> dict(calls, since, stage, next_check, checked_from, reason)
        self._released = {}     # key -> (time, stage) of the last release (relapse)
        self._moved = {}        # (port, base) -> time its broadcasts came from a new address (NAT, no fixed port)
        self._allow = set()     # 'ip:port' of allowed addresses (bridges)

    def configure(self, cfg):
        self.cfg = normalize_axip_share_cfg(cfg)
        self._allow = set(self.cfg['allow'])
        if not self.cfg['enabled']:
            for key in list(self.locks):
                self._release(key, 'detection off')
        for key in list(self.locks):
            if self.allowed(key):
                self._release(key, 'address allowed')
        for key in [key for key in self._warned if self.allowed(key)]:
            self._warned.pop(key, None)

    def allowed(self, key) -> bool:
        """the sysop allows several nodes behind this address (bridge)"""
        return bool(key) and norm_share_addr(fmt_addr(key)) in self._allow

    # ---- input (worker thread) --------------------------------------------------------------------------
    def broadcast(self, call: str, port_id, axip, now: float | None = None):
        """a NODES / INP / TNN broadcast of this neighbour came from this AXIP address"""
        key = addr_key(port_id, axip)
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
        """any frame of this call from this address (UI, SABM): counts for the recheck only"""
        key = addr_key(port_id, axip)
        if key is None or not self.cfg['enabled']:
            return
        self._heard.setdefault(key, {})[_base(call)] = time.time() if now is None else now

    def anomaly(self, call: str, port_id, kind: str, now: float | None = None):
        key = self._addr_of.get((int(port_id), _base(call)))
        if key is None or not self.cfg['enabled']:
            return
        now = time.time() if now is None else now
        self._events.setdefault(key, deque(maxlen=100)).append((now, kind, norm_call(call)))
        self._evaluate(key, now)

    def link_down(self, call: str, port_id, now: float | None = None):
        """a link went down: with another link of the same address down within CROSS_DOWN_S, one anomaly"""
        now = time.time() if now is None else now
        port_id, base = int(port_id), _base(call)
        key = self._addr_of.get((port_id, base))
        self._down_at[(port_id, base)] = now
        if key is None:
            return
        for other in self._calls.get(key, {}):
            if other != base and now - self._down_at.get((port_id, other), -1e9) <= CROSS_DOWN_S:
                self.anomaly(call, port_id, 'cross_down', now)
                return

    def foreign_l3(self, peer, origin: str, now: float | None = None):
        """an L3 frame of another neighbour's call came on this neighbour's link (the other program answered)"""
        key = self._addr_of.get((int(peer.port_id), _base(peer.call)))
        if key is not None and _base(origin) in self._calls.get(key, {}) and _base(origin) != _base(peer.call):
            self.anomaly(peer.call, peer.port_id, 'foreign_l3', now)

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
        peers = self.lockable(key)
        if not peers:
            return              # only configured links and lock_fixed off: the warning stays
        stage = 0
        released = self._released.get(key)
        if released is not None and now - released[0] < RELAPSE_S:
            stage = released[1] + 1
        kinds = ', '.join(sorted({ev[1] for ev in events}))
        self.locks[key] = dict(calls=sorted(bases.values()), since=now, stage=stage, checked_from=now,
                               next_check=now + self._interval(stage), reason=f'{len(events)} anomalies ({kinds})')
        calls = ', '.join(sorted(bases.values()))
        logger.warning(f'Routing: links {", ".join(p.call for p in peers)} port {key[0]} locked: {HINT_EN}; '
                       f'{len(events)} anomalies ({kinds}), next check in {self._interval(stage) // 60} min')
        self.e.db.log_change('link', f'{calls} port {key[0]}: locked, {HINT_EN}, next check in '
                                     f'{self._interval(stage) // 60} min')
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

    def _lock_of(self, call: str, port_id):
        key = self._addr_of.get((int(port_id), _base(call)))
        return (key, self.locks.get(key)) if key is not None else (None, None)

    def locked(self, peer) -> bool:
        """this link must not come up now"""
        key, lock = self._lock_of(peer.call, peer.port_id)
        return lock is not None and (peer.auto or self.cfg['lock_fixed'])

    def locked_call(self, call: str, port_id) -> bool:
        """for a call that is no link yet (autorouting): locked when its address is"""
        _key, lock = self._lock_of(call, port_id)
        return lock is not None

    # ---- rechecks and release -----------------------------------------------------------------------------
    def tick(self, now: float | None = None):
        now = time.time() if now is None else now
        for key, lock in list(self.locks.items()):
            if now < lock['next_check']:
                continue
            # only the locked calls count (Testwache N107-T1): users that connect through the node that is left
            # are heard at the address too and must not keep the lock for ever
            locked = {_base(call) for call in lock['calls']}
            sent = {base for base, t in self._heard.get(key, {}).items()
                    if t >= lock['checked_from'] and base in locked}
            if len(sent) <= 1:
                self._release(key, f'recheck: {len(sent)} call(s) sent there', now)
                continue
            lock['stage'] += 1
            lock['checked_from'] = now
            lock['next_check'] = now + self._interval(lock['stage'])
            self.e.db.log_change('link', f'{", ".join(lock["calls"])} port {key[0]}: still locked, '
                                         f'{len(sent)} calls sent there, next check in '
                                         f'{self._interval(lock["stage"]) // 60} min')

    def _release(self, key, why: str, now: float | None = None):
        now = time.time() if now is None else now
        lock = self.locks.pop(key, None)
        if lock is None:
            return
        self._released[key] = (now, lock['stage'])
        self._events.pop(key, None)
        self._warned.pop(key, None)
        self._calls.pop(key, None)          # learned again from the next broadcasts
        logger.info(f'Routing: links of {", ".join(lock["calls"])} port {key[0]} free again ({why})')
        self.e.db.log_change('link', f'{", ".join(lock["calls"])} port {key[0]}: lock ended ({why})')

    def unlock(self, call: str, port_id, by: str = 'sysop') -> bool:
        key, lock = self._lock_of(call, port_id)
        if lock is None:
            return False
        self._release(key, f'by {by}')
        return True

    # ---- display ------------------------------------------------------------------------------------------
    def snapshot(self, peer) -> dict:
        """fields for the link row of the routing window (GUI-2): share_state '' / 'warn' / 'locked',
        share_reason, share_calls (calls at the address), share_next_check (epoch s, 0 = none), share_hint"""
        key = self._addr_of.get((int(peer.port_id), _base(peer.call)))
        if key is None:
            return dict(share_state='', share_reason='', share_calls=[], share_next_check=0, share_hint='')
        lock = self.locks.get(key) if (peer.auto or self.cfg['lock_fixed']) else None
        if lock is not None:
            return dict(share_state='locked', share_reason=lock['reason'], share_calls=list(lock['calls']),
                        share_next_check=float(lock['next_check']), share_hint=HINT_DE)
        if key in self._warned:
            calls = sorted(call for call, _t in self._calls.get(key, {}).values())
            return dict(share_state='warn', share_reason='same AXIP address', share_calls=calls,
                        share_next_check=0, share_hint=HINT_DE)
        return dict(share_state='', share_reason='', share_calls=[], share_next_check=0, share_hint='')
