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
"""
import copy
import logging
import threading
import time

from cfg.log_helpers import log_throttled

logger = logging.getLogger('PoPT')

IGNORE = 1
REJECT = 2
STATES = (IGNORE, REJECT)
STATE_NAMES = {IGNORE: 'ignore', REJECT: 'reject'}
MAX_IPS_PER_CALL = 5


def norm_call(call) -> str:
    """ Block list key: upper case, without SSID. """
    return str(call or '').strip().upper().split('-')[0]


def _key(port_id, call) -> str:
    return f'{int(port_id)}|{norm_call(call)}'


class CallBlockList:
    def __init__(self, cfg_get, cfg_set, port_ids=None, clock=time.time):
        """ cfg_get() -> block_list dict (POPT_CFG.get_block_list), cfg_set(dict) (POPT_CFG.set_block_list),
        port_ids() -> configured port ids ('all'). """
        self._get = cfg_get
        self._set = cfg_set
        self._port_ids = port_ids or (lambda: [])
        self._clock = clock
        self._lock = threading.RLock()
        self._meta = {}
        self.generation = 0
        self.dirty = False

    # ------------------------------------------------------------------ reading
    def state(self, port_id, call) -> int:
        """ 0 = not blocked, 1 = ignore, 2 = reject (same lookup as ax25Port). """
        try:
            return int(self._get().get(int(port_id), {}).get(norm_call(call), 0) or 0)
        except (TypeError, ValueError, AttributeError) as ex:
            # AP-10 S1: broken block list data (the list is checked when loaded, so a program error).
            # Stays 0 on purpose: 'blocked' for every call of the port would silence the whole port and the
            # sysop on it; a call block is no login gate (the logins have their own locks). Logged instead.
            log_throttled(logger, logging.ERROR, ('sec_call_state', type(ex).__name__),
                          f'Security: call block list unreadable for port {port_id!r}, call counts as not '
                          f'blocked: {ex!r}')
            return 0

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
        now = self._clock()
        until = now + float(duration) if duration else 0
        port_ids = self._ports(ports)
        known = [int(p) for p in self._port_ids()]
        if known:                                   # never create entries for ports that do not exist
            port_ids = [p for p in port_ids if p in known]
        with self._lock:
            cfg = copy.deepcopy(self._get() or {})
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

    def hit(self, port_id, call, ip=''):
        """ Called by the worker for a 'call_blocked' event (counts, remembers the IP). """
        key = _key(port_id, call)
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
