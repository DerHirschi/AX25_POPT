"""Real sources of the system schema (DEV-GUI SY3, GUI-37): reads the agreed contracts and turns them into the
inputs dict of gui/schema/model.py. In the core since Fern-S2 order 8 o (KOORDINATION>CORE-78): the query
schema.state (core/ui_port/schema_port.py) gives collect(); gui/schema/sources.py was its home before.

Rules (user N23, contracts in DEV-GUI/STATUS.md):
- read only, core tasker (before: Tk thread), every 2 s while a schema window asks; no DB access, no
  get_all_connections() (renumbers channels), no get_digi_conn() (live dict);
- every source behind getattr/hasattr and its own try/except: a source that is missing or fails gives None,
  and the model shows "no data" for it instead of guessing;
- only the fields the schema shows are copied: no addresses (collect() rows carry 'host' for AXIP/Telnet,
  that field is never taken over).
- GUI-54 (hotfix): the caller never waits for a core lock. Sources that take core locks (connections:
  collect() -> engine.user_rows() holds db.lock) run in a daemon thread of their own, the caller only
  takes their last result. Every other source is timed: one slower than SLOW_S is logged and skipped
  for SKIP_TICKS ticks (its last value is shown meanwhile).
- The core imports nothing of the GUI package (B-0049): the security lines (line_states of the window's
  security model, texts in its language) are built only for a sec_model handed in (the local window);
  schema.state leaves them None.
Tk-free (Python >= 3.8).
"""
import threading
import time
from datetime import datetime
from typing import Callable, Optional

ROUTING_PARTS = ('status', 'peers', 'locks')
SEC_FIELDS = ('service', 'port_id', 'proto', 'level', 'alarm', 'sentence')
APRS_FIELDS = ('igate', 'rf_to_is', 'is_to_rf', 'is_to_rf_locked', 'rf_to_is_pkts', 'is_to_rf_pkts', 'beacon',
               'digi', 'rx_per_min', 'tx_per_min')
LINK_UP = ('up', 'static')
# path tokens of DEV-CLI conn_row (CLI>GUI-1) -> boxes of the schema
PATH_TOKEN = {'digi': 'digi', 'axip': 'security', 'telnet': 'security', 'netrom': 'router', 'local': 'local',
              'host': 'host'}


SLOW_S = 0.05               # a source slower than this in the calling thread is skipped for a while
SKIP_TICKS = 5              # ticks (2 s each) a slow source is skipped
STALE_S = 10.0              # a background source busy for longer: its last value is no longer shown
DIGI_HOLD_S = 10.0          # L2 digi (frame only repeated): box and line stay lit this long after a repeat
DIGI_WINDOW_S = 60.0        # L2 repeated frames and the mode of a port are counted over this window


def _log_warning(text: str):
    try:
        from cfg.logger_config import logger
        logger.warning(text)
    except Exception:
        pass


class Background:
    """One source in a daemon thread of its own (GUI-54). get() never waits: it starts a run when none is
    busy and returns the last finished value; a run that hangs (core lock) blocks only its own thread."""

    def __init__(self, name: str, fnc: Callable, mono: Callable[[], float] = time.monotonic,
                 start: Optional[Callable] = None):
        self._name = name
        self._fnc = fnc
        self._mono = mono
        self._start = start or self._thread
        self._lock = threading.Lock()
        self._busy_since: Optional[float] = None
        self._value = None
        self._warned = False

    def _thread(self, target):
        threading.Thread(target=target, name=f'PoPT-Schema-{self._name}', daemon=True).start()

    def get(self):
        with self._lock:
            busy = self._busy_since
            if busy is None:
                self._busy_since = self._mono()
            value = self._value
        if busy is None:
            self._start(self._run)
            with self._lock:
                return self._value      # a thread is not done yet: still the last value
        if self._mono() - busy > STALE_S:
            if not self._warned:
                self._warned = True
                _log_warning(f'System schema: source {self._name} busy for more than {STALE_S:.0f} s')
            return None             # "no data" rather than an old picture
        return value

    def _run(self):
        value = _safe(self._fnc)
        with self._lock:
            self._value = value
            self._busy_since = None
            self._warned = False


