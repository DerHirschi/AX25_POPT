"""
PoPT Telnet port (port type 'TELNET'): an AX25Port without radio device – the "mock-up" of a TNC.

Behind the port sit virtual stations (telnet/virtual_l2.py), one per logged in telnet user. They
connect with real AX.25 to the NODE station of the port, so PoPT handles a telnet user exactly
like a radio user: AX25Conn, node CLI (cliNODE), GUI channel, link connections (C), rights.

Threads:
    tasker_port-<id>   AX25Port._port_loop: _rx() / _tx_device(); owns all VirtualStations
    telnet_srv-<id>    TelnetServer: sockets, telnet codec, login, limits, security, access log
The server talks to the port only through submit_*() (a queue) and reserve_call()/release_call()
(short lock). The port talks to sessions only through session.send() / session.end() (thread safe).

Nothing is ever sent "on air": UI frames, beacons, NODES broadcasts and frames for unknown calls
are dropped in _tx_device(). Outgoing connections over this port are refused.
"""
import logging
import queue
import threading
import time

from ax25.ax25Error import AX25DeviceERROR, AX25DeviceFAIL, log_device_fail, fmt_addr
from ax25.ax25Error import fmt_bind   # KOORDINATION>CORE-244: own bind address, loopback plain
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_ports.telnet.config import normalize_telnet_cfg, FIXED_PORT_PARAMS, link_port_allowed, PORT_TYPE
from ax25.ax25_ports.telnet.own_calls import own_call
from ax25.ax25_ports.telnet.virtual_l2 import VirtualStation, CLOSED
from core import qso_secret
from cfg.constant import CLI_TYP_NODE
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from UserDB.rights_manager import TELNET_GUEST_LEVEL

TICK_SEC = 0.2
# T2: port settings the running Telnet port takes over without a restart (reconfigure). Name and monitor
# colours (PortManager PORT_DISPLAY_KEYS) are display only; the station list follows parm_telnet['station']
# and node_station() reads it from POPT_CFG on every login. Everything else -> restart.
RECONFIGURE_LIVE_KEYS = frozenset(('parm_telnet', 'parm_StationCalls', 'parm_PortName',
                                   'parm_mon_clr_tx', 'parm_mon_clr_rx', 'parm_mon_clr_bg'))
LIMITED_MODES = ('guest', 'call')     # logins without password (T6)
MAX_CMDS_PER_LOOP = 200
# a new login of a call whose last link to the node is still ending (DISC/UA, cleanup) waits this long for it:
# a SABM on the old link would get DM ("Node refused the connection") - R42 soak
OPEN_WAIT_SEC = 10.0
OPEN_WAIT_MAX_DATA = 16 * 1024   # input kept while a login waits for the old link of its call
# a link of the node whose virtual station is gone this long is ended by the port: a DISC in the name of the
# station (KOORDINATION>AX25-90, soak R54: a link outlived its station until T1 x N2 ran out)
ORPHAN_SEC = 10.0


def enforce_fixed_params(port_id: int) -> dict:
    """ Fixed AX.25 parameters of the virtual link in POPT_CFG (AX25Conn reads them from there). """
    port_cfg = dict(POPT_CFG.get_port_CFG_fm_id(port_id) or {})
    if not port_cfg:
        return port_cfg
    changed = {key: value for key, value in FIXED_PORT_PARAMS.items() if port_cfg.get(key) != value}
    if changed:
        port_cfg.update(changed)
        POPT_CFG.set_port_CFG_fm_id(port_id, port_cfg)
        logger.info(f'Port {port_id}: Telnet: fixed link parameters set {sorted(changed)}')
    return port_cfg


