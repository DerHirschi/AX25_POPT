"""
NETROM-110 (user decision 24.12., R49): flap damping for wobbly links. PoPT extension, off by default; TNN has no
such damping (manual). Spec: doc/protokolle/netrom_popt_deviations.md 3.15.

A flap is what the neighbour audit counts (history.link_up, 'l_flap'): the link comes up again within
history.FLAP_WINDOW s after it went down. With the `flaps`-th flap within `window` minutes the link is damped:
every way over it counts `factor` times worse (transport time) in RoutingDB.find_best() - so in the choice of the
way and in our broadcasts, never in the link's own L3RTT and link quality. Every `step` minutes without a new flap
the factor halves; at 1 the damping ends. A new flap while damped doubles it (at most factor_max) and starts the
step again. find_best() applies it only if another usable way to the destination exists (like the probation).

Never damped: local links L/L+ (LOCAL_ROUTEFIX, internal links) and N- links with a sysop quality (route_quality).
Switched off: every damping ends at once. State in memory only.

Worker thread (engine link events, second tick); factor() is also read in find_best() under db.lock from other
threads: plain dict reads.
"""
from __future__ import annotations

import time
from collections import deque

from cfg.logger_config import logger
from core.routing import lock_log
from core.routing.config import getNew_flap_damp_cfg, normalize_flap_damp_cfg
from core.routing.constants import LOCAL, LOCAL_M
from core.routing.history import FLAP_WINDOW

STATES_MAX = 2000           # links with remembered downs/flaps (the oldest go first)