def _as_count(value) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _safe(fnc: Callable, *args):
    try:
        return fnc(*args)
    except Exception as ex:     # a source must never break the window; the box shows "no data"
        _log_source_error(fnc, ex)
        return None


def _log_source_error(fnc: Callable, ex: Exception):
    """ A failing source shows "no data" for good; without a log line nobody learns why (a renamed core
        method, a KeyError in the source). Once a minute per source and error type. """
    name = getattr(fnc, '__qualname__', None) or type(fnc).__name__
    try:
        import logging
        from cfg.logger_config import logger
        from cfg.log_helpers import log_throttled
        log_throttled(logger, logging.WARNING, ('schema_source', name, type(ex).__name__),
                      f'System schema: source {name} failed: {ex!r}', exc_info=True)
    except Exception:
        pass


def _call(obj, name: str, *args):
    fnc = getattr(obj, name, None)
    return fnc(*args) if callable(fnc) else None


def gui_cfg_facts() -> Optional[dict]:
    """ PRIO 133 b: what the system schema shows of the remote GUI listener while it is off - its switch, port,
    TLS (certificate and key set), reachable from this computer only, system access (gui.remote_system). No
    address, no file name (leak rule of schema.state). None when the web config is not readable """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get('gui')
    except Exception:       # noqa: BLE001 - the box then says only what web.status says
        return None
    if not isinstance(gui, dict):
        return None
    host = str(gui.get('host') or '127.0.0.1').strip('[]').lower()
    return {'enabled': gui.get('enabled') is True, 'port': gui.get('port'),
            'tls': bool(gui.get('tls_cert') and gui.get('tls_key')),
            'loopback': host in ('localhost', '::1') or host.startswith('127.'),
            'remote_system': gui.get('remote_system') is True}


