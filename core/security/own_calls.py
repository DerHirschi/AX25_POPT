"""
PoPT security: own calls used by foreign stations - phase O1, measuring only (user N71, KOORDINATION>SECURITY-40).

Two hooks in ax25Port (DEV-AX25, berichte/VORBEREITUNG_O1_CALL_MISSBRAUCH.md):
    oc = get_security().own_calls
    if oc.on: oc.tx(frame, port_id)                 # tx_out, every frame we send
    if oc.on: oc.rx(frame, port_id, port_typ)       # _process_rx_buf, new frames only (after the port group filter)
With the measurement off (default) the hooks cost two attribute reads.

A received frame whose sender is one of our calls is counted as 'foreign use' unless it is
  A1 our own frame heard back (fingerprint of from|to|ctl|pid|info, WITHOUT via/H-bits, sent within echo_window_s),
  A2 within startup_grace_s after the measurement started,
  A3 from a local port type (Telnet, INTERN, TNC emulators),
  A8 a known device (call [+ path], optionally until a time).
A7 shared ports and mesh ports lower the strength. Q7 (base call ours, SSID not registered) only with foreign_ssid.
O1 output: counters and observations in snapshot()['own_call'], one log line per new call|path (again at most once
an hour, else DEBUG). No notices, no events, no popup (that is O2/O3). AXIP hosts are masked (mask_host) already in
the path, so snapshot, CLI, log and the file never hold an IP in clear text.
O1b: while measuring, counters and observations are kept in data/security/own_call.json (engine autosave and stop,
loaded at start or when the measurement is switched on): the measuring week survives restarts.

O2 (user order 21.12., KOORDINATION): with 'warn' on, an observation that reaches MIN_COUNT[kind] within
count_window_s gives ONE notice per call|path in the Security Center (sec.notice, area 'own_call'): 'foreign_use'
(exact own call, strong or medium: "suspicion") or 'foreign_ssid' (base call ours, SSID not registered: "check").
No popup, no PN, no ban; one event own_call_foreign per notice (PRIO 61). The same call|path again: at most
one notice a day (NOTICE_REPEAT_S); the
notices dedup on their key. Weak observations (shared ports, A7) give none. The guard only queues the notices
(port threads); the engine posts them in its tick (take_notices). Whoever had O1 measuring on gets O2 on with it
(normalize: no 'warn' key -> warn = measure). A8 'known device' is the one-click way out (admin.own_call_known).

A4/A5 (PRIO 61): an own call coming back over a foreign path while WE have an outgoing session with it (e.g.
we connect out and the far node digipeats / links back to us) is no foreign use. register_sessions(fnc) with
fnc() -> own calls of the outgoing sessions now ('MD2SAW-3'); read in the worker every SESSION_POLL_SEC. Such
a call (and its SSID as nodes rewrite it, ssid_map: 15-n and/or n+1) is only counted ('own_session') while
the session runs and own_session_grace_s after it was last seen.

Own calls come from providers: register(area, fnc) with fnc() -> iterable of call strings ('MD2SAW', 'MD2SAW-7').
They are read in the worker (refresh), never in a port thread.
"""
import hashlib
import logging
import re
import threading
from collections import OrderedDict

logger = logging.getLogger('PoPT')
# LOGS-3 F4/F5: a provider fails at every refresh (60 s), a broken frame type at every frame -
# one line per key and hour, the suppressed ones are counted in the next line
# (a holder, built at the first error: no `global`, so the module stays pure for the GUI - R63)
_ERR_THROTTLE = {}


def _log_err(level: int, key, msg: str):
    from cfg.log_helpers import Throttle, log_throttled
    throttle = _ERR_THROTTLE.get('t')
    if throttle is None:
        throttle = _ERR_THROTTLE.setdefault('t', Throttle(3600))
    log_throttled(logger, level, key, msg, throttle=throttle)