class FlapDamp:
    def __init__(self, engine=None):
        self.e = engine
        self.cfg = getNew_flap_damp_cfg()
        self._down_at = {}                  # (call, port) -> time of the last down
        self._flaps = {}                    # (call, port) -> deque of flap times within the window
        self.damped = {}                    # (call, port) -> dict(factor, since, step_since, flaps)

    # ---- config ---------------------------------------------------------------------------------------------
    def configure(self, cfg):
        self.cfg = normalize_flap_damp_cfg(cfg)
        for state in self.damped.values():                  # a lowered cap applies to running dampings too
            state['factor'] = min(state['factor'], self.cfg['factor_max'])
        if not self.cfg['on']:
            for key in list(self.damped):
                self._end(key, 'switched off')
            self._down_at.clear()
            self._flaps.clear()

    @staticmethod
    def exempt(peer) -> bool:
        """locally fixed qualities are never damped: L/L+ links, internal links, N- links with a sysop quality"""
        return (getattr(peer, 'soll_typ', None) in (LOCAL, LOCAL_M) or bool(getattr(peer, 'internal', False))
                or bool(getattr(peer, 'cfg_quality', 0)))

    @staticmethod
    def _key(peer) -> tuple:
        return str(peer.call), int(peer.port_id)

    # ---- link events (worker) ---------------------------------------------------------------------------------
    def link_down(self, peer, now: float | None = None):
        if not self.cfg['on'] or self.exempt(peer):
            return
        now = time.time() if now is None else now
        if len(self._down_at) >= STATES_MAX:
            for old in sorted(self._down_at, key=self._down_at.get)[:STATES_MAX // 4]:
                del self._down_at[old]
        self._down_at[self._key(peer)] = now

    def link_up(self, peer, now: float | None = None):
        if not self.cfg['on'] or self.exempt(peer):
            return
        now = time.time() if now is None else now
        key = self._key(peer)
        down_at = self._down_at.pop(key, None)
        if down_at is None or now - down_at > FLAP_WINDOW:
            return                                              # no flap
        flaps = self._flaps.setdefault(key, deque())
        flaps.append(now)
        self._prune_flaps(key, now)
        state = self.damped.get(key)
        if state is not None:
            old = state['factor']
            state['factor'] = min(self.cfg['factor_max'], old * 2)
            state['step_since'] = now
            state['flaps'] += 1
            self._log(f'{key[0]} port {key[1]}: flap while damped, x{old} -> x{state["factor"]}')
            if state['factor'] != old:              # R50-LL-2: at factor_max no entry without a change
                self._lock(key, f'x{old}', f'x{state["factor"]}', 'flap_more')
            return
        if len(flaps) >= self.cfg['flaps']:
            self.damped[key] = dict(factor=self.cfg['factor'], since=now, step_since=now, flaps=len(flaps))
            msg = (f'{key[0]} port {key[1]}: {len(flaps)} flaps within {self.cfg["window"]} min, '
                   f'ways over it count x{self.cfg["factor"]} worse')
            logger.info(f'Routing flap damping: {msg}')
            self._log(msg)
            self._lock(key, 'ok', f'x{self.cfg["factor"]}', 'flaps', n=len(flaps), w=self.cfg['window'])

    def _prune_flaps(self, key, now: float):
        flaps = self._flaps.get(key)
        if flaps is None:
            return
        window = self.cfg['window'] * 60
        while flaps and now - flaps[0] > window:
            flaps.popleft()
        if not flaps:
            del self._flaps[key]
        if len(self._flaps) > STATES_MAX:
            for old in sorted(self._flaps, key=lambda k: self._flaps[k][-1])[:STATES_MAX // 4]:
                del self._flaps[old]

    # ---- second tick (worker) ---------------------------------------------------------------------------------
    def tick(self, now: float | None = None):
        if not self.damped and not self._flaps:
            return
        now = time.time() if now is None else now
        step = self.cfg['step'] * 60
        for key, state in list(self.damped.items()):
            if now - state['step_since'] < step:
                continue
            state['factor'] //= 2
            state['step_since'] = now
            if state['factor'] <= 1:
                self._end(key, 'calm')
        for key in list(self._flaps):
            self._prune_flaps(key, now)

    def _end(self, key, why: str):
        state = self.damped.pop(key, None)
        if state is None:
            return
        self._lock(key, f"x{state['factor']}" if state['factor'] > 1 else 'damped', 'ok',
                   'flap_off' if why == 'switched off' else 'flap_calm')
        msg = f'{key[0]} port {key[1]}: damping ended ({why})'
        logger.info(f'Routing flap damping: {msg}')
        self._log(msg)

    def _lock(self, key, old: str, new: str, why: str, **args):
        """NETROM-119 lock log"""
        lock_log.record(getattr(self.e, 'db', None), lock_log.SRC_FLAP, '', key[0], old, new, why, port=key[1], **args)

    def _log(self, text: str):
        db = getattr(self.e, 'db', None)
        if db is not None:
            db.log_change('flap', text)

    # ---- read (any thread) --------------------------------------------------------------------------------------
    def factor(self, peer) -> int:
        """current factor of this link (1 = not damped)"""
        if not self.damped:
            return 1
        state = self.damped.get((str(peer.call), int(peer.port_id)))
        if state is None or self.exempt(peer):
            return 1
        return max(1, int(state['factor']))

    def snapshot(self, peer) -> dict:
        """fields of the link row: flap_factor (1 = none), flap_next (epoch s of the next halving, 0 = none)"""
        state = self.damped.get((str(peer.call), int(peer.port_id))) if self.damped else None
        if state is None or self.exempt(peer):
            return dict(flap_factor=1, flap_next=0.0)
        return dict(flap_factor=int(state['factor']), flap_next=float(state['step_since'] + self.cfg['step'] * 60))

    def view(self) -> dict:
        """snapshot part check['flap']: config and damped links (plain data)"""
        return dict(cfg=dict(self.cfg), rows=self.rows())

    def rows(self) -> list:
        """damped links for ROUTING FLAP / LOCKS: [dict(call, port, factor, since, next, flaps)], sorted"""
        out = []
        for (call, port), state in sorted(list(self.damped.items())):
            out.append(dict(call=call, port=port, factor=int(state['factor']), since=float(state['since']),
                            next=float(state['step_since'] + self.cfg['step'] * 60),
                            flaps=len(self._flaps.get((call, port), ())) or int(state['flaps'])))
        return out