class SchemaSources:
    def __init__(self, core, cfg=None, clock: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.perf_counter, start: Optional[Callable] = None):
        self._core = core
        self._cfg = cfg
        self._clock = clock
        self._mono = mono
        self._skip = {}             # source -> ticks it is still skipped
        self._last = {}             # source -> its last value
        self._digi_hist = {}        # port id -> {'tx': [(mono, frames tx)], 'l2': mono, 'l3': mono} (L2 digi activity)
        self._conns_bg = Background('conns', self._conns, start=start)
        self._converse_bg = Background('converse', self._converse, start=start)     # takes the partner lock

    def _timed(self, key: str, fnc: Callable, *args):
        """Run a source in the calling thread; slower than SLOW_S: warn and skip it for SKIP_TICKS ticks (GUI-54)."""
        left = self._skip.get(key, 0)
        if left > 0:
            self._skip[key] = left - 1
            return self._last.get(key)
        t0 = self._mono()
        value = _safe(fnc, *args)
        took = self._mono() - t0
        if took > SLOW_S:
            self._skip[key] = SKIP_TICKS
            _log_warning(f'System schema: source {key} took {took * 1000:.0f} ms, skipped for {SKIP_TICKS} ticks')
        self._last[key] = value
        return value

    # ---------------------------------------------------------------- all
    def collect(self, sec_snap: Optional[dict] = None, sec_model=None) -> dict:
        """sec_snap: the security snapshot the security window already has (SY4 tab); else read here.
        sec_model: the module with line_states/system_state (the window's security model); None: no lines"""
        core = self._core
        timed = self._timed
        sec = timed('security', self._security, sec_snap, sec_model) or (None, None)
        ports_raw = timed('port_objects', self._port_objects) or {}
        digi = timed('digi', self._digi, ports_raw)
        stat = timed('port_stat', self._port_stat)
        ts = getattr(stat, 'ts', None) if stat is not None else None
        engine = _safe(lambda: core.get_routing_engine())
        return {
            'ts': float(ts) if isinstance(ts, (int, float)) else self._clock(),
            'host': timed('host', self._host, engine),
            'ports': timed('ports', self._ports, ports_raw, stat, digi),
            'conns': self._conns_bg.get(),          # core lock (user_rows): never in the calling thread
            'router': timed('router', self._router, engine),
            'security': sec[0],
            'security_state': sec[1],
            'local': timed('local', self._local, engine),
            'digi': digi,
            'rx_echo': timed('rx_echo', self._rx_echo),
            'telnet': None,
            'mcast': timed('mcast', self._mcast),
            'aprs': timed('aprs', self._aprs),
            'bbs': timed('bbs', self._bbs),
            'web': timed('web', self._web),             # status(): one short lock, no I/O (DEV-Web)
            'converse': self._converse_bg.get(),
            # PRIO 133 (user): the further IP services, one box each in the IP column - only state and numbers
            # (leak rule); a part without source stays out (the box then is not drawn, nothing guessed).
            # 'ftp' (145/148, DEV-FileTransfer), 'prp' (104/106, DEV-PRP), 'fs' (FS/PACSAT) come from their owners
            'mqtt': timed('mqtt', self._mqtt),
            'ip_srv': timed('ip_srv', self._ip_srv),
        }

    # ---------------------------------------------------------------- host, ports
    def _port_objects(self) -> dict:
        ports = dict(getattr(self._core.port_manager, 'ax25_ports', {}) or {})
        # a multi-channel slave has the port type of its master: no box of its own (AX25>GUI-1)
        return {pid: p for pid, p in ports.items() if p is not None and not _call(p, 'is_multi_ch_slave')}

    def _port_stat(self):
        hub = self._core.get_statistics()
        # max_age 1.5 s at a 2 s tick: a fresh snapshot each time (STATISTIK>GUI-12)
        return hub.snapshot('ports', max_age=1.5) if hub is not None else None

    def _host(self, engine) -> dict:
        call = ''
        if engine is not None:
            call = str(getattr(engine, 'node_call', '') or '')
        if not call and self._cfg is not None:
            sysop = _call(self._cfg, 'get_stat_CFGs_by_typ') or {}
            call = next(iter(sysop), '')
        start = _call(self._core, 'get_stat_timer')
        uptime = (datetime.now() - start).total_seconds() if isinstance(start, datetime) else None
        return {'call': call, 'running': True, 'uptime': uptime}

    @staticmethod
    def _ports(ports: dict, stat, digi: Optional[dict] = None) -> list:
        counters = {}
        if stat is not None:
            counters = dict((getattr(stat, 'state', None) or {}).get('ports') or {})
        out = []
        for pid in sorted(ports, key=str):
            port = ports[pid]
            dport = ((digi or {}).get('ports') or {}).get(pid) or {}
            cnt = counters.get(str(pid)) or {}
            out.append({'id': pid, 'typ': str(getattr(port, 'port_typ', '') or ''),
                        'name': str(getattr(port, 'portname', '') or ''),
                        'running': bool(getattr(port, 'device_is_running', False)),
                        'digi': bool(dport),                            # digi traffic in the last minute
                        'digi_active': bool(dport.get('active')),        # ... and now (L3 link or recent L2)
                        'rx_bytes': cnt.get('rx_bytes'), 'tx_bytes': cnt.get('tx_bytes')})
        return out

    # ---------------------------------------------------------------- connections (DEV-CLI collect)
    def _conns(self) -> list:
        from cli.cli_user_collect import collect
        peers = routing_peers(_safe(lambda: self._core.get_routing_engine()))
        conv = converse_uids(_call(self._core, 'get_loConverse'))
        return [conn_input(row, peers, conv) for row in collect(self._core) or ()]

    # ---------------------------------------------------------------- routing, local, digi
    @staticmethod
    def _router(engine) -> Optional[dict]:
        if engine is None:
            return None
        engine.want_snapshot(*ROUTING_PARTS)
        snap = engine.latest_snapshot()
        if not snap or 'status' not in snap:
            return None             # the worker publishes at most 1/s: first tick "no data"
        status = snap['status']
        peers = list(snap.get('peers') or [])
        return {'enabled': bool(status.get('enabled')), 'links': len(peers),
                'links_up': sum(1 for p in peers if p.get('link_state') in LINK_UP),
                'nodes': status.get('num_nodes', 0), 'circuits': status.get('num_circuits', 0),
                'locks': lock_counts(snap.get('locks'))}

    def _local(self, engine) -> Optional[dict]:
        if engine is None or not hasattr(engine, 'local_stations'):
            return None
        stations = [s for s in engine.local_stations() or () if s.get('enabled', True)]
        sessions = list((getattr(self._core.connection_manager, 'l4_sessions', {}) or {}).values())
        opened = sum(1 for s in sessions
                     if getattr(s, 'is_local_link', False) and getattr(s, 'cli_uplink', False))
        return {'stations': len(stations), 'open': opened}

    def _digi(self, ports: dict) -> Optional[dict]:
        """digi_snapshot() of the ports (DEV-AX25). L3 (managed digi): its links ('active', 'routes'). L2 (frame
        only repeated, H bit): the port counts every frame sent from its digi buffer (frames['tx']); the
        managed digi's own links do not go through that buffer. From the counter: repeated frames of the last
        DIGI_WINDOW_S, lit for DIGI_HOLD_S after a repeat, and the mode of each port (L2, L3, L2+L3)."""
        now = self._mono()
        snaps = {pid: _safe(p.digi_snapshot) for pid, p in ports.items() if hasattr(p, 'digi_snapshot')}
        snaps = {pid: s for pid, s in snaps.items() if isinstance(s, dict)}
        if not snaps:
            return None
        out_ports = {}
        for pid, s in snaps.items():
            h = self._digi_hist.setdefault(pid, {'tx': [], 'l2': None, 'l3': None})
            tx = _as_count(((s.get('frames') or {}).get('tx')))
            hist = h['tx']
            if tx is not None:
                if hist and tx < hist[-1][1]:
                    hist.clear()                        # port restarted: counter from 0
                if hist and tx > hist[-1][1]:
                    h['l2'] = now
                hist.append((now, tx))
                while len(hist) > 1 and hist[1][0] <= now - DIGI_WINDOW_S:
                    hist.pop(0)
            l3 = int(s.get('active') or 0)
            if l3:
                h['l3'] = now
            l2_min = hist[-1][1] - hist[0][1] if len(hist) > 1 else 0
            recent_l2 = h['l2'] is not None and now - h['l2'] <= DIGI_HOLD_S
            mode = '+'.join(k for k, t in (('L2', h['l2']), ('L3', h['l3']))
                            if t is not None and now - t <= DIGI_WINDOW_S)
            if mode:
                out_ports[pid] = {'mode': mode, 'l2_min': l2_min, 'l3': l3, 'active': bool(l3 or recent_l2)}
        for pid in list(self._digi_hist):
            if pid not in snaps:
                del self._digi_hist[pid]
        return {'active': sum(int(s.get('active') or 0) for s in snaps.values()),
                'routes': [r for s in snaps.values() for r in s.get('routes') or ()],
                'l2_min': sum(p['l2_min'] for p in out_ports.values()),
                'l2_active': any(p['active'] and p['l2_min'] for p in out_ports.values()),
                'ports': out_ports, 'cfg_mode': self._digi_cfg_mode()}

    def _digi_cfg_mode(self) -> Optional[str]:
        """Mode of the enabled digi stations: 'L3' (managed), 'L2' (simple), 'L2+L3', '' none (from the config);
        None: no config to ask (the model then does not switch the box off)."""
        if self._cfg is None:
            return None
        cfg = _call(self._cfg, 'get_digi_CFG')
        kinds = set()
        for station in (cfg or {}).values() if isinstance(cfg, dict) else ():
            if isinstance(station, dict) and station.get('digi_enabled'):
                kinds.add('L3' if station.get('managed_digi', True) else 'L2')
        return '+'.join(sorted(kinds))

    def _rx_echo(self) -> Optional[dict]:
        """RX-Echo rules as they run (PortManager.rx_echo: rx_echo[dst].rx_ports[src] = calls), copied - the
        port threads read the dicts, a port start rebinds them. No core snapshot exists yet (PRIO 31)."""
        manager = self._core.port_manager
        echo = getattr(manager, 'rx_echo', None)
        if echo is None:
            return None
        rules = []
        for dst, var in list(dict(echo).items()):
            for src, calls in list(dict(getattr(var, 'rx_ports', None) or {}).items()):
                rules.append((src, dst, tuple(str(c) for c in calls or ())))
        return {'on': bool(getattr(manager, 'rx_echo_on', False)), 'rules': sorted(rules, key=lambda r: r[:2])}

    # ---------------------------------------------------------------- security (DEV-Security, SY4)
    def _security(self, snap: Optional[dict], sec_model=None):
        if sec_model is None or not hasattr(sec_model, 'line_states'):
            return None
        if snap is None:
            security = _call(self._core, 'get_security')
            snap = _call(security, 'snapshot')
        snap = snap or {}            # empty: every line 'empty' with "not running" (SECURITY>GUI-4)
        cfg = _call(self._cfg, 'get_CFG_by_key', 'security') if self._cfg is not None else None
        # only what the schema shows: 'local' (address:port) is left out
        lines = [{key: x.get(key) for key in SEC_FIELDS} for x in sec_model.line_states(snap, cfg or {})]
        state = _safe(sec_model.system_state, snap) if hasattr(sec_model, 'system_state') else None
        return lines, state

    # ---------------------------------------------------------------- MCast, BBS (contracts, hasattr)
    def _mqtt(self) -> Optional[dict]:
        """ PRIO 107 MqttService.status(): its state and counters, never the broker """
        svc = getattr(self._core, '_mqtt', None)
        st = _call(svc, 'status')
        if not isinstance(st, dict):
            return None
        return {'state': str(st.get('state') or 'off'), 'sent': st.get('sent'), 'dropped': st.get('dropped'),
                'queued': st.get('queued')}

    @staticmethod
    def _ip_srv() -> Optional[dict]:
        """ PRIO 105 servers over the NET/ROM IP (core/routing/ip/ip_servers.state): how many are switched on,
        listen, wait or failed - counts only (the state itself holds addresses) """
        try:
            from core.routing.ip import ip_servers
            st = ip_servers.state()
        except Exception:       # noqa: BLE001 - no routing IP: no box
            return None
        if not isinstance(st, dict) or 'error' in st:
            return None
        servers = st.get('servers') or {}
        states = [str(li.get('state', '')) for li in st.get('listeners') or [] if isinstance(li, dict)]
        return {'on': sum(1 for v in servers.values() if isinstance(v, dict) and v.get('on')),
                'listening': states.count(ip_servers.LISTENING), 'waiting': states.count(ip_servers.WAITING),
                'error': states.count(ip_servers.ERROR), 'kernel': bool(st.get('kernel_enabled'))}

    def _mcast(self) -> Optional[dict]:
        server = _call(self._core, 'get_mcast_server')
        snap = _call(server, 'mcast_snapshot')
        return dict(snap) if isinstance(snap, dict) else None

    def _aprs(self) -> Optional[dict]:
        """DEV-APRS aprs_state() (APRS>GUI-3): read-only mapping, None = no data."""
        state = _call(_call(self._core, 'get_aprs_ais'), 'aprs_state')
        if state is None:
            return None
        return {key: state.get(key) for key in APRS_FIELDS if key in state}

    def _bbs(self) -> Optional[dict]:
        state = _call(_call(self._core, 'get_bbs'), 'fwd_state')
        return dict(state) if isinstance(state, dict) else None

    @staticmethod
    def _web() -> Optional[dict]:
        """DEV-Web status() per area; not started yet (or never switched on) = every area off, not 'no data'."""
        try:
            from web import service
        except ImportError:
            return None
        svc = service.get_web_service()
        if svc is None:
            areas = {area: {'running': False, 'problem': 'off'} for area in service.AREAS}
        else:
            areas = {area: dict(st) for area, st in svc.status().items()}
        return {'areas': areas, 'sys_available': bool(getattr(service, 'SYS_AVAILABLE', True)),
                'gui_cfg': gui_cfg_facts()}

    def _converse(self) -> Optional[dict]:
        """DEV-Converse host_status() and the number of participants (a count, no calls)."""
        conv = _call(self._core, 'get_loConverse')
        state = _call(conv, 'host_status')
        if not isinstance(state, dict):
            return None
        out = dict(state)
        count = _call(conv, 'get_participant_count')
        if isinstance(count, int):
            out['participants'] = count
        out.update(converse_details(_call(conv, 'snapshot'), _call(conv, 'link_rows')))
        rows = _call(conv, 'user_rows')
        if isinstance(rows, list):          # PRIO 48: users in the converse over the BBS web page (bridge 'web')
            out['web'] = sum(1 for r in rows if isinstance(r, dict) and r.get('via') == 'web')
        return out