LOCAL_PORT_TYPES = frozenset(('TELNET', 'INTERN', 'TNC2-EMU', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL'))
MESH_PORT_TYPES = frozenset(('MESHTASTIC', 'MESHCORE'))
CONNECT_FLAGS = frozenset(('SABM', 'SABME'))
LEVELS = ('weak', 'medium', 'strong')
RING_MAX = 2000
SEEN_MAX = 200
KNOWN_MAX = 100
LOG_REPEAT_SEC = 3600
REFRESH_SEC = 60

GUARD_RANGES = {'startup_grace_s': (0, 1800), 'echo_window_s': (10, 600), 'count_window_s': (60, 86400),
                'own_session_grace_s': (0, 3600)}
SSID_MAPS = ('both', '15-n', 'n+1', 'off')     # A5: how nodes rewrite the SSID of an uplink (sketch O2 §3)
SESSION_POLL_SEC = 2.0      # A4: outgoing sessions read in the worker at most this often
SESSIONS_MAX = 256          # A4: own session calls remembered (with their grace)
KNOWN_OLD_DAYS = 90         # setup hint: a 'known' entry without 'until' not hit for this long
# O2: hits of one call|path within count_window_s until a notice comes (sketch O2 §3; a connect at once)
MIN_COUNT = {'direct': 2, 'digi': 2, 'connect': 1}
NOTICE_REPEAT_S = 86400     # the same call|path at most one notice a day while it goes on
PENDING_MAX = 50            # notices queued between two engine ticks
_PRIVATE = ('logged', 'hits', 'noticed')        # per observation, never in the file or the snapshot


def getNew_own_call_guard_cfg() -> dict:
    return {'measure': False, 'warn': False, 'startup_grace_s': 120, 'echo_window_s': 60, 'count_window_s': 600,
            'foreign_ssid': False, 'shared_ports': [], 'known': [], 'own_session_grace_s': 300, 'ssid_map': 'both'}


_BASE_RE = re.compile(r'^[A-Z0-9]{1,6}\Z')


def split_call(call) -> tuple:
    """ 'md2saw-7' -> ('MD2SAW', 7); bad SSID -> None. """
    call = str(call or '').strip().upper()
    if not call:
        return None
    base, _, ssid = call.partition('-')
    if not _BASE_RE.match(base):              # AX.25: 1-6 letters/digits (C7: 'NOT A CALL' is no known device)
        return None
    try:
        ssid = int(ssid) if ssid else 0
    except ValueError:
        return None
    if not 0 <= ssid <= 15:
        return None
    return base, ssid


def call_str(base: str, ssid: int) -> str:
    return f'{base}-{ssid}' if ssid else base


def normalize_guard_cfg(cfg) -> dict:
    new = getNew_own_call_guard_cfg()
    if not isinstance(cfg, dict):
        return new
    for key in ('measure', 'foreign_ssid'):
        if key in cfg:
            new[key] = bool(cfg[key])
    # O2: whoever had the measurement (O1) on gets the notices with it, once; then the stored key counts
    new['warn'] = bool(cfg['warn']) if 'warn' in cfg else new['measure']
    for key, (low, high) in GUARD_RANGES.items():
        try:
            new[key] = int(min(high, max(low, int(cfg.get(key, new[key])))))
        except (TypeError, ValueError):
            pass
    if cfg.get('ssid_map') in SSID_MAPS:
        new['ssid_map'] = cfg['ssid_map']
    ports = []
    for port in cfg.get('shared_ports', []) or []:
        try:
            port = int(port)
        except (TypeError, ValueError):
            continue
        if port not in ports:
            ports.append(port)
    new['shared_ports'] = ports
    known = []
    for ent in cfg.get('known', []) or []:
        if not isinstance(ent, dict) or split_call(ent.get('call')) is None or len(known) >= KNOWN_MAX:
            continue
        try:
            until = float(ent.get('until', 0) or 0)
        except (TypeError, ValueError):
            until = 0.0
        known.append({'call': call_str(*split_call(ent['call'])), 'path': str(ent.get('path', '') or '')[:80],
                      'until': until, 'note': str(ent.get('note', '') or '')[:80]})
    new['known'] = known
    return new


def fingerprint(frame) -> bytes:
    """ Frame identity WITHOUT the via list and its H-bits: a digi that repeats (or rewrites WIDEn-N) keeps it. """
    raw = bytes(getattr(frame, 'data_bytes', b'') or b'')
    head = 7 * (2 + len(getattr(frame, 'via_calls', None) or ()))
    data = '|'.join((str(frame.from_call.call_str), str(frame.to_call.call_str))).encode() + b'|' + raw[head:]
    return hashlib.blake2b(data, digest_size=16).digest()


class NullOwnCalls:
    """ NullSecurity / measurement unavailable: the hooks see on=False and do nothing. """
    on = False

    def tx(self, *args, **kwargs):
        return None

    def rx(self, *args, **kwargs):
        return None

    def register(self, *args, **kwargs):
        return None

    def register_sessions(self, *args, **kwargs):
        return None

    def take_notices(self) -> list:
        return []

    def snapshot(self) -> dict:
        return {'on': False, 'warn': False, 'counts': {}, 'seen': [], 'calls': 0}


class OwnCallGuard:
    def __init__(self, clock, cfg=None):
        self._clock = clock
        self._lock = threading.Lock()
        self._providers = {}
        self._bases = frozenset()
        self._exact = frozenset()
        self._ring = OrderedDict()               # fingerprint -> time sent
        self._seen = OrderedDict()               # 'CALL|path' -> observation
        self.counts = {}
        self.errors = 0
        self._refreshed = None
        self._areas = {}                         # C7: area -> own calls (last refresh)
        self._area_errors = []                   # C7: areas whose provider failed at the last refresh
        self._started = 0.0
        self.cfg = getNew_own_call_guard_cfg()
        self.on = False
        self.warn = False                       # O2: notices in the Security Center
        self._pending = []                      # O2: notices for the engine tick
        self._session_fnc = None                # A4: fnc() -> own calls of outgoing sessions
        self._sessions = {}                     # A4: (base, ssid) -> time last seen in an outgoing session
        self._session_keys = frozenset()        # A4/A5: (base, ssid) incl. mapped SSIDs, still in grace
        self._sessions_read = None
        self._known_hit = {}                    # (call, path) of 'known' -> time last hit (setup hint)
        self.loaded = False                      # O1b: own_call.json read (or found missing/bad)
        self.dirty = False
        self._bad_warned = False
        self.apply_cfg(cfg or {})

    # ------------------------------------------------------------------ config / calls (worker thread)
    def apply_cfg(self, cfg, enabled: bool = True):
        cfg = normalize_guard_cfg(cfg)
        was_on = self.on
        self.cfg = cfg
        self._shared = frozenset(cfg['shared_ports'])
        now = self._clock()
        active = bool((cfg['measure'] or cfg['warn']) and enabled)
        if active and not was_on:
            self._started = now
            self.refresh(now)
        self.on = active
        self.warn = bool(cfg['warn'] and enabled)
        if not self.warn:
            with self._lock:
                self._pending = []

    def register(self, area: str, fnc):
        self._providers[str(area)] = fnc
        self._refreshed = None

    def register_sessions(self, fnc):
        """ A4: fnc() -> own calls of the outgoing sessions now (worker thread, quick, may raise: then the
            sessions seen before keep their grace) """
        self._session_fnc = fnc
        self._sessions_read = None

    def _read_sessions(self, now: float):
        """ A4/A5 (worker): remember the session calls, drop those past the grace, build the key set """
        self._sessions_read = now
        if self._session_fnc is not None:
            try:
                calls = list(self._session_fnc() or ())
            except Exception as ex:
                self.errors += 1
                _log_err(logging.ERROR, ('own_call_sessions', type(ex).__name__),
                         f'Security: own call sessions not readable: {ex!r}')
                calls = []
            for call in calls[:SESSIONS_MAX]:
                parsed = split_call(call)
                if parsed is not None and parsed[0] in self._bases:
                    self._sessions[parsed] = now
        grace = self.cfg['own_session_grace_s']
        self._sessions = {k: t for k, t in self._sessions.items() if now - t <= grace}
        while len(self._sessions) > SESSIONS_MAX:
            self._sessions.pop(min(self._sessions, key=self._sessions.get))
        keys = set()
        mode = self.cfg['ssid_map']
        for base, ssid in self._sessions:
            keys.add((base, ssid))
            if mode in ('both', '15-n'):
                keys.add((base, 15 - ssid))
            if mode in ('both', 'n+1') and ssid < 15:
                keys.add((base, ssid + 1))
        self._session_keys = frozenset(keys)

    def known_old(self, now: float, days: int = KNOWN_OLD_DAYS) -> list:
        """ setup hint: 'known' entries without 'until' not hit for `days` while the guard ran (baseline: the
            start of the guard - hits are not kept over a restart) """
        if not self.on:
            return []
        limit = days * 86400
        out = []
        for ent in self.cfg['known']:
            if ent['until']:
                continue
            last = max(self._known_hit.get((ent['call'], ent['path']), 0.0), self._started)
            if now - last >= limit:
                out.append(ent)
        return out

    def refresh(self, now=None) -> int:
        """ Read the own calls of all providers (worker thread). A failing provider is counted and skipped. """
        now = self._clock() if now is None else now
        self._refreshed = now
        exact = set()
        areas, failed = {}, []
        for area, fnc in list(self._providers.items()):
            try:
                calls = list(fnc() or ())
            except Exception as ex:
                self.errors += 1
                failed.append(area)
                _log_err(logging.ERROR, ('own_call_provider', area), f'Security: own calls of {area!r} failed: {ex!r}')
                continue
            mine = set()
            for call in calls:
                parsed = split_call(call)
                if parsed is not None:
                    exact.add(parsed)
                    mine.add(call_str(*parsed))
            areas[area] = sorted(mine)
        self._areas, self._area_errors = areas, failed     # C7: the directory per area for the GUI tab
        self._exact = frozenset(exact)
        self._bases = frozenset(base for base, _ssid in exact)
        return len(exact)

    def own_calls_now(self, max_age: float = 60.0) -> list:
        """ The own calls ('MD1ABC-3'), read again when older than max_age (the guard may be off: the call block
            list patterns need them anyway, R41 S6). A failing provider is skipped, see refresh(). """
        now = self._clock()
        if self._refreshed is None or not 0 <= now - self._refreshed < max_age:
            self.refresh(now)
        return [call_str(base, ssid) for base, ssid in self._exact]

    def tick(self, now):
        if self.on and (self._refreshed is None or now - self._refreshed >= REFRESH_SEC):
            self.refresh(now)
        if self.on and (self._sessions_read is None or not 0 <= now - self._sessions_read < SESSION_POLL_SEC):
            self._read_sessions(now)

    # ------------------------------------------------------------------ hooks (port threads)
    def _count(self, key: str):
        self.counts[key] = self.counts.get(key, 0) + 1
        self.dirty = True

    def tx(self, frame, port_id=-1):
        try:
            if frame.from_call.call not in self._bases:
                return
            now = self._clock()
            fp = fingerprint(frame)
            with self._lock:
                self._ring[fp] = now
                self._ring.move_to_end(fp)
                while len(self._ring) > RING_MAX:
                    self._ring.popitem(last=False)
        except Exception as ex:
            self.errors += 1
            _log_err(logging.DEBUG, ('own_call_tx', type(ex).__name__), f'Security: own call TX: {ex!r}')

    def rx(self, frame, port_id=-1, port_typ=''):
        try:
            self._rx(frame, int(port_id), str(port_typ or '').upper())
        except Exception as ex:
            self.errors += 1
            _log_err(logging.DEBUG, ('own_call_rx', type(ex).__name__), f'Security: own call RX: {ex!r}')

    def _rx(self, frame, port_id: int, port_typ: str):
        fc = frame.from_call
        if fc.call not in self._bases:
            return
        with self._lock:
            self._count('own_rx')
            if port_typ in LOCAL_PORT_TYPES:                                    # A3
                self._count('local')
                return
            exact = (fc.call, int(fc.ssid)) in self._exact
            if not exact and not self.cfg['foreign_ssid'] and not self.warn:     # Q7 off (O2: shown as 'check')
                self._count('skipped_ssid')
                return
            now = self._clock()
            fp = fingerprint(frame)
            sent = self._ring.get(fp)
            if sent is not None and now - sent <= self.cfg['echo_window_s']:     # A1
                self._count('echo')
                return
            if now - self._started < self.cfg['startup_grace_s']:                # A2
                self._count('grace')
                return
            if (fc.call, int(fc.ssid)) in self._session_keys:                  # A4/A5 our own session
                self._count('own_session')
                return
            caller = call_str(fc.call, int(fc.ssid))
            path, ip = self._path(frame, port_id)
            if self._is_known(caller, path, now):                               # A8
                self._count('known')
                return
            repeated = any(getattr(v, 'c_bit', False) for v in frame.via_calls or ())
            flag = getattr(getattr(frame, 'ctl_byte', None), 'flag', '')
            if flag in CONNECT_FLAGS and split_call(frame.to_call.call_str) in self._exact:
                kind = 'connect'                                                # Q4
            elif repeated:
                kind = 'digi'                                                   # Q2
            else:
                kind = 'direct'                                                 # Q1
            level = 2 if exact else 0
            if port_id in self._shared:                                         # A7
                level = 0
            if port_typ in MESH_PORT_TYPES:
                level = min(level, 1)
            self.dirty = True
            self._count(f'q_{kind}')
            self._count(LEVELS[level])
            key = f'{caller}|{path}'
            ent = self._seen.get(key)
            new = ent is None
            if new:
                ent = {'call': caller, 'path': path, 'port_id': port_id, 'kind': kind, 'level': LEVELS[level],
                       'n': 0, 'first': now, 'last': now, 'logged': 0.0}
                self._seen[key] = ent
                while len(self._seen) > SEEN_MAX:
                    self._seen.popitem(last=False)
            ent.update(n=ent['n'] + 1, last=now, kind=kind)
            if LEVELS.index(LEVELS[level]) > LEVELS.index(ent['level']):
                ent['level'] = LEVELS[level]
            self._seen.move_to_end(key)
            if not exact:
                ent['check'] = True
            if self.warn:
                self._o2(ent, key, exact, level, port_id, now)
            log_now = new or now - ent['logged'] >= LOG_REPEAT_SEC
            if log_now:
                ent['logged'] = now
        if log_now:     # in between nothing (LOGS-3 F6): the count n is in the next line and in the snapshot
            logger.info(f"Security: own call {caller} heard from a foreign path {self._log_path(path, ip)} "
                        f"({kind}, {LEVELS[level]}, {ent['n']}x)" + ('' if self.warn else ' - measuring only'))

    def _o2(self, ent: dict, key: str, exact: bool, level: int, port_id: int, now: float):
        """ O2 (under self._lock): count the hit in the window; queue one notice when MIN_COUNT is reached """
        if port_id in self._shared or (exact and level < 1):
            return                                  # weak (A7 shared port): counted, never a notice
        window = self.cfg['count_window_s']
        hits = [t for t in ent.get('hits', ()) if now - t <= window][-8:]
        hits.append(now)
        ent['hits'] = hits
        if len(hits) < MIN_COUNT.get(ent['kind'], 2) or now - ent.get('noticed', -NOTICE_REPEAT_S) < NOTICE_REPEAT_S:
            return
        ent['noticed'] = now
        ent['over'] = True
        self._count('notices')
        if len(self._pending) >= PENDING_MAX:
            self._count('notices_dropped')
            return
        hop = ent['path'].split('|')[1] if ent['path'].count('|') else ent['path']
        self._pending.append({
            'kind': 'foreign_use' if exact else 'foreign_ssid',
            'severity': 'warn' if exact else 'info',
            'key': f'own_call|{key}',
            'ref': f'owncall:{key}',
            'text_key': f"sec_ntc_own_call_{ent['kind'] if exact else 'ssid'}",
            'args': {'call': ent['call'], 'port': port_id, 'hop': hop, 'path': ent['path'], 'n': ent['n'],
                     'level': ent['level'] if exact else 'check', 'first': ent['first']},
        })

    def take_notices(self) -> list:
        """ O2: the queued notices (engine tick, worker thread) """
        with self._lock:
            out, self._pending = self._pending, []
        return out

    @staticmethod
    def _path(frame, port_id: int) -> tuple:
        hop = 'direct'
        for via in frame.via_calls or ():
            if getattr(via, 'c_bit', False):
                hop = str(via.call_str).upper()
                break
        path = f'p{port_id}|{hop}'
        add = getattr(frame, 'axip_add', None) or ()
        ip = str(add[0]) if add and add[0] else ''
        if ip:
            path += f'|{masked(ip)}'
        return path, ip

    @staticmethod
    def _log_path(path: str, ip: str) -> str:
        return path

    def _is_known(self, caller: str, path: str, now: float) -> bool:
        for ent in self.cfg['known']:
            if ent['call'] != caller:
                continue
            if ent['until'] and ent['until'] < now:
                continue
            if not ent['path'] or ent['path'] == path:
                if len(self._known_hit) < KNOWN_MAX * 2:
                    self._known_hit[(ent['call'], ent['path'])] = now
                else:
                    self._known_hit = {(ent['call'], ent['path']): now}
                return True
        return False

    # ------------------------------------------------------------------ file (O1b, worker thread)
    def to_dict(self) -> dict:
        with self._lock:
            seen = [{k: v for k, v in ent.items() if k not in _PRIVATE} for ent in self._seen.values()]
            return {'version': 1, 'counts': dict(self.counts), 'seen': seen}

    def load_dict(self, data) -> bool:
        """ Merge a stored state (counters add up, observations merge). A bad file: warn once, go on with what we
            have. Returns True if something was taken. """
        self.loaded = True
        if data is None:
            return False
        try:
            if not isinstance(data, dict) or not isinstance(data.get('counts', {}), dict) \
                    or not isinstance(data.get('seen', []), list):
                raise ValueError('wrong structure')
            counts = {str(k)[:30]: int(v) for k, v in data.get('counts', {}).items() if int(v) >= 0}
            seen = []
            for ent in data.get('seen', [])[-SEEN_MAX:]:
                if not isinstance(ent, dict) or split_call(ent.get('call')) is None:
                    continue
                level = ent.get('level') if ent.get('level') in LEVELS else 'weak'
                seen.append({'call': call_str(*split_call(ent['call'])), 'path': str(ent.get('path', ''))[:80],
                             'port_id': int(ent.get('port_id', -1)), 'kind': str(ent.get('kind', ''))[:10],
                             'level': level, 'n': max(0, int(ent.get('n', 0))), 'first': float(ent.get('first', 0)),
                             'last': float(ent.get('last', 0)), 'logged': 0.0,
                             **{k: True for k in ('check', 'over') if ent.get(k)}})
        except (TypeError, ValueError, AttributeError) as ex:
            self.errors += 1
            if not self._bad_warned:
                self._bad_warned = True
                logger.warning(f'Security: own call measuring file not usable ({ex}), counting goes on from here')
            return False
        with self._lock:
            for key, num in counts.items():
                self.counts[key] = self.counts.get(key, 0) + num
            old = OrderedDict((f"{e['call']}|{e['path']}", e) for e in seen)
            for key, ent in self._seen.items():
                if key in old:
                    prev = old[key]
                    ent.update(n=ent['n'] + prev['n'], first=min(ent['first'], prev['first']))
                    if LEVELS.index(prev['level']) > LEVELS.index(ent['level']):
                        ent['level'] = prev['level']
                old[key] = ent
            old = sorted(old.items(), key=lambda kv: kv[1]['last'])[-SEEN_MAX:]
            self._seen = OrderedDict(old)
            self.dirty = True
        return True

    # ------------------------------------------------------------------ view
    def snapshot(self) -> dict:
        with self._lock:
            seen = [{k: v for k, v in ent.items() if k not in _PRIVATE} for ent in reversed(self._seen.values())]
            counts = dict(self.counts)
        return {'on': self.on, 'warn': self.warn, 'measure': bool(self.cfg['measure']), 'since': self._started if self.on else 0, 'counts': counts, 'seen': seen,
                'calls': len(self._exact), 'errors': self.errors,
                # C7 (tab 'Own calls'): directory per area, areas not readable, known devices (A8)
                'areas': {area: list(calls) for area, calls in self._areas.items()},
                'area_errors': list(self._area_errors),
                'known': [dict(ent) for ent in self.cfg['known']]}


def masked(ip: str) -> str:
    try:
        from cfg.log_helpers import mask_host
        return mask_host(ip)
    except Exception:
        return 'host-?'


def popt_providers(popt_cfg) -> dict:
    """ Default providers from the PoPT config: stations, BBS, node, pipes (other areas may add their own). """
    def stations():
        return popt_cfg.get_stat_CFG_keys()

    def bbs():
        call = (popt_cfg.get_BBS_cfg() or {}).get('user', '')
        return [call] if call and call != 'NOCALL' else []

    def node():
        """ the node call, the node alias and the local entries (own PoPT stations as local links: call and
            alias) - all are this station (TESTBBS>KOORDINATION-123: the node alias went to a UDS1 partner as
            'new'). The links are neighbours, never ours. An alias that is no AX.25 call (e.g. '_') is left out
            by refresh() like any other value. """
        routing = popt_cfg.get_routing_cfg() or {}
        out = [routing.get('node_call', ''), routing.get('alias', '')]
        for ent in routing.get('local', None) or ():
            if isinstance(ent, dict):
                out += [ent.get('call', ''), ent.get('alias', '')]
        return [str(c) for c in out if isinstance(c, str) and c.strip()]

    def pipes():
        return [ent.get('pipe_parm_own_call', '') for ent in (popt_cfg.get_pipe_CFG() or {}).values()
                if isinstance(ent, dict) and ent.get('pipe_parm_own_call')]

    return {'stations': stations, 'bbs': bbs, 'node': node, 'pipe': pipes}


def popt_sessions(popt_handler):
    """ A4 provider: own calls of the outgoing AX.25 connections of all ports now (worker thread). Reads the
        ports' connection dicts only (copies), no lock of the connection manager, nothing changed. NET/ROM L4
        sessions come with O2c (DEV-NetRom). """
    def sessions():
        out = []
        ports = getattr(getattr(popt_handler, 'port_manager', None), 'ax25_ports', None) or {}
        for port in list(ports.values()):
            for conn in list((getattr(port, 'connections', None) or {}).values()):
                if conn is None or getattr(conn, 'is_incoming_conn', True):
                    continue                    # unknown direction: not counted as ours (no exception)
                call = getattr(conn, 'my_call_str', '')
                if call:
                    out.append(str(call))
        return out
    return sessions
