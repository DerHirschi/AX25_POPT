""" Configured converse host partners (TNN permlinks): validation, retry clock, lock after a loop.

Tk-free and without I/O: the facade (cli/LocalConverse.py) asks due() which partners to dial
and reports up/down. Retry like TNN (cvs_cvsd.c connect_permlinks/update_permlinks):
- after a link that was up is lost: next try in 9 s (3600 s after 'loop detect': locked);
- every try doubles the wait, starting at 150 s, at most 3 h.
"""
import re

MAX_LINKS     = 10          # TNN MAXCVSHOST
WAIT_FIRST    = 9
WAIT_LOCKED   = 3600
WAIT_MAX      = 3 * 3600
MODES         = ('l2', 'l4', 'accept')
LOOP_REASON   = 'loop detect'

_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$')
_NAME_RE = re.compile(r'^[a-z0-9.\-]{1,15}$')


def base_call(call: str) -> str:
    return str(call or '').split('-')[0].strip().upper()


def normalize_link(raw):
    """ One config entry -> clean dict, or None if it is not usable (dropped, not repaired) """
    if not isinstance(raw, dict):
        return None
    call = str(raw.get('call', '')).strip().upper()
    if not _CALL_RE.match(call):
        return None
    name = str(raw.get('name', '') or base_call(call)).strip().lower()
    if not _NAME_RE.match(name):
        return None
    mode = str(raw.get('mode', 'l2')).lower()
    if mode not in MODES:
        return None
    try:
        port_id = int(raw.get('port_id', -1))
    except (TypeError, ValueError):
        return None
    via = raw.get('via', []) or []
    if not isinstance(via, (list, tuple)) or len(via) > 7:
        return None
    via = [str(v).strip().upper() for v in via]
    if not all(_CALL_RE.match(v) for v in via):
        return None
    if mode == 'l2' and port_id < 0:
        return None
    return {'name': name, 'call': call, 'mode': mode, 'port_id': port_id, 'via': via,
            'enabled': bool(raw.get('enabled', True))}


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
            if old is not None and old.cfg == cfg:
                new[cfg['name']] = old
            else:
                new[cfg['name']] = PermLink(cfg, now)
        dropped.extend(list(entries or [])[MAX_LINKS:])
        self._links = new
        return dropped

    def items(self) -> list:
        return list(self._links.values())

    def get(self, name: str):
        return self._links.get(name)

    def match_incoming(self, call: str):
        """ The partner a caller belongs to (base call, as TNN cmpcal), else None """
        base = base_call(call)
        for p in self._links.values():
            if p.cfg['enabled'] and base_call(p.call) == base:
                return p
        return None

    def due(self) -> list:
        """ Partners to dial now; advances their retry clock (TNN connect_permlinks) """
        now = self._clock()
        out = []
        for p in self._links.values():
            if not p.dials or p.state != 'idle' or p.retrytime > now:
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

    def failed(self, p, reason: str = ''):
        """ Dialing failed (no link came up): the retry clock of due() stays """
        p.state = 'idle'
        p.handle = None
        p.reason = reason
        p.statetime = self._clock()

    def up(self, p, handle):
        now = self._clock()
        p.state = 'up'
        p.handle = handle
        p.tries = 0
        p.waittime = WAIT_FIRST
        p.statetime = now
        p.reason = ''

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

    def unlock_all(self):
        """ TNN /restart: locks off, dial again soon """
        now = self._clock()
        for p in self._links.values():
            if p.locked or p.state == 'idle':
                p.locked = False
                p.waittime = WAIT_FIRST
                p.retrytime = now