def converse_details(snap, rows) -> dict:
    """PRIO 47: what the converse box shows besides the host status, from DEV-Converse snapshot() and
    link_rows() (counts and partner names only, no user texts, no calls of users):
    users (local participants), remote (users at the partners), channels (open channels),
    partners [{'name', 'call', 'state', 'locked', 'reason', 'remote'}] (state as link_rows: idle | connecting | up
    | off | held). A missing or broken source leaves its keys out (the box shows what it had before)."""
    out = {}
    if isinstance(snap, dict):
        users, remote, channels = snap.get('users'), snap.get('remote_users'), snap.get('channels')
        if isinstance(users, list):
            out['users'] = len(users)
        if isinstance(remote, list):
            out['remote'] = len(remote)
        if isinstance(channels, list):
            out['channels'] = len(channels)
    if isinstance(rows, list):
        per_link = {}
        for r in (snap or {}).get('remote_users') or () if isinstance(snap, dict) else ():
            if isinstance(r, dict):
                per_link[r.get('via')] = per_link.get(r.get('via'), 0) + 1
        out['partners'] = [{'name': str(r.get('name', '')), 'call': str(r.get('call', '')),
                            'state': str(r.get('state', '')), 'locked': bool(r.get('locked')),
                            'reason': str(r.get('reason') or ''), 'remote': per_link.get(r.get('name'), 0)}
                           for r in rows if isinstance(r, dict)]
    return out


