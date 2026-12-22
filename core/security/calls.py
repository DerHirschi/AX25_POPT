"""
PoPT security: the existing call block list, integrated (PLAN_SECURITY.md §2.8).

The block list stays where and how it is (POPT_CFG key 'block_list'), read by the AX.25 port
(`ax25Port._rx_new_conn_handler`, digi) and the monitor tree:

    {port_id: {CALL: state}}        CALL without SSID, state 1 = ignore, 2 = reject (DM)

CallBlockList is the one writer of that dict (through SecurityAdmin / the security API). It keeps
the extra data the old format has no room for in data/security/call_bans.json:

    {"<port_id>|<CALL>": {"since", "until", "reason", "source", "note", "hits", "last_hit", "ips"}}

until = 0: no end (as before). A timed block is removed by the security worker (expire()).
Entries from older configs (former guiBlockList window) appear without extra data, source 'legacy'.

Wildcards (R41 S6, syntax core/call_pattern.py): a key with '*' or '?' is a pattern ('DL*', 'MD?ABC',
'*-15'), stored in the same dict. match()/state() check the exact base call first - a plain dict lookup,
nothing else when the port has no pattern -, then the precompiled patterns of the port (most specific wins).
A pattern NEVER hits an own call (stations, BBS, node, pipes: the OwnCallGuard providers): 'MD*' must not
lock out the sysop or his node. An exact entry of an own call stays possible, as before. Own calls unknown
(provider error before the first good read): patterns hit nothing (a block list is no login gate).
"""
import copy
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from core.call_pattern import CallPatterns, normalize_pattern

logger = logging.getLogger('PoPT')

IGNORE = 1
REJECT = 2
STATES = (IGNORE, REJECT)
STATE_NAMES = {IGNORE: 'ignore', REJECT: 'reject'}
MAX_IPS_PER_CALL = 5
MAX_PATTERNS = 200          # patterns per port (R41 S6): memory and check time stay small
REBUILD_SEC = 5.0           # patterns/own calls are rebuilt at most this often (changes from outside: import, PRP)
MAX_CALL_LEN = 12           # longer 'calls' from outside (Telnet, Mesh text) never reach the matcher
WILD = frozenset('*?')


def is_pattern(call) -> bool:
    return any(c in WILD for c in str(call or ''))


def norm_call(call) -> str:
    """ Block list key: upper case, without SSID. A pattern ('DL*', '*-15') keeps its form (core/call_pattern);
        an invalid pattern gives '' (refused). """
    if is_pattern(call):
        return normalize_pattern(str(call)) or ''
    return str(call or '').strip().upper().split('-')[0]


def _key(port_id, call) -> str:
    return f'{int(port_id)}|{norm_call(call)}'


