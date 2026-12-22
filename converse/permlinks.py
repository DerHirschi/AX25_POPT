""" Configured converse host partners (TNN permlinks): validation, retry clock, lock after a loop.

Tk-free and without I/O: the facade (cli/LocalConverse.py) asks due() which partners to dial
and reports up/down. Retry like TNN (cvs_cvsd.c connect_permlinks/update_permlinks):
- after a link that was up is lost: next try in 9 s (3600 s after 'loop detect': locked);
- every try doubles the wait, starting at 150 s, at most 3 h.
A partner the sysop holds (converse window 'Disconnect') is neither dialed nor accepted until
'Reconnect' or /restart; this is not stored, the config stays. Each partner keeps a short history of
its state changes (time, event, reason) for the converse window.
"""
from collections import deque

from cfg.converse_cfg import MAX_HOST_LINKS as MAX_LINKS, LINK_MODES as MODES, base_call, \
    normalize_host_link as normalize_link

WAIT_FIRST    = 9
WAIT_LOCKED   = 3600
WAIT_MAX      = 3 * 3600
LOOP_REASON   = 'loop detect'
STALE_RETRY   = 5           # s: next try after a stale host session of the partner (first try only)
HISTORY_MAX   = 50

__all__ = ['PermLinks', 'PermLink', 'normalize_link', 'base_call', 'MAX_LINKS', 'MODES', 'LOOP_REASON', 'route_ok']


class PermLink:

    def __init__(self, cfg: dict, now: float):
        self.cfg        = cfg
        self.state      = 'idle'        # idle | connecting | up
        self.handle     = None          # transport connection
        self.tries      = 0
        self.waittime   = WAIT_FIRST
        self.retrytime  = now           # first try at once
        self.statetime  = now
        self.locked     = False
        self.nlcks      = 0             # loops detected
        self.reason     = ''            # why the last link ended
        self.held       = False         # held by the sysop: not dialed, not accepted (not stored)
        self.way        = 'main'        # 'tcp' partners: 'fallback' = the next dial uses cfg['fallback']
        self.history    = deque(maxlen=HISTORY_MAX)     # (time, event, reason)

    def note(self, now: float, event: str, reason: str = ''):
        self.history.append((now, event, str(reason or '')))

    @property
    def name(self) -> str:
        return self.cfg['name']

    @property
    def call(self) -> str:
        return self.cfg['call']

    @property
    def mode(self) -> str:
        return self.cfg['mode']

    @property
    def dials(self) -> bool:
        return self.cfg['enabled'] and self.mode != 'accept'


def _learned_only(old: dict, new: dict) -> bool:
    """ Only the host name was filled in (learned at the first /..HOST) """
    return not old.get('host') and bool(new.get('host')) and \
        {k: v for k, v in old.items() if k != 'host'} == {k: v for k, v in new.items() if k != 'host'}


def route_ok(p: PermLink, kind: str, port_id=None, origin: str = '') -> bool:
    """ Does an incoming connection come the way the partner is configured? """
    if kind == 'call':
        return True                 # lookup by call only (log of a caller that came another way)
    if kind == 'l4':
        way_l4 = p.mode in ('l4', 'accept') or (p.mode == 'tcp' and p.cfg.get('fallback') == 'l4')
        return way_l4 and bool(origin) and base_call(origin) == base_call(p.call)
    if kind != 'l2':
        return False
    port = p.cfg.get('port_id')
    if not isinstance(port, int) or port < 0:
        return False
    return port_id == port