def lock_counts(locks) -> Optional[dict]:
    """PRIO 10 (P10-4): number of locks per kind of the snapshot part 'locks' (DEV-NetRom core/routing/locks.py):
    {'E': export, 'T': transit, 'R': blocked ways, 'P': ways on probation}; None while the part is not there."""
    if not isinstance(locks, dict):
        return None
    out = {'E': 0, 'T': 0, 'R': 0, 'P': 0}
    letter = {'export': 'E', 'transit': 'T', 'route': 'R', 'penalty': 'P'}
    for entry in locks.get('entries') or ():
        key = letter.get(entry.get('kind') if isinstance(entry, dict) else None)
        if key:
            out[key] += 1
    return out


def routing_peers(engine) -> set:
    """(CALL, port_id) of the routing links in the last routing snapshot (no lock, no wait); empty without one.
    A connection to or from such a neighbour is a routing link, never a user at the CLI (R34 user report)."""
    snap = _safe(lambda: engine.latest_snapshot()) if engine is not None else None
    out = set()
    for p in (snap or {}).get('peers') or ():
        call = str(p.get('call', '') or '').upper()
        if call:
            out.add((call, p.get('port_id')))
    return out


def converse_uids(conv) -> set:
    """ GUI-2-115: uids of the connections that are converse host links (LocalConverse.link_connections) """
    fnc = getattr(conv, 'link_connections', None) if conv is not None else None
    try:
        conns = fnc() if callable(fnc) else ()
    except Exception as ex:     # noqa: BLE001 - a converse that cannot answer: no link marked, the rest stays
        _log_warning(f'System schema: converse links not readable: {ex!r}')
        return set()
    return {str(getattr(c, 'uid', '') or '') for c in conns or ()} - {''}