class CallBlockList:
    def __init__(self, cfg_get, cfg_set, port_ids=None, clock=time.time, own_calls=None):
        """ cfg_get() -> block_list dict (POPT_CFG.get_block_list), cfg_set(dict) (POPT_CFG.set_block_list),
        port_ids() -> configured port ids ('all'), own_calls() -> own calls (base calls are taken; patterns never
        hit them). """
        self._get = cfg_get
        self._set = cfg_set
        self._port_ids = port_ids or (lambda: [])
        self._clock = clock
        self._lock = threading.RLock()
        self._meta = {}
        self.generation = 0
        self.dirty = False
        self._own_fnc = own_calls
        self._own = None            # frozenset of own base calls, None = unknown
        self._wild = {}             # port_id -> (CallPatterns of the wildcard keys, (frozenset of keys, own calls))
        self._built = None          # (generation, clock) of the last rebuild

    # ------------------------------------------------------------------ reading
    def state(self, port_id, call) -> int:
        """ 0 = not blocked, 1 = ignore, 2 = reject (same lookup as ax25Port, plus patterns). """
        return self.match(port_id, call)[0]

    def match(self, port_id, call) -> tuple:
        """ (state, entry): entry is the exact base call or the pattern that blocks, ('0', '') if none.
            Never raises. Exact entries first (dict lookup); patterns only when the port has some. """
        try:
            tab = self._get().get(int(port_id), {})
            base = str(call or '').strip().upper().split('-')[0]
            state = int(tab.get(base, 0) or 0)
            if state:
                return state, base
            wild = self._patterns(int(port_id), tab)
            if wild is None or len(str(call)) > MAX_CALL_LEN:
                return 0, ''
            pattern = wild.match(call)          # never an own call: CallPatterns(protected=own calls)
            if pattern is None or not is_pattern(pattern):
                return 0, ''
            return int(tab.get(pattern, 0) or 0), pattern
        except (TypeError, ValueError, AttributeError) as ex:
            # AP-10 S1: broken block list data (the list is checked when loaded, so a program error).
            # Stays 0 on purpose: 'blocked' for every call of the port would silence the whole port and the
            # sysop on it; a call block is no login gate (the logins have their own locks). Logged instead.
            log_throttled(logger, logging.ERROR, ('sec_call_state', type(ex).__name__),
                          f'Security: call block list unreadable for port {port_id!r}, call counts as not '
                          f'blocked: {ex!r}')
            return 0, ''

    def _patterns(self, port_id: int, tab: dict):
        """ CallPatterns of the wildcard keys of the port, None if it has none or own calls are unknown.
            Rebuilt when the list changed here or every REBUILD_SEC (changes from outside). """
        now = self._clock()
        built = self._built
        if built is None or built[0] != self.generation or not 0 <= now - built[1] < REBUILD_SEC:
            self._rebuild(now)
        ent = self._wild.get(port_id)
        if ent is None or self._own is None:
            return None
        return ent[0]

    def _rebuild(self, now):
        with self._lock:
            own = self._own
            if self._own_fnc is None:
                own = frozenset()
            else:
                try:
                    own = frozenset(str(c).strip().upper().split('-')[0] for c in (self._own_fnc() or ()) if c)
                except Exception as ex:          # keep the last good set; unknown -> patterns hit nothing
                    log_throttled(logger, logging.ERROR, ('sec_call_own', type(ex).__name__),
                                  f'Security: own calls for the block list patterns not readable: {ex!r}')
            wild = {}
            if own is not None:
                for pid, ptab in list((self._get() or {}).items()):
                    keys = [k for k, v in list((ptab or {}).items()) if v and is_pattern(k)][:MAX_PATTERNS]
                    if keys:
                        old = self._wild.get(int(pid))
                        frozen = (frozenset(keys), own)
                        wild[int(pid)] = (old if old is not None and old[1] == frozen
                                          else (CallPatterns(keys, protected=own), frozen))
            self._wild, self._own = wild, own
            self._built = (self.generation, now)

    def list(self) -> list:
        """ [{'port_id', 'call', 'state', 'since', 'until', 'reason', 'source', 'note', 'hits', 'last_hit', 'ips'}] """
        with self._lock:
            ret = []
            for port_id, tab in (self._get() or {}).items():
                for call, state in (tab or {}).items():
                    if not state:
                        continue
                    meta = self._meta.get(_key(port_id, call), {})
                    ent = {'port_id': int(port_id), 'call': call, 'state': int(state),
                           'since': meta.get('since', 0), 'until': meta.get('until', 0),
                           'reason': meta.get('reason', ''), 'source': meta.get('source', 'legacy' if not meta else ''),
                           'note': meta.get('note', ''), 'hits': meta.get('hits', 0),
                           'last_hit': meta.get('last_hit', 0), 'ips': list(meta.get('ips', []))}
                    ret.append(ent)
            return sorted(ret, key=lambda e: (e['call'], e['port_id']))

    def __len__(self):
        return sum(1 for tab in (self._get() or {}).values() for state in (tab or {}).values() if state)

    # ------------------------------------------------------------------ changes
    def _ports(self, ports):
        if ports in (None, 'all', 'ALL', '*'):
            return [int(p) for p in self._port_ids()]
        if isinstance(ports, (int, str)):
            return [int(ports)]
        return [int(p) for p in ports]

    def block(self, call, state=IGNORE, ports='all', duration=None, reason='', source='manual', note='') -> list:
        """ Block call on ports. duration None/0 = without end, else seconds. Returns the port ids. """
        call = norm_call(call)
        state = int(state)
        if not call or state not in STATES:
            return []
        pattern = is_pattern(call)
        now = self._clock()
        until = now + float(duration) if duration else 0
        port_ids = self._ports(ports)
        known = [int(p) for p in self._port_ids()]
        if known:                                   # never create entries for ports that do not exist
            port_ids = [p for p in port_ids if p in known]
        with self._lock:
            cfg = copy.deepcopy(self._get() or {})
            if pattern:         # at most MAX_PATTERNS per port: a port that is full gets no new pattern
                port_ids = [p for p in port_ids if call in cfg.get(p, {}) or
                            sum(1 for k in cfg.get(p, {}) if is_pattern(k)) < MAX_PATTERNS]
            for port_id in port_ids:
                tab = cfg.get(port_id, {})
                tab[call] = state
                cfg[port_id] = tab
                old = self._meta.get(_key(port_id, call), {})
                self._meta[_key(port_id, call)] = {
                    'since': old.get('since', now), 'until': until, 'reason': str(reason)[:300],
                    'source': str(source), 'note': str(note)[:300] or old.get('note', ''),
                    'hits': old.get('hits', 0), 'last_hit': old.get('last_hit', 0), 'ips': old.get('ips', []),
                }
            if port_ids:
                self._set(cfg)
                self._changed()
        return port_ids

    def unblock(self, call, ports='all') -> list:
        call = norm_call(call)
        removed = []
        with self._lock:
            cfg = copy.deepcopy(self._get() or {})
            for port_id in self._ports(ports):
                tab = cfg.get(port_id, {})
                if call in tab:
                    del tab[call]
                    cfg[port_id] = tab
                    removed.append(port_id)
                self._meta.pop(_key(port_id, call), None)
            if removed:
                self._set(cfg)
                self._changed()
        return removed

    def hit(self, port_id, call, ip='', entry=''):
        """ Called by the worker for a 'call_blocked' event (counts, remembers the IP). entry: the pattern that
            blocked (event detail 'pattern'), the hit counts there. """
        key = _key(port_id, entry if entry and is_pattern(entry) else call)
        with self._lock:
            meta = self._meta.get(key)
            if meta is None:
                meta = self._meta[key] = {'source': 'legacy'}
            meta['hits'] = meta.get('hits', 0) + 1
            meta['last_hit'] = self._clock()
            if ip:
                ips = [i for i in meta.get('ips', []) if i != ip]
                meta['ips'] = ([ip] + ips)[:MAX_IPS_PER_CALL]
            self.dirty = True

    def expire(self) -> list:
        """ Remove timed blocks whose end has passed; [(port_id, call)] removed. """
        now = self._clock()
        with self._lock:
            due = [key for key, meta in self._meta.items() if meta.get('until') and meta['until'] <= now]
            if not due:
                return []
            cfg = copy.deepcopy(self._get() or {})
            removed = []
            for key in due:
                port_s, call = key.split('|', 1)
                port_id = int(port_s)
                tab = cfg.get(port_id, {})
                if call in tab:
                    del tab[call]
                    cfg[port_id] = tab
                removed.append((port_id, call))
                del self._meta[key]
            self._set(cfg)
            self._changed()
            return removed

    def _changed(self):
        self.generation += 1
        self.dirty = True

    # ------------------------------------------------------------------ persistence (meta only)
    def meta_to_dict(self) -> dict:
        with self._lock:
            self.dirty = False
            return copy.deepcopy(self._meta)

    def load_meta(self, data: dict):
        with self._lock:
            self._meta = {}
            for key, meta in (data or {}).items():
                if isinstance(meta, dict) and '|' in str(key):
                    port_s, call = str(key).split('|', 1)
                    try:
                        self._meta[_key(int(port_s), call)] = dict(meta)
                    except ValueError:
                        continue
            self.dirty = False