class PermLinks:

    def __init__(self, clock):
        self._clock = clock
        self._links = {}            # name -> PermLink

    def configure(self, entries) -> list:
        """ Takes the config list; keeps the state of partners that stay. Returns dropped entries. """
        now = self._clock()
        new, dropped = {}, []
        for raw in list(entries or [])[:MAX_LINKS]:
            cfg = normalize_link(raw)
            if cfg is None or cfg['name'] in new:
                dropped.append(raw)
                continue
            old = self._links.get(cfg['name'])
            if old is not None and (old.cfg == cfg or _learned_only(old.cfg, cfg)):
                old.cfg = cfg                   # a learned host name keeps the running link
                new[cfg['name']] = old
            else:
                p = PermLink(cfg, now)
                if old is not None:
                    # a changed partner starts anew (dialed with its new settings), its history stays
                    p.history.extend(old.history)
                    p.note(now, 'changed')
                new[cfg['name']] = p
        dropped.extend(list(entries or [])[MAX_LINKS:])
        self._links = new
        return dropped

    def items(self) -> list:
        return list(self._links.values())

    def get(self, name: str):
        return self._links.get(name)

    def match_incoming(self, call: str, kind: str = 'l2', port_id=None, origin: str = ''):
        """ The partner a caller belongs to (base call, as TNN cmpcal), else None.
        Only over the configured way (review R21): a call alone can be faked.
        kind 'l2': AX.25 on port_id - partners 'l2'/'accept' on their port, 'l4' only with a port set;
        kind 'l4': NET/ROM circuit - partners 'l4'/'accept' whose node call is the origin node. """
        base = base_call(call)
        for p in self._links.values():
            if p.cfg['enabled'] and base_call(p.call) == base:
                return p if route_ok(p, kind, port_id, origin) else None
        return None

    def due(self) -> list:
        """ Partners to dial now; advances their retry clock (TNN connect_permlinks) """
        now = self._clock()
        out = []
        for p in self._links.values():
            if not p.dials or p.held or p.state != 'idle' or p.retrytime > now:
                continue
            p.tries += 1
            if p.locked:
                p.locked = False
                p.waittime = 75
            if p.waittime == WAIT_FIRST:
                p.waittime = 75
            p.waittime = min(p.waittime * 2, WAIT_MAX)
            p.retrytime = now + p.waittime
            out.append(p)
        return out

    def connecting(self, p, handle):
        p.state = 'connecting'
        p.handle = handle
        p.statetime = self._clock()
        p.note(p.statetime, 'connecting')

    def failed(self, p, reason: str = ''):
        """ Dialing failed (no link came up): the retry clock of due() stays """
        p.state = 'idle'
        p.handle = None
        p.reason = reason
        p.statetime = self._clock()
        p.note(p.statetime, 'failed', reason)

    def retry_soon(self, p, why: str = 'stale host session'):
        """ The partner still held our old link (hostproto.STALE_REASON, or no HOST answer at all on the
        first try): the next try comes after STALE_RETRY s instead of the doubled wait; later tries keep
        the clock """
        if p.tries <= 1:
            p.retrytime = min(p.retrytime, self._clock() + STALE_RETRY)
            # the quick try must not push the back-off one step further (due() doubles the wait)
            if p.waittime != WAIT_FIRST:
                p.waittime = max(75, p.waittime / 2)
            p.note(self._clock(), 'retry soon', why)

    def up(self, p, handle):
        now = self._clock()
        p.state = 'up'
        p.handle = handle
        p.tries = 0
        p.waittime = WAIT_FIRST
        p.statetime = now
        p.reason = ''
        p.note(now, 'up')

    def down(self, p, reason: str):
        """ A link that was up ended (TNN update_permlinks with no connection) """
        now = self._clock()
        if reason == LOOP_REASON:
            p.locked = True
        p.state = 'idle'
        p.handle = None
        p.tries = 0
        p.reason = reason
        p.statetime = now
        if p.locked:
            p.waittime = WAIT_LOCKED
            p.nlcks += 1
        else:
            p.waittime = WAIT_FIRST
        p.retrytime = now + p.waittime
        p.note(now, 'down', reason)

    def switch_way(self, p, tcp_ended: bool):
        """ A 'tcp' partner with a fallback: TCP ended -> the fallback way at once; the fallback
        ended -> TCP again on the retry clock (TCP is the backbone, the fallback only bridges) """
        if p.mode != 'tcp' or not p.cfg.get('fallback'):
            return
        if tcp_ended and p.way == 'main':
            p.way = 'fallback'
            p.retrytime = self._clock()
            p.note(p.retrytime, 'fallback', p.cfg['fallback'])
        elif not tcp_ended and p.way == 'fallback':
            p.way = 'main'

    def hold(self, p):
        """ Sysop: keep the partner down (the transport closes its link) """
        if not p.held:
            p.held = True
            p.note(self._clock(), 'held')

    def release(self, p):
        """ Sysop: hold and loop lock off, dial again at once """
        now = self._clock()
        if p.held or p.locked:
            p.note(now, 'released')
        p.held = False
        p.locked = False
        p.tries = 0
        p.way = 'main'
        p.waittime = WAIT_FIRST
        p.retrytime = now

    def unlock_all(self):
        """ TNN /restart: locks and holds off, dial again soon """
        now = self._clock()
        for p in self._links.values():
            if p.held:
                p.held = False
                p.note(now, 'released')
            if p.locked or p.state == 'idle':
                p.locked = False
                p.way = 'main'
                p.waittime = WAIT_FIRST
                p.retrytime = now