def map_path(tokens, bbs: bool = False, link: bool = False, converse: bool = False) -> list:
    """DEV-CLI path tokens -> schema boxes, ending at the stage the connection serves.
    The token 'host' comes for the sysop terminal and for outgoing connections without a user (link setup,
    forward, beacon): the host itself serves them, not the CLI. link: a routing link, it ends at the router.
    converse: a converse host link (GUI-2-115), it ends at CONVERSE."""
    out = []
    for tok in tokens or ():
        tok = str(tok)
        node = tok if tok.startswith('port:') else PATH_TOKEN.get(tok)
        if node and (not out or out[-1] != node):
            out.append(node)
    if not out or 'digi' in out:        # digipeated: port -> digi (-> port), no stage of this host
        return out
    if out == ['router']:               # a NET/ROM circuit that ends here: a user at the node (R34)
        return out + ['host', 'converse' if converse else ('bbs' if bbs else 'cli')]
    if out[-1] not in ('router', 'local'):
        served_by_host = 'host' in out
        if not served_by_host:
            out.append('host')
        if converse:
            out.append('converse')
        elif link:
            out.append('router')
        elif bbs:
            out.append('bbs')
        elif not served_by_host:
            out.append('cli')
    return out


def conn_input(row: dict, peers: Optional[set] = None, converse: Optional[set] = None) -> dict:
    """One collect() row -> the connection row of the model. Remote call: 'up', for an outgoing connection
    without uplink 'target' (DEV-CLI conn_row). Addresses ('host') are never copied. converse: uids of the
    converse host links (GUI-2-115) - their path ends at CONVERSE."""
    outgoing = row.get('state') == 'out'
    out = {'kind': row.get('kind', ''), 'port': row.get('port'), 'time': row.get('time'),
           'dst': str((row.get('target') if outgoing else row.get('up')) or ''),
           'rx_bytes': row.get('rx_bytes'), 'tx_bytes': row.get('tx_bytes'), 'rtt': row.get('rtt'),
           'digi': bool(row.get('digi')), 'bbs': bool(row.get('bbs')),
           'link': bool(row.get('calls')) and not row.get('digi') and not outgoing}
    if row.get('uid'):
        out['uid'] = str(row['uid'])
    out['outgoing'] = outgoing
    out['terminal'] = row.get('target') == 'Term'      # cli_user_collect.TERMINAL: the sysop's own terminal
    remote = str((row.get('target') if outgoing else row.get('up')) or '').upper()
    # routing link (link setup out, or the neighbour in): never a user at the CLI, ends at the router
    out['routing_link'] = bool(peers) and out['kind'] == 'l2' and not out['digi'] and not out['bbs'] \
        and (remote, row.get('port')) in peers
    out['converse_link'] = bool(converse) and str(row.get('uid') or '') in converse
    if out['converse_link']:
        out['routing_link'] = False     # a converse link to a neighbour's host: not the router's own line
    if row.get('path'):
        out['path'] = map_path(row['path'], out['bbs'], link=out['routing_link'], converse=out['converse_link'])
    return out