class TelnetPort(AX25Port):
    is_virtual_port = True          # not a radio port (port selection lists filter this)
    port_kind = PORT_TYPE
    supports_reconnect = True       # a server that gave up is restarted by the port thread (X3b, CLEANUP>TELNET-1)

    def __init__(self, port_id: int, port_handler, server_factory=None):
        enforce_fixed_params(port_id)
        super().__init__(port_id, port_handler)
        self.telnet_cfg = normalize_telnet_cfg(self._port_cfg.get('parm_telnet', {}))
        self._server_factory = server_factory
        self.server = None
        self._cmd_q = queue.SimpleQueue()
        self._stations = {}             # user call -> (VirtualStation, session)
        self._open_wait = {}            # user call -> (session, deadline): old link of the call still ending
        self._open_wait_data = {}       # user call -> [bytes]: typed while waiting, sent once the link opens
        # user call -> (session, bytearray): input the link has no room for yet; the server gets input_done only
        # once the link took it, so a fast client is held back by TCP instead of losing input (R42 bug hunt)
        self._input_backlog = {}
        self._rx_frames = []
        self._next_tick = 0.0
        self._orphans = {}              # link uid -> since when (monotonic) it has no virtual station
        self._reserved = set()          # calls with a login in progress or a session
        self._reserved_lock = threading.Lock()
        self._port_thread_ident = None  # ident of the thread running the port loop (set by _rx)
        self._server_stopped = False
        try:
            self.init()
        except AX25DeviceFAIL:
            log_device_fail(self)

    # ------------------------------------------------------------------ settings (T2)
    def reconfigure(self, new_cfg: dict) -> str:
        """ Saved settings -> running port without a restart if possible (PortManager.apply_port_cfg).
        'new_object': other port type. 'reopen': bind address/TCP port or any other key outside
        RECONFIGURE_LIVE_KEYS changed; nothing is changed then, the caller restarts the port.
        'live': parm_telnet is swapped as a whole dict (the server and the port read telnet_cfg once per
        action, so no lock is needed), the FailLock limits and the access log retention follow,
        _port_cfg becomes new_cfg. Running sessions stay; new values apply to the next login/accept.
        Called in the Tk thread (settings window): never blocks, no socket work. """
        new_cfg = dict(new_cfg or {})
        if new_cfg.get('parm_PortTyp', PORT_TYPE) != PORT_TYPE:
            return 'new_object'
        old_cfg = self._port_cfg or {}
        changed = {key for key in set(old_cfg) | set(new_cfg) if old_cfg.get(key) != new_cfg.get(key)}
        if not changed.issubset(RECONFIGURE_LIVE_KEYS):
            return 'reopen'
        telnet_cfg = normalize_telnet_cfg(new_cfg.get('parm_telnet', {}))
        self.telnet_cfg = telnet_cfg
        server = self.server
        if server is not None:
            try:
                server.security.faillock.configure(telnet_cfg['fail_lock_count'], telnet_cfg['fail_lock_window'],
                                                   telnet_cfg['fail_lock_time'])
                server.access_log.set_retention(telnet_cfg['log_retention'])
            except Exception as ex:
                logger.warning(f'Port {self.port_id}: Telnet reconfigure: {ex}')
        self._port_cfg = new_cfg
        self.portname = new_cfg.get('parm_PortName', self.portname)
        logger.info(f'Port {self.port_id}: Telnet settings taken over live ({sorted(changed)})')
        return 'live'

    # ------------------------------------------------------------------ device
    def init(self):
        if not self._loop_is_running:
            return
        logger.info(f'Port {self.port_id}: Telnet init')
        station = self.node_station()
        if not station:
            logger.error(f"Port {self.port_id}: Telnet: no NODE station configured "
                         f"(station '{self.telnet_cfg.get('station')}')")
            raise AX25DeviceFAIL
        factory = self._server_factory
        if factory is None:
            from ax25.ax25_ports.telnet.telnet_server import TelnetServer
            factory = TelnetServer
        try:
            self.server = factory(self)
            self._server_stopped = False
            self.server.start()
        except OSError as ex:
            logger.error(f'Port {self.port_id}: Telnet: cannot listen on {fmt_bind(self._port_param)}: {ex}')
            self.server = None
            raise AX25DeviceFAIL
        self.device_is_running = True

    def _device_reopen(self):
        """ X3b hook (port thread): the server gave up - end its sessions, start a new server (init()). """
        server = self.server
        if server is not None and not self._server_stopped:
            self._server_stopped = True
            try:
                server.stop()
            except Exception as ex:
                logger.error(f'Port {self.port_id}: Telnet: server stop: {ex}')
        self._end_sessions('error')         # their sockets are closed; logout entries, calls free again
        self.server = None
        self.device_is_running = False
        self.init()

    def close_device(self):
        """ Called from the port manager (any thread) and again by the port thread after its loop ended.
        Sessions are only torn down in the port thread (T15): it owns the virtual stations. """
        self._loop_is_running = False
        server = self.server
        if server is not None and not self._server_stopped:
            self._server_stopped = True
            try:
                server.stop()
            except Exception as ex:
                logger.error(f'Port {self.port_id}: Telnet: server stop: {ex}')
        if self._port_thread_ident in (None, threading.get_ident()):
            self._end_sessions('shutdown')
            access_log = getattr(server, 'access_log', None)
            if access_log is not None:
                access_log.stop()           # flush; the writer starts again with the next entry (T13)
        self.device_is_running = False

    def _end_sessions(self, by: str):
        """ Port thread: every online session ends with a logout entry (T13). """
        server = self.server
        for call, (session, _deadline) in list(self._open_wait.items()):
            self._open_wait.pop(call, None)
            self._open_wait_data.pop(call, None)
            session.end(by)
            self.release_call(call)
        for call, (station, session) in list(self._stations.items()):
            self._stations.pop(call, None)
            self._drop_backlog(call)
            self.release_call(call)
            station.disconnect()
            # the DISC must still reach the node link, else it stays and blocks this call (server restart)
            self._rx_frames.extend(station.take_rx_frames())
            session.end(by)
            if server is not None:
                server.session_ended(session, by, station.rx_bytes, station.tx_bytes)

    def node_station(self) -> str:
        """ The NODE station of this port (decision 1), '' if none is usable. """
        calls = POPT_CFG.get_stationCalls_fm_port(self.port_id)
        wanted = self.telnet_cfg.get('station', '')
        candidates = [wanted] if wanted else list(calls)
        for call in candidates:
            if call not in calls:
                continue
            stat_cfg = POPT_CFG.get_stat_CFG_fm_call(call)
            if stat_cfg.get('stat_parm_cli', '') == CLI_TYP_NODE:
                return call
        return ''

    def link_port_allowed(self, port_id: int, conn=None) -> bool:
        """ May a telnet user cause traffic on port_id (decision 8, T6)?
        conn: the user's connection -> its own rule (guests and access mode 'call' only on guest_link_ports).
        Without conn (caller does not know the user) the guest rule applies as soon as such a user is online. """
        if port_id == self.port_id:
            return False
        if conn is not None:
            guest = self.is_limited_user(conn)
        else:
            guest = any(self._limited_session(session) for _station, session in list(self._stations.values()))
        return link_port_allowed(self.telnet_cfg, port_id, guest=guest)

    @staticmethod
    def _limited_session(session) -> bool:
        return getattr(session, 'mode', '') in LIMITED_MODES

    def is_limited_user(self, conn) -> bool:
        """ True for a guest / access mode 'call' – and for any connection that is not a known session. """
        entry = self._stations.get(str(getattr(conn, 'to_call_str', '') or ''))
        return entry is None or self._limited_session(entry[1])

    def is_guest_user(self, conn) -> bool:
        """ L3: the CLI gives this connection guest rights, never the rights of the claimed call.
        True for a guest login - and for any connection that is not a known session (fail-safe). """
        entry = self._stations.get(str(getattr(conn, 'to_call_str', '') or ''))
        return entry is None or getattr(entry[1], 'mode', '') == 'guest'

    # ------------------------------------------------------------------ server API (any thread)
    def reserve_call(self, call: str) -> bool:
        """ False if the call is already logged in on this port (decision 5) - or if the user DB refuses to hold
        it (is_reserved() tells the two apart). While a call is reserved the user DB creates no entry for it
        (SECURITY>TELNET-10 SOLL-1, USERDB>TELNET-1..4): a guest in internet speed must not leave a permanent
        entry per invented call. Held is the base call, which covers every SSID; an existing entry is used and
        updated as before. """
        with self._reserved_lock:
            if call in self._reserved:
                return False
            if not self._hold_new(call):
                return False
            self._reserved.add(call)
            return True

    def is_reserved(self, call: str) -> bool:
        with self._reserved_lock:
            return call in self._reserved

    def release_call(self, call: str):
        """ Exactly once per reservation: a call that is not reserved (any more) releases nothing. """
        with self._reserved_lock:
            if call not in self._reserved:
                return
            self._reserved.discard(call)
            self._release_new(call)

    def _user_db(self):
        user_db = getattr(getattr(self, '_popt_handler', None), 'userDB', None)
        return user_db if hasattr(user_db, 'hold_new') else None

    def _hold_new(self, call: str) -> bool:
        """ Lock held. False (refuse the login, fail closed) if the user DB says no or raises. """
        user_db = self._user_db()
        if user_db is None:
            return True                 # no user DB on this setup: nothing that could create an entry
        try:
            ok = user_db.hold_new(str(call).split('-')[0]) is True
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('telnet_hold_new', self.port_id, type(ex).__name__),
                          f'Port {self.port_id}: Telnet: user DB hold failed, login refused: {ex!r}')
            return False
        if not ok:
            log_throttled(logger, logging.WARNING, ('telnet_hold_new_full', self.port_id),
                          f'Port {self.port_id}: Telnet: user DB holds no more calls, login refused')
        return ok

    def _release_new(self, call: str):
        user_db = self._user_db()
        if user_db is None:
            return
        try:
            user_db.release_new(str(call).split('-')[0])
        except Exception as ex:
            # the hold falls away after HOLD_NEW_TTL at the latest; until then no entry is created (safe side)
            log_throttled(logger, logging.ERROR, ('telnet_release_new', self.port_id, type(ex).__name__),
                          f'Port {self.port_id}: Telnet: user DB release failed: {ex!r}')

    def session_count(self) -> int:
        return len(self._stations)

    def submit_session(self, session):
        """ Login done: session.call is reserved; connect its virtual station. """
        self._cmd_q.put(('open', session, None))

    def submit_input(self, session, data: bytes):
        self._cmd_q.put(('data', session, bytes(data)))

    def input_in_link(self, session) -> bool:
        """ Server thread (after a client EOF): input of this session is still on its way to the node - kept for
            the link, not sent or not acknowledged yet (KOORDINATION>AX25-91). Reads only; a stale answer only
            delays the next EOF step """
        call = str(getattr(session, 'call', '') or '')
        backlog = self._input_backlog.get(call)
        if (backlog is not None and backlog[0] is session) or call in self._open_wait_data:
            return True
        entry = self._stations.get(call)
        if entry is None or entry[1] is not session:
            return False
        return entry[0].input_in_flight()

    def submit_client_closed(self, session):
        self._cmd_q.put(('close', session, None))

    def prp_transparent(self, call: str) -> bool:
        """ PRP (and other binary protocols) may run on the link of this call: its telnet session has
        TRANSMIT-BINARY in both directions (RFC 856, KOORDINATION>TELNET-23). Port thread. """
        entry = self._stations.get(str(call or '').upper())
        return bool(entry is not None and getattr(entry[1], 'binary', False))

    def get_telnet_sessions(self) -> list:
        """ Snapshot for GUI/CLI (port thread data, copied without lock: values may be 1 loop old). """
        result = []
        for call, (station, session) in list(self._stations.items()):
            result.append(dict(call=call, ip=getattr(session, 'ip', ''), since=getattr(session, 'since', 0.0),
                               state=station.state, rx=station.rx_bytes, tx=station.tx_bytes))
        return result

    # ------------------------------------------------------------------ port thread
    def _handle_cmds(self):
        for _ in range(MAX_CMDS_PER_LOOP):
            try:
                cmd, session, data = self._cmd_q.get_nowait()
            except queue.Empty:
                return
            call = getattr(session, 'call', '')
            if cmd == 'open':
                self._open(session)
            elif cmd == 'data':
                entry = self._stations.get(call)
                waiting = self._open_wait.get(call)
                if entry is not None and entry[1] is session:
                    self._to_station(call, session, data)       # input_done once the link took it
                    continue
                if waiting is not None and waiting[0] is session:
                    # the link is not open yet (old link of the call still ending): keep the input for it,
                    # before it was dropped without a word (R42 login soak, half close); input_done once the
                    # link took it (_open -> _to_station)
                    kept = self._open_wait_data.setdefault(call, [])
                    if sum(len(chunk) for chunk in kept) + len(data) <= OPEN_WAIT_MAX_DATA:
                        kept.append(bytes(data))
                        continue
                    session.send(b'\r*** Input buffer full, input dropped.\r')
                done = getattr(session, 'input_done', None)
                if done is not None:
                    done(len(data))           # back pressure: the server reads again (T3)
            elif cmd == 'close':
                entry = self._stations.get(call)
                if entry is not None and entry[1] is session:
                    entry[0].disconnect()
                waiting = self._open_wait.get(call)
                if waiting is not None and waiting[0] is session:
                    # the client left while its login waited for the old link: nothing was opened
                    self._open_wait.pop(call, None)
                    self._open_wait_data.pop(call, None)
                    session.end('client')
                    self.release_call(call)

    def _to_station(self, call: str, session, data: bytes):
        backlog = self._input_backlog.get(call)
        if backlog is None or backlog[0] is not session:
            self._drop_backlog(call)
            backlog = self._input_backlog[call] = (session, bytearray())
        backlog[1].extend(data)
        self._drain_input(call)

    def _drain_input(self, call: str):
        """ Port thread: move kept input into the link as far as its window buffer has room. """
        session, buf = self._input_backlog[call]
        entry = self._stations.get(call)
        room = entry[0].input_room() if entry is not None and entry[1] is session else -1
        if room < 0:
            self._drop_backlog(call)                    # the link ends: nothing more goes to the node
            return
        size = min(room, len(buf))
        if size:
            entry[0].send_data(bytes(buf[:size]))
            del buf[:size]
            self._input_done(session, size)
        if not buf:
            self._input_backlog.pop(call, None)

    def _drop_backlog(self, call: str):
        session, buf = self._input_backlog.pop(call, (None, b''))
        if session is not None and buf:
            self._input_done(session, len(buf))

    @staticmethod
    def _input_done(session, size: int):
        done = getattr(session, 'input_done', None)
        if done is not None:
            done(size)                                  # back pressure: the server reads again (T3)

    def _open(self, session):
        call = session.call
        node = self.node_station()
        if not node or call in self._stations or own_call(call, node):     # L4: never our own call
            self._open_wait_data.pop(call, None)
            session.end('refused')
            self.release_call(call)
            return
        if call not in self._open_wait and self._old_link(call, node):
            self._open_wait[call] = (session, time.monotonic() + OPEN_WAIT_SEC)
            return
        self._open_wait.pop(call, None)
        station = VirtualStation(
            call, node,
            to_client=session.send,
            on_closed=lambda by, c=call, s=session: self._station_closed(c, s, by),
        )
        self._stations[call] = (station, session)
        station.connect()
        for line in getattr(session, 'queued_lines', []) or []:
            station.send_line(line)
        for chunk in self._open_wait_data.pop(call, []):
            self._to_station(call, session, chunk)      # nothing dropped; input_done once the link took it

    def _old_link(self, call: str, node: str) -> bool:
        """ The node still has a link with this call (the last session of the call is ending). """
        for conn in list(self.connections.values()):
            if getattr(conn, 'uid', '') in (f'{call}:{node}', f'{node}:{call}'):
                return True
        return False

    def _open_waiting(self):
        """ Port thread: open the logins that waited for the old link of their call (gone, or waited enough;
        after OPEN_WAIT_SEC the open goes on as before and the node answers the SABM). """
        node = self.node_station()
        now = time.monotonic()
        for call, (session, deadline) in list(self._open_wait.items()):
            if not node or now >= deadline or not self._old_link(call, node):
                if node and now >= deadline:
                    self._log_old_link(call, node)
                self._open(session)
                self._open_wait.pop(call, None)

    def _log_old_link(self, call: str, node: str):
        """ KOORDINATION>AX25-89: a login opens although the old link of its call is still there (waited
            OPEN_WAIT_SEC) - its SABM may get DM. State of the old link for the cause """
        for conn in list(self.connections.values()):
            if getattr(conn, 'uid', '') in (f'{call}:{node}', f'{node}:{call}'):
                state = getattr(conn, '_l3_state_exec', None)
                since = getattr(state, '_since', None)
                log_throttled(logger, logging.INFO, ('telnet_old_link', self.port_id, call),
                              f'Port {self.port_id}: Telnet: login {call} opens after {OPEN_WAIT_SEC:.0f} s, the '
                              f'old link is still in state {getattr(state, "stat_index", "?")} '
                              f'({type(state).__name__}) for '
                              f'{(time.time() - since) if since else -1:.1f} s, N2 {getattr(conn, "n2", "?")}')

    def _end_orphan_links(self, now: float):
        """ Port thread: a link must not outlive its virtual station. One that has none for ORPHAN_SEC gets a DISC
            in the name of the station (PoPT answers UA into the void and ends the link), every ORPHAN_SEC again """
        orphans = {}
        for conn in list(self.connections.values()):
            call = str(getattr(conn, 'to_call_str', '') or '')
            if not call or call in self._stations or getattr(conn, 'l3_state_id', 0) in (0, 1):
                continue
            uid = str(getattr(conn, 'uid', '') or '')
            since = self._orphans.get(uid, now)
            orphans[uid] = since
            if now - since < ORPHAN_SEC:
                continue
            orphans[uid] = now
            node = str(getattr(conn, 'my_call_str', '') or '') or self.node_station()
            logger.warning(f'Port {self.port_id}: Telnet: link {uid} outlived its station by '
                           f'{now - since:.0f} s (state {getattr(conn, "l3_state_id", "?")}): DISC for it')
            try:
                self._rx_frames.append(VirtualStation(call, node)._frame('DISC', cmd=True, pf=True))
            except Exception as ex:
                logger.error(f'Port {self.port_id}: Telnet: DISC for {uid}: {ex!r}')
        self._orphans = orphans

    def _station_closed(self, call: str, session, by: str):
        entry = self._stations.pop(call, None)
        self._drop_backlog(call)
        self.release_call(call)
        station = entry[0] if entry else None
        if station is not None:
            # last frames (UA for PoPT's DISC, DISC after FRMR) must still reach PoPT
            self._rx_frames.extend(station.take_rx_frames())
        if by == 'refused':
            session.send(b'\r*** Node refused the connection.\r')
        elif by == 'timeout':
            session.send(b'\r*** Node does not answer.\r')
        session.end(by)
        server = self.server
        if server is not None and station is not None:
            server.session_ended(session, by, station.rx_bytes, station.tx_bytes)

    def _rx(self):
        if self._port_thread_ident is None:
            self._port_thread_ident = threading.get_ident()
        server = self.server
        if server is not None and not self._server_stopped and getattr(server, 'failed', ''):
            # the server loop gave up: report it like a lost device, the port loop restarts it with backoff
            raise AX25DeviceERROR(f'Telnet server: {server.failed}', self)
        self._handle_cmds()
        for call in list(self._input_backlog):
            self._drain_input(call)
        if self._open_wait:
            self._open_waiting()
        now = time.monotonic()
        if now >= self._next_tick:
            self._next_tick = now + TICK_SEC
            for station, _session in list(self._stations.values()):
                station.tick(now)
            self._end_orphan_links(now)
        if not self._rx_frames:
            for station, _session in list(self._stations.values()):
                if station.has_rx():
                    self._rx_frames.extend(station.take_rx_frames())
        if not self._rx_frames:
            return None
        buf = RxBuf()
        buf.raw_data = self._rx_frames.pop(0)
        return buf

    def _tx_device(self, frame, tnc_channel=0):
        try:
            to_call = frame.to_call.call_str
        except AttributeError:
            return
        entry = self._stations.get(to_call)
        if entry is None or entry[0].state == CLOSED:
            return      # UI, beacons, NODES, unknown calls: nothing goes "on air"
        entry[0].on_tx_frame(bytes(frame.data_bytes))

    # ------------------------------------------------------------------ AX25Port overrides
    def _new_connection(self, ax25_frame, stat_cfg_fallback: str = ''):
        logger.warning(f'Port {self.port_id}: Telnet port: outgoing connections are not possible')
        return False

    def _update_monitor(self, ax25frame, tx: bool = True):
        if not self.telnet_cfg.get('show_monitor', False):
            return
        conf = self._monitor_conf(ax25frame, tx)
        if not tx:
            self._mask_secret_line(conf)
        self._popt_handler.update_monitor(ax25frame_conf=conf)

    def _mask_secret_line(self, conf: dict):
        """ SECURITY>CORE-152: the monitor sees an RX frame before its connection; a password line the CLI asked
        for (core/qso_secret) is '***' here too - payload and the raw frame, the mark stays for the QSO """
        payload = conf.get('payload')
        if not payload:
            return
        call = conf.get('from_call_str', '')
        for conn in list(self.connections.values()):
            if getattr(conn, 'to_call_str', '') != call:
                continue
            shown = qso_secret.peek(conn, payload)
            if shown is payload or shown == payload:
                return
            raw = conf.get('ax25_raw', b'')
            # the raw frame: header + shown payload; does it not end with the payload, it goes (SECURITY>CORE-158)
            conf['ax25_raw'] = raw[:len(raw) - len(payload)] + shown if raw.endswith(payload) else b''
            conf['payload'], conf['payload_len'] = shown, len(shown)
            return

    def _mh_input(self, ax25frame_conf, tx: bool):
        return      # decision 7: telnet users never appear in the MH list (see access log)

    def _rx_digi_handler(self, ax25_frame):
        return False

    def _rx_UI_handler(self, ax25_frame):
        return False

    def _rx_echo(self, ax25_frame):
        return

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        call = ax25_frame.from_call.call_str
        if call not in self._stations:
            return True         # only our own virtual stations may connect
        ok = super()._rx_new_conn_handler(ax25_frame, digi_call)
        mode = getattr(self._stations[call][1], 'mode', '')
        for conn in list(self.connections.values()):
            if getattr(conn, 'to_call_str', '') != call:
                continue
            # mode of THIS login ('password'/'call'/'guest'): cliBOX proves the call for the first BBS
            # password with it, not with the UserDB entry of today (BBS review P19 S2, R19d NIT 1)
            conn.telnet_login_mode = str(mode or '')
            if mode == 'guest':
                conn.fixed_rights_level = TELNET_GUEST_LEVEL   # L3: travels over local links/aliases
        if ok and getattr(self, '_block_incoming_conn', 0):
            LOG_BOOK.info(f'*** Telnet login of {call} while port {self.port_id} is blocked')
        return ok
