"""
TCP server of a PoPT Telnet port: thread 'telnet_srv-<port>' (sockets, telnet codec, login,
limits, security, access log) and thread 'telnet_auth-<port>' (password hashes, user DB lookup).

The port thread is never blocked: the server hands logged in sessions and input lines to the
port through TelnetPort.submit_*(); the port sends output through TelnetSession.send() (lock +
buffer) and ends sessions with TelnetSession.end().

Session life:  accept -> (limits, ban, FailLock) -> login dialog -> auth worker -> reserve call
               -> port.submit_session() -> virtual station connects the NODE station -> online
               -> client closes / PoPT disconnects / idle timeout -> logout (access log)
"""
import hashlib
import logging
import math
import queue
import selectors
import socket
import threading
import time

from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet import own_calls
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog, safe_text, MAX_CALL_LEN
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, ip_group
from ax25.ax25_ports.telnet.telnet_login import LoginMachine, DONE, CLOSED, AUTH_WAIT
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, LineEditor, encode_output, MAX_LINE_LEN, IAC, NOP
from cfg.log_helpers import Throttle, log_throttled, mask_host
from cfg.logger_config import logger, LOG_BOOK
from fnc.socket_fnc import set_listen_reuse
from ax25.ax25Error import fmt_addr
from ax25.ax25Error import fmt_bind   # KOORDINATION>CORE-244: own bind address, loopback plain

SELECT_SEC = 0.05
RECV_SIZE = 4096
MAX_OUT_BUF = 512 * 1024       # output for one slow client; more -> the session is ended
FLUSH_TIMEOUT = 5.0            # seconds to send the rest before closing
# R83 (Mac M4): a client that never reads - not one byte of the output went out for this long: the session is ended
# (end_by 'stalled'). MAX_OUT_BUF alone is not enough: the server pauses reading the input of a busy session, so no
# new output comes; with the large send buffers of macOS the buffer limit was never reached and the session hung
SEND_STALL_S = 120.0
COUNT_SEC = 1.0                # security traffic counter interval
MAX_INPUT_QUEUED = 64 * 1024   # input handed to the port but not processed yet: above -> stop reading (T3)
RESUME_INPUT = 16 * 1024       # ... read again below this
LISTEN_BACKLOG = 16
# TCP keepalive: a client that vanished without FIN (WLAN/router gone) is found after about
# KEEPALIVE_IDLE + KEEPALIVE_INTVL * KEEPALIVE_CNT seconds (4 min) instead of the idle timeout (or never with
# idle_timeout 0); until then its call stays logged in and the user cannot log in again (one login per call).
KEEPALIVE_IDLE = 120
KEEPALIVE_INTVL = 30
KEEPALIVE_CNT = 4
ACCEPT_PAUSE = 1.0             # accept() failed (e.g. EMFILE): stop listening this long, no busy loop
ACCEPT_LOG_SEC = 60.0          # ... and log it at most once per this time
LOOP_ERROR_MAX = 20           # errors in a row outside a session (select, counters): the server gives up and the
                               # port restarts it (X3b device restart, CLEANUP>TELNET-1 L1)
SHUTDOWN_SEND_SEC = 0.5        # stop: goodbye to one client at most this long ...
SHUTDOWN_TOTAL_SEC = 1.5       # ... and to all of them together (inside stop()'s join of 3 s)

LOGIN = 'login'
ONLINE = 'online'
CLOSING = 'closing'

# correct credentials, but no session possible: access log only, no FailLock / security report
NOT_A_LOGIN_FAIL = ('busy', 'no_node', 'wait', 'full')     # 'wait': no report, a stranger must not extend the wait
MSG_WAIT = 'Too many failed logins, try again in {secs} s.'
MSG_WAIT_LATER = 'Too many failed logins, try again later.'
WAIT_SHOW_MAX = 60             # longer waits are shown without the number

MSG_BUSY = 'Too many connections, try again later.'
# PRIO 105 (doc/protokolle/SERVER_NETROM_IP.md §6): the second listener on the NET/ROM IP (popt0 host side)
MSG_RADIO_PLAIN = '*** Over radio: password and text go in plain text, readable by anyone. No sysop login.'
_NR_LISTEN = object()       # selector data of the second listener


def _via(radio: bool) -> str:
    """ the via mark of the security reports of a session (SERVER_NETROM_IP.md §5a) """
    return 'netrom_ip' if radio else ''
MSG_ALREADY = 'Already connected.'
MSG_IDLE = '*** Idle timeout. Bye.'
MSG_REVOKED = '*** Telnet access withdrawn. Bye.'
# T7 (R42 rights hunt): an online session is checked against the telnet access of its call - every
# ACCESS_CHECK_SEC and before input (at most every ACCESS_CHECK_INPUT_SEC). Mode off, password removed or
# replaced, access narrowed, user DB block, call block list, guest login switched off: the session ends.
# A check in the server catches every way the access changes (GUI, console, import, wizard, remote).
ACCESS_CHECK_SEC = 2.0
ACCESS_CHECK_INPUT_SEC = 0.5
MSG_LINE_CUT = '*** Line too long, cut to {n} characters.'
MSG_TAKEN_OVER = '*** Session taken over by a new login.'
# Client EOF (half close, e.g. 'printf ... | nc host port', KOORDINATION 22.12. decision A): the complete lines
# received before it still run (at most EOF_MAX_LINES waiting ones), their output goes out, then the session ends -
# at the latest EOF_DRAIN_SEC after the EOF. Without a complete line waiting the session ends at once, as before.
EOF_MAX_LINES = 16
EOF_DRAIN_SEC = 10.0
EOF_QUIET_SEC = 1.0            # ONLINE: no output for this long and no input waiting = done
TAKEOVER_WAIT_SEC = 10.0       # the new login waits this long for the old session to end (call free again)
MSG_SHUTDOWN = '*** Telnet port closed. Bye.'


class TelnetSession:
    """ One TCP client. send()/end() may be called from the port thread, all else: server thread. """

    def __init__(self, sock, addr, login: LoginMachine, decoder: TelnetDecoder, now: float):
        self.sock = sock
        self.ip = str(addr[0])
        self.remote_port = int(addr[1]) if len(addr) > 1 else 0
        self.login = login
        self.login_wait = 0.0          # set by the auth worker before a 'wait' result (brute force brake)
        self.takeover_until = 0.0      # a new login waiting for the old session of its call to end
        self.takeover_mode = ''        # login mode to finish the wait with (a takeover: 'password')
        self.taken_over = False        # this session was ended by a new login of the same call
        self.revoked = False           # T7: the telnet access of the call was withdrawn while online
        self.access_fp = ''            # password logins: fingerprint of the password hash at login (T7)
        self.access_checked = 0.0
        self.decoder = decoder
        self.editor = LineEditor()
        self.state = LOGIN
        self.call = ''
        self.mode = ''
        self.since = time.time()
        self.last_activity = now
        self.queued_lines = []
        self.first_data = True
        self.end_by = ''
        self.close_at = 0.0
        self.rx_count = 0          # bytes since the last security count
        self.tx_count = 0
        self._out = bytearray()
        self._eol_state = {}           # encode_output: a line end cut by the block border (CORE-326)
        self._lock = threading.Lock()
        self._end_requested = ''
        self._input_queued = 0     # bytes in the port's command queue (T3)
        self.read_paused = False
        self.eof_at = 0.0          # client EOF seen (half close): the waiting lines still run (decision A)
        self.eof_done = False      # ... and the end is under way
        self.last_line_at = 0.0    # last complete input line handed on (ONLINE)
        self.out_total = 0         # bytes queued for the client so far (quiet check after EOF)
        self._eof_out_seen = 0
        self._eof_quiet_since = 0.0
        self._eof_state = ''
        self.online_out = 0        # out_total when the session went online: the link answered once it grows
        self.stall_since = 0.0     # output waits and not one byte went out since then (SEND_STALL_S)
        self.radio = False         # PRIO 105: came in over the NET/ROM IP (second listener)

    # ------------------------------------------------------------------ port thread
    def send(self, data: bytes):
        """ PoPT text -> client (CR -> CR LF, IAC doubled; in binary mode only IAC doubled). """
        self.send_raw(encode_output(data, binary=self.decoder.tx_binary, state=self._eol_state))

    @property
    def binary(self) -> bool:
        """ TRANSMIT-BINARY in both directions: the stream is 8-bit transparent (PRP, YAPP, ...). """
        return bool(self.decoder.rx_binary and self.decoder.tx_binary)

    def send_raw(self, data: bytes):
        if not data:
            return
        with self._lock:
            if len(self._out) + len(data) > MAX_OUT_BUF:
                self._end_requested = self._end_requested or 'overflow'
                return
            self._out += data
            self.out_total += len(data)

    def end(self, by: str):
        """ PoPT ended the session (disconnect, refused): send the rest, then close. """
        with self._lock:
            self._end_requested = self._end_requested or str(by or 'popt')

    def input_done(self, size: int):
        """ The port processed size bytes of input (port thread). """
        with self._lock:
            self._input_queued = max(0, self._input_queued - int(size))

    # ------------------------------------------------------------------ server thread
    def input_added(self, size: int):
        with self._lock:
            self._input_queued += int(size)

    @property
    def input_queued(self) -> int:
        return self._input_queued

    # ------------------------------------------------------------------ server thread
    def take_out(self) -> bytes:
        with self._lock:
            data = bytes(self._out)
            self._out = bytearray()
            return data

    def unsent(self, data: bytes):
        with self._lock:
            self._out = bytearray(data) + self._out

    @property
    def has_out(self) -> bool:
        return bool(self._out)

    def pop_end_request(self) -> str:
        with self._lock:
            by, self._end_requested = self._end_requested, ''
            return by


def _sysop_rights_check(handler):
    """ call -> True if the call's rights reach routing_sysop or 'all' (with login). None without
    a user DB (tests with a fake port); errors count as "has rights" (fail-safe for the guest check). """
    from core.routing.ip import ip_servers
    return ip_servers.cli_sysop_check(handler)


def set_keepalive(sock):
    """ TCP keepalive with short times where the OS allows it (Linux; elsewhere only SO_KEEPALIVE with the
    system times). Never fails: a socket without keepalive still works, the idle timeout stays. """
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError as ex:
        logger.debug(f'Telnet: keepalive not set: {ex}')     # socket already gone; the next recv tells
        return
    for name, value in (('TCP_KEEPIDLE', KEEPALIVE_IDLE), ('TCP_KEEPINTVL', KEEPALIVE_INTVL),
                        ('TCP_KEEPCNT', KEEPALIVE_CNT)):
        opt = getattr(socket, name, None)
        if opt is None and name == 'TCP_KEEPIDLE':
            opt = keepidle_darwin()     # macOS: the idle time is TCP_KEEPALIVE (Mac M4)
        if opt is None:
            continue
        try:
            sock.setsockopt(socket.IPPROTO_TCP, opt, value)
        except OSError as ex:
            logger.debug(f'Telnet: {name} not set: {ex}')    # system default time then


def keepidle_darwin():
    """ the option for the keepalive idle time on macOS (TCP_KEEPALIVE there, seconds), None elsewhere """
    import sys
    return getattr(socket, 'TCP_KEEPALIVE', None) if sys.platform == 'darwin' else None


_DB_ERROR = object()        # TelnetAuthenticator._entry: the user DB raised (never "unknown call")


class TelnetAuthenticator:
    """ User DB rules of the telnet login (auth worker thread; needs_password: server thread). """

    def __init__(self, port, user_db, call_block_state=None, sysop_rights=None):
        self._port = port
        self._user_db = user_db
        self._call_block_state = call_block_state     # call -> 0 | 1 ignore | 2 reject (call block list)
        self._sysop_rights = sysop_rights             # call -> True if the call has sysop rights (L3)

    def _entry(self, call: str):
        if self._user_db is None:
            return None
        base = call.split('-')[0]
        try:
            return self._user_db.get_entry(base, add_new=False)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('telnet_auth_db', type(ex).__name__), f'Telnet auth: user DB: {ex}')
            return _DB_ERROR

    def _cfg(self) -> dict:
        return self._port.telnet_cfg

    def mode_of(self, call: str) -> str:
        """ password | call | guest | off | blocked | call_blocked | reserved | unknown
        reserved: one of our own calls (L4) - asked for a password and refused like an unknown call,
        so a scanner learns nothing. """
        node = ''
        node_station = getattr(self._port, 'node_station', None)
        if callable(node_station):
            node = node_station()
        if own_calls.own_call(call, node):
            return 'reserved'
        if self._call_block_state is not None and self._call_block_state(call):    # with SSID: patterns like '*-15'
            return 'call_blocked'
        # the rights block (RECHTE>TELNET-3): block list of the rights editor (call or base call) and the blocked
        # flag of the base entry or the own SSID entry - one check for PRP, telnet, BBS web and GUI login
        try:
            from UserDB.rights_manager import blocked_reason, remote_access_off
            # E12.60: "Remote-Zugriff grundsätzlich erlaubt" off is a block of every call (handbook: a station
            # without remote access is disconnected); T7 ends online sessions with MSG_REVOKED through this
            if remote_access_off() or blocked_reason(call, self._user_db):
                return 'blocked'
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('telnet_auth_block', type(ex).__name__),
                          f'Telnet auth: rights block check: {ex}')
            return 'unknown'                         # fail closed (B-0318)
        entry = self._entry(call)
        if entry is _DB_ERROR:
            # fail closed: without the user DB a blocked call must not become a guest
            return 'unknown'
        if entry and getattr(entry, 'blocked', False):
            return 'blocked'
        if not entry or not telnet_auth.access_configured(entry):
            # unknown or never configured by the sysop (e.g. created by an earlier guest login, T4)
            if not self._cfg().get('guest_login'):
                return 'unknown'
            # L3: a guest gets guest rights only (CLI); calls a guest could misuse are refused
            return 'reserved' if own_calls.guest_refused(call, self._sysop_rights) else 'guest'
        mode = telnet_auth.normalize_access(getattr(entry, 'telnet_access', telnet_auth.TN_ACCESS_OFF))
        if mode == telnet_auth.TN_ACCESS_PASSWORD and not getattr(entry, 'telnet_pw_hash', None):
            return 'off'
        return mode

    def password_fingerprint(self, call: str) -> str:
        """ A digest of the stored password hash ('' if none or the user DB failed): a replaced password
        differs (T7). """
        entry = self._entry(call)
        pw_hash = None if entry is _DB_ERROR else getattr(entry, 'telnet_pw_hash', None)
        if not pw_hash:
            return ''
        return hashlib.sha256(str(pw_hash).encode('utf-8', 'replace')).hexdigest()

    def still_allowed(self, call: str, login_mode: str, fingerprint: str) -> bool:
        """ T7: may the session that logged in with login_mode stay? A wider access keeps it (password ->
        call), anything narrower ends it; a user DB error ends it (fail closed, B-0318). """
        mode = self.mode_of(call)
        if login_mode == 'password':
            if mode == 'call':
                return True
            return mode == 'password' and bool(fingerprint) and self.password_fingerprint(call) == fingerprint
        return mode == login_mode

    def needs_password(self, call: str) -> bool:
        return self.mode_of(call) not in ('call', 'guest')

    def authenticate(self, call: str, password) -> tuple:
        """ -> (ok, reason) ; ok reason = login mode. Costs one hash for every password check. """
        mode = self.mode_of(call)
        if mode in ('call', 'guest'):
            return True, mode
        if mode == 'password':
            entry = self._entry(call)
            pw_hash = None if entry is _DB_ERROR else getattr(entry, 'telnet_pw_hash', None)
            if telnet_auth.verify_password(password, pw_hash):
                return True, 'password'
            return False, 'bad_pw'
        telnet_auth.dummy_verify(password)
        return False, mode


class TelnetServer:
    def __init__(self, port, user_db=None, access_log=None, security=None, clock=time.monotonic,
                 sysop_rights=None):
        self._port = port
        self.port_id = int(port.port_id)
        self._addr = tuple(port.port_get_port_cfg().get('parm_PortParm', ('0.0.0.0', 0)))
        self._clock = clock
        handler = getattr(port, 'popt_handler', None)
        if user_db is None:
            user_db = getattr(handler, 'userDB', None)
        cfg = port.telnet_cfg
        if access_log is None:
            from cfg.constant import CFG_data_path
            access_log = get_access_log(CFG_data_path + 'telnet/', cfg.get('log_retention', 180))
        self.access_log = access_log
        # log book lines per address (/64 for IPv6), SECURITY>TELNET-10 MUSS-2: failed logins of all kinds, and
        # logins/logouts without password (guest, call) - a bot in internet speed must not flood the log book; the
        # access log keeps every event
        self._fail_log = Throttle()
        self._open_log = Throttle()
        self._takeover_log = Throttle()  # log book lines of session takeovers, per call (SECURITY>TELNET-9 NIT-1)
        self.security = security or TelnetSecurity(self.port_id, cfg)
        self.auth = TelnetAuthenticator(port, user_db, call_block_state=self.security.call_block_state,
                                        sysop_rights=sysop_rights or _sysop_rights_check(handler))
        self._listen = None
        self._sel = None
        self._sessions = {}             # fileno -> TelnetSession
        self._auth_q = queue.SimpleQueue()
        self._result_q = queue.SimpleQueue()
        self._stop = threading.Event()
        self._thread = None
        self._auth_thread = None
        self.failed = ''                  # set when the server loop gave up (the port restarts the server)
        self._next_count = 0.0
        self.local_addr = None
        self._accept_paused_until = 0.0
        self._accept_logged = -ACCEPT_LOG_SEC
        self._accept_errors = 0
        # PRIO 105: second listener on the NET/ROM IP; its socket is bound by the core tasker (ip_servers) and
        # (un)registered only here in the server thread (_nr_jobs)
        self._nr_listener = None
        self._nr_jobs = queue.SimpleQueue()
        self._nr_socks = set()
        self._nr_gate = None

    # ------------------------------------------------------------------ second listener (NET/ROM IP)
    @property
    def nr_name(self) -> str:
        return f'telnet.{self.port_id}'

    def _nr_start(self):
        try:
            from core.routing.ip import ip_servers
            self._nr_gate = ip_servers.ConnGate()
            self._nr_listener = ip_servers.SecondListener(self.nr_name, self._nr_open, self._nr_close)
            self._nr_listener.start()
        except Exception as ex:     # noqa: BLE001  the normal listener runs on; the NET/ROM IP one stays off
            log_throttled(logger, logging.ERROR, ('telnet_nr_start', self.port_id),
                          f'Port {self.port_id}: Telnet on the NET/ROM IP not started: {ex!r}', exc_info=True)

    def _nr_stop(self):
        listener, self._nr_listener = self._nr_listener, None
        if listener is not None:
            listener.stop(forget=True)

    def _nr_open(self, addr: str, port: int):
        """ core tasker: bind on kernel.ip (OSError: waiting); the server thread registers it """
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            set_listen_reuse(sock)
            sock.bind((addr, int(port)))
            sock.listen(LISTEN_BACKLOG)
            sock.setblocking(False)
        except OSError:
            sock.close()
            raise
        self._nr_jobs.put(('open', sock))
        return sock

    def _nr_close(self, sock):
        self._nr_jobs.put(('close', sock))

    def _nr_take_jobs(self):
        while True:
            try:
                job, sock = self._nr_jobs.get_nowait()
            except queue.Empty:
                return
            if job == 'open' and not self._stop.is_set():
                self._sel.register(sock, selectors.EVENT_READ, _NR_LISTEN)
                self._nr_socks.add(sock)
                logger.info(f'Port {self.port_id}: Telnet also on the NET/ROM IP, TCP port {sock.getsockname()[1]}')
            else:
                self._nr_drop(sock)

    def _nr_drop(self, sock):
        self._nr_socks.discard(sock)
        try:
            self._sel.unregister(sock)
        except (KeyError, ValueError, OSError):
            pass        # not registered yet (closed before the server thread took it): only close it
        self._hard_close(sock)

    def _radio_sysop(self, call: str) -> bool:
        """ a login over radio with sysop rights (SECURITY-454: never): the one rule of ip_servers (CLI rights, GUI
        role, own calls; fail closed). No CLI rights check known (a port without user DB): refused. """
        from core.routing.ip import ip_servers
        return ip_servers.radio_login_refused(call, cli_sysop=self.auth._sysop_rights, user_db=self.auth._user_db)

    # ------------------------------------------------------------------ life
    def start(self):
        """ Bind and listen (raises OSError), then start the threads. """
        sock = socket.socket(socket.AF_INET6 if ':' in str(self._addr[0]) else socket.AF_INET, socket.SOCK_STREAM)
        try:
            set_listen_reuse(sock)        # Windows: exclusive, a port in use fails (P11)
            sock.bind((str(self._addr[0]), int(self._addr[1])))
            sock.listen(LISTEN_BACKLOG)
            sock.setblocking(False)
        except OSError:
            sock.close()
            raise
        self._listen = sock
        self.local_addr = sock.getsockname()[:2]
        self._sel = selectors.DefaultSelector()
        self._sel.register(sock, selectors.EVENT_READ, None)
        self.security.register(self.local_addr)
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f'telnet_srv-{self.port_id}', daemon=True)
        self._auth_thread = threading.Thread(target=self._auth_loop, name=f'telnet_auth-{self.port_id}',
                                             daemon=True)
        self._thread.start()
        self._auth_thread.start()
        self._nr_start()
        # bind address only at DEBUG (no addresses on INFO, log guide); the TCP port is not secret
        tcp_port = self.local_addr[1] if self.local_addr else '-'
        logger.info(f'Port {self.port_id}: Telnet server listening on TCP port {tcp_port}')
        logger.debug(f'Port {self.port_id}: Telnet server bind {fmt_bind(self.local_addr)}')

    def stop(self, timeout: float = 3.0):
        self._nr_stop()
        self._stop.set()
        self._auth_q.put(None)
        for thread in (self._thread, self._auth_thread):
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout)
        self.security.unregister()

    def session_ended(self, session, by: str, rx: int, tx: int):
        """ Port thread: the virtual station of an online session is closed. """
        if getattr(session, 'taken_over', False):
            by = 'takeover'
        elif getattr(session, 'revoked', False):
            by = 'revoked'
        self.access_log.log('logout', self.port_id, session.ip, session.call,
                            dur=int(time.time() - session.since), rx=int(rx), tx=int(tx), by=str(by))
        self._log_open(session, f'Telnet port {self.port_id}: {session.call} logged out ({by})', 'logout')

    def sessions(self) -> list:
        return list(self._sessions.values())

    def _log_open(self, session, line: str, kind: str):
        """ Login/logout log book line; throttled per address unless the login was checked by password. """
        if getattr(session, 'mode', '') != 'password':
            ok, suppressed = self._open_log.allow((kind, ip_group(session.ip)))
            if not ok:
                return
            if suppressed:
                line += f' (+{suppressed} in {round(self._open_log.interval)} s)'
        LOG_BOOK.info(line)

    # ------------------------------------------------------------------ auth worker
    def _auth_loop(self):
        while not self._stop.is_set():
            job = self._auth_q.get()
            if job is None:
                return
            session, call, password = job
            if getattr(session, 'state', LOGIN) != LOGIN:
                # the client left (or the login was ended) while the job waited: its result would be dropped
                # (_auth_result), so no password hash for it - connect, send a password, close in a loop
                # must not queue unbounded checks of ~50 ms (seconds on a Pi) ahead of real logins (R42)
                continue
            try:
                # brute force brake (SECURITY>TELNET-5 T-a): before the password check, also for unknown calls
                # (no hint that a call is unknown); calls without password (call access, guest) never wait
                wait = self.security.login_wait(session.ip, call) if self.auth.needs_password(call) else 0.0
                if wait > 0:
                    session.login_wait = wait
                    self._result_q.put((session, False, 'wait'))
                    continue
                ok, reason = self.auth.authenticate(call, password)
            except Exception as ex:
                # refused (fail closed); throttled - a broken check must not flood the log per login try
                log_throttled(logger, logging.ERROR, ('telnet_auth_err', self.port_id, type(ex).__name__),
                              f'Port {self.port_id}: Telnet auth error: {ex}')
                ok, reason = False, 'error'
            self._result_q.put((session, ok, reason))

    # ------------------------------------------------------------------ server loop
    def _loop(self):
        errors = 0
        try:
            while not self._stop.is_set():
                try:
                    self._loop_once()
                    errors = 0
                except Exception as ex:
                    # an error outside a session (select, counters): log, go on; many in a row -> give up, the
                    # port sees self.failed and restarts the server (CLEANUP>TELNET-1 L1: before, the server ended
                    # here and the port went on without listener)
                    errors += 1
                    log_throttled(logger, logging.ERROR, ('telnet_srv_loop', self.port_id, type(ex).__name__),
                                  f'Port {self.port_id}: Telnet server loop error ({errors} in a row): {ex!r}',
                                  exc_info=True)
                    if errors >= LOOP_ERROR_MAX:
                        self.failed = f'server loop: {ex!r}'
                        logger.error(f'Port {self.port_id}: Telnet server stopped after {errors} errors in a row')
                        break
                    self._stop.wait(SELECT_SEC)          # no busy loop on a lasting error
        finally:
            self._shutdown()

    def _loop_once(self):
        self._nr_take_jobs()
        for key, _mask in self._sel.select(SELECT_SEC):
            if key.data is None:
                self._accept()
            elif key.data is _NR_LISTEN:
                self._accept(key.fileobj, radio=True)
            else:
                self._guarded(key.data, self._read)
        now = self._clock()
        if self._accept_paused_until and now >= self._accept_paused_until:
            self._resume_accept()
        self._auth_results(now)
        for session in list(self._sessions.values()):
            self._guarded(session, self._service, now)
        if now >= self._next_count:
            self._next_count = now + COUNT_SEC
            self._count_traffic()

    def _guarded(self, session, fnc, *args):
        """ An unexpected error while serving one client closes that client, never the server
        (hardening: one bad session took the listener down for everybody). """
        try:
            fnc(session, *args)
        except Exception as ex:
            # throttled per error kind (SECURITY>TELNET-10 NIT): a client that triggers it on purpose must not flood
            # the log with tracebacks; the first of each minute keeps its traceback
            log_throttled(logger, logging.ERROR, ('telnet_session_err', self.port_id, type(ex).__name__),
                          f'Port {self.port_id}: Telnet session error ({mask_host(session.ip)}): {ex!r}', exc_info=True)
            try:
                if session.state == ONLINE:
                    self._port.submit_client_closed(session)
                self._close(session, 'error', notify_port=False)
            except Exception as ex2:
                log_throttled(logger, logging.ERROR, ('telnet_session_close_err', self.port_id, type(ex2).__name__),
                              f'Port {self.port_id}: Telnet session close failed: {ex2!r}')
                self._sessions = {key: value for key, value in self._sessions.items() if value is not session}

    def _shutdown(self):
        # listener first: a port reinit can bind again at once
        if self._listen is not None:
            try:
                if self._sel is not None:
                    self._sel.unregister(self._listen)
            except (KeyError, ValueError, OSError):
                pass
            try:
                self._listen.close()
            except OSError:
                pass
        self._nr_take_jobs()
        for sock in list(self._nr_socks):
            self._nr_drop(sock)
        # clients that do not read (full TCP window) cost at most SHUTDOWN_TOTAL_SEC together; before,
        # 0.5 s each (100 sessions: 50 s) outlived stop() and the port loop (hardening)
        end = time.monotonic() + SHUTDOWN_TOTAL_SEC
        for session in list(self._sessions.values()):
            left = min(SHUTDOWN_SEND_SEC, end - time.monotonic())
            if left > 0.01:
                try:
                    session.sock.setblocking(True)
                    session.sock.settimeout(left)
                    session.sock.sendall(session.take_out() + encode_output(f'\r{MSG_SHUTDOWN}\r'.encode()))
                except OSError:
                    pass
            self._close(session, 'shutdown', notify_port=False)
        try:
            if self._sel is not None:
                self._sel.close()
        except OSError:
            pass
        logger.info(f'Port {self.port_id}: Telnet server stopped')

    def _count_ip(self, ip: str) -> int:
        return sum(1 for session in self._sessions.values() if session.ip == ip)

    def _accept(self, listen=None, radio: bool = False):
        try:
            sock, addr = (listen or self._listen).accept()
        except (BlockingIOError, InterruptedError):
            return
        except OSError as ex:
            self._accept_failed(ex)
            return
        admitted = False
        try:
            if radio and not self._radio_admit(sock, addr):
                return
            admitted = radio
            self._accept_new(sock, addr, radio)
        except Exception as ex:
            logger.error(f'Port {self.port_id}: Telnet accept error: {ex}', exc_info=True)
            if admitted and not any(s.sock is sock for s in self._sessions.values()):
                # SECURITY>CORE-81 KANN 1: no session came of it - give the radio gate place back
                self._radio_leave(True, str(addr[0]))
            self._hard_close(sock)

    def _accept_failed(self, ex):
        """ The pending connection stays in the backlog: without a pause select() reports it again
        at once - a busy loop with one log line per round (hardening). """
        now = self._clock()
        self._accept_errors += 1
        if now - self._accept_logged >= ACCEPT_LOG_SEC:
            more = f' ({self._accept_errors} times)' if self._accept_errors > 1 else ''
            logger.warning(f'Port {self.port_id}: Telnet accept: {ex}{more}')
            self._accept_logged = now
            self._accept_errors = 0
        try:
            self._sel.unregister(self._listen)
        except (KeyError, ValueError, OSError):
            pass
        self._accept_paused_until = now + ACCEPT_PAUSE

    def _resume_accept(self):
        self._accept_paused_until = 0.0
        try:
            self._sel.register(self._listen, selectors.EVENT_READ, None)
        except (KeyError, ValueError, OSError):
            pass

    def _radio_admit(self, sock, addr) -> bool:
        """ PRIO 105: a connection on the NET/ROM IP - only from the allowed nets, within the radio limits """
        from core.routing.ip import ip_servers
        ip = str(addr[0])
        if not ip_servers.peer_allowed(ip):
            self.access_log.log('rejected', self.port_id, ip, reason='netrom_ip')
            ip_servers.refuse('telnet', ip, self.nr_name)
            self._hard_close(sock)
            return False
        if self._nr_gate is None or not self._nr_gate.enter(ip):
            self.access_log.log('rejected', self.port_id, ip, reason='limit_radio')
            try:
                sock.setblocking(False)
                sock.send(encode_output(f'{MSG_BUSY}\r'.encode()))
            except OSError:
                pass        # the client is gone already: it is closed below anyway
            self._hard_close(sock)
            return False
        return True

    def _accept_new(self, sock, addr, radio: bool = False):
        ip = str(addr[0])
        cfg = self._port.telnet_cfg
        reason = self.security.admit(ip, via=_via(radio))
        if reason:
            # banned/locked: close without a word (no information for scanners)
            self.access_log.log('rejected', self.port_id, ip, reason=reason)
            self._radio_leave(radio, ip)
            self._hard_close(sock)
            return
        if len(self._sessions) >= int(cfg['max_sessions']):
            reason = 'limit'
        elif self._count_ip(ip) >= int(cfg['max_per_ip']):
            reason = 'limit_ip'
        if reason:
            self.access_log.log('rejected', self.port_id, ip, reason=reason)
            try:
                sock.setblocking(False)
                sock.send(encode_output(f'{MSG_BUSY}\r'.encode()))
            except OSError:
                pass
            self._radio_leave(radio, ip)
            self._hard_close(sock)
            return
        try:
            sock.setblocking(False)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        set_keepalive(sock)
        now = self._clock()
        decoder = TelnetDecoder()
        login = LoginMachine(dict(banner=cfg.get('banner', ''), max_attempts=cfg['max_attempts'],
                                  login_timeout=cfg['login_timeout'], echo_off=cfg.get('echo_off', False)),
                            needs_password=self.auth.needs_password, decoder=decoder)
        session = TelnetSession(sock, addr, login, decoder, now)
        session.radio = radio
        self._sessions[sock.fileno()] = session
        self._sel.register(sock, selectors.EVENT_READ, session)
        self.access_log.log('connect', self.port_id, ip)
        if radio:
            session.send_raw(encode_output(f'{MSG_RADIO_PLAIN}\r'.encode()))
        session.send_raw(login.start(now))

    def _radio_leave(self, radio: bool, ip: str):
        if radio and self._nr_gate is not None:
            self._nr_gate.leave(ip)

    @staticmethod
    def _hard_close(sock):
        try:
            sock.close()
        except OSError:
            pass

    def _read(self, session):
        if session.state == ONLINE and session.input_queued > MAX_INPUT_QUEUED:
            self._pause_reading(session)          # client too fast for the port: TCP pushes back (T3)
            return
        try:
            data = session.sock.recv(RECV_SIZE)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b''
        now = self._clock()
        if not data:
            self._client_eof(session)
            return
        session.last_activity = now
        session.rx_count += len(data)
        if session.state == CLOSING:
            return
        if not self.security.rx_allowed(session.ip):
            self.access_log.log('rejected', self.port_id, session.ip, session.call, reason='banned')
            if session.state == ONLINE:
                self._port.submit_client_closed(session)
            self._close(session, 'banned', notify_port=False)
            return
        if session.first_data and session.state == LOGIN:
            session.first_data = False
            proto = self.security.check_first(session.ip, data, via=_via(session.radio))
            if proto:
                self.access_log.log('rejected', self.port_id, session.ip, reason=f'probe:{proto}')
                self._close(session, 'probe', notify_port=False)
                return
        parts, answer = session.decoder.feed_parts(data)
        session.send_raw(answer)
        if session.state == ONLINE and not self._access_ok(session, now, ACCESS_CHECK_INPUT_SEC):
            return                                  # access withdrawn: the input goes nowhere (T7)
        for binary, clean in parts:
            if binary and session.state == ONLINE:
                # RFC 856: the bytes go unchanged into the link (no line editor, no CR/LF, NUL, BS/DEL rules)
                rest = session.editor.pending
                if rest:
                    # a text line typed half before the switch goes first, as typed (no line end added)
                    session.editor.clear()
                    clean = rest + clean
                if clean:
                    session.input_added(len(clean))
                    self._port.submit_input(session, clean)
                continue
            lines = session.editor.feed(clean)
            if session.editor.take_cut():
                session.send(f'\r{MSG_LINE_CUT.format(n=MAX_LINE_LEN)}\r'.encode())
            for line in lines:
                if session.state == LOGIN:
                    session.send_raw(session.login.on_line(line, now))
                    self._after_login_step(session)
                elif session.state == ONLINE:
                    session.input_added(len(line) + 1)
                    session.last_line_at = now
                    self._port.submit_input(session, line + b'\r')

    def _after_login_step(self, session):
        login = session.login
        for kind, call, reason in login.pop_events():
            if kind == 'login_fail':
                self._login_failed(session, call, reason)
        if login.state == AUTH_WAIT and login.auth_request is not None:
            call, password = login.auth_request
            login.auth_request = None
            self._auth_q.put((session, call, password))
        elif login.state == CLOSED:
            self._begin_close(session, login.close_reason)

    def _login_failed(self, session, call: str, reason: str):
        call = safe_text(call, MAX_CALL_LEN)          # raw login input: no escape sequences in any log (T11)
        self.access_log.log('login_fail', self.port_id, session.ip, call, reason=reason)
        # names the address: a security event (logging rule 7 exception, test_telnet_security_matrix)
        line = f'Telnet port {self.port_id}: login failed {call or "-"} from {session.ip} ({reason})'
        # one log book line per address and minute (SECURITY NIT-1, SECURITY>TELNET-10 MUSS-2: also bad_call and
        # timeout come in internet speed); the access log keeps every attempt
        ok, suppressed = self._fail_log.allow(ip_group(session.ip))
        if ok:
            if suppressed:
                line += f' (+{suppressed} in {round(self._fail_log.interval)} s)'
            LOG_BOOK.warning(line)
        if reason in NOT_A_LOGIN_FAIL:
            return
        if reason == 'call_blocked':
            self.security.call_blocked(session.ip, call, via=_via(session.radio))
        if self.security.login_fail(session.ip, call, reason, attempt=session.login.attempts,
                                   via=_via(session.radio)):
            self.access_log.log('rejected', self.port_id, session.ip, call, reason='locked')
            session.send(b'\r*** Too many failed logins. Bye.\r')
            self._begin_close(session, 'locked')
        elif reason == 'bad_call' and session.login.state != CLOSED:
            # invalid calls count against the address as well (MUSS-2): never a password check, so login_wait
            # never asks - the address wait of the security system ends the connection here
            wait = self.security.ip_wait(session.ip)
            if wait > 0:
                self.access_log.log('rejected', self.port_id, session.ip, call, reason='wait')
                secs = int(math.ceil(wait))
                text = MSG_WAIT.format(secs=secs) if secs <= WAIT_SHOW_MAX else MSG_WAIT_LATER
                session.send(b'\r' + text.encode() + b'\r')
                self._begin_close(session, 'wait')

    def _auth_results(self, now: float):
        while True:
            try:
                session, ok, reason = self._result_q.get_nowait()
            except queue.Empty:
                return
            self._guarded(session, self._auth_result, ok, reason, now)

    def _auth_result(self, session, ok: bool, reason: str, now: float):
        if session.state != LOGIN or session.login.state != AUTH_WAIT:
            return
        if session.eof_at and self._peer_reset(session):
            self._client_gone(session)               # gone during the check (not a half close): never online
            return
        login = session.login
        call = login.call
        if ok and session.radio and self._radio_sysop(call):
            # PRIO 105 / SECURITY-454: no sysop over radio - the same answer as a wrong password
            self.access_log.log('rejected', self.port_id, session.ip, reason='radio_sysop')
            self._finish_auth(session, False, 'bad_pw', now)
            return
        if not ok and reason == 'wait':
            secs = int(math.ceil(getattr(session, 'login_wait', 0.0)))
            text = MSG_WAIT.format(secs=secs) if secs <= WAIT_SHOW_MAX else MSG_WAIT_LATER
            session.send_raw(login.refuse('wait', text))
            self._after_login_step(session)
            return
        if ok and not self._port.reserve_call(call):
            if not self._port.is_reserved(call):
                # not busy: the user DB refused to hold the call (SOLL-1, fail closed)
                self._finish_auth(session, False, 'full', now, MSG_BUSY)
                return
            old = self._takeover_candidate(session, call, reason)
            if old is not None:
                # KOORDINATION decision: same call, same IP, password checked -> the new login takes over;
                # it waits in AUTH_WAIT until the port has ended the old session and the call is free
                self._take_over(old, session, now)
                return
            if not self._call_held(session, call):
                # the session of the call is gone already (the line dropped), only the port still ends its station
                # and releases the call: wait for that like a takeover, no "Already connected." (R42 login soak)
                session.takeover_until = now + TAKEOVER_WAIT_SEC
                session.takeover_mode = reason      # call/guest stays call/guest (never 'password')
                return
            self._finish_auth(session, False, 'busy', now, MSG_ALREADY)
            return
        self._finish_auth(session, ok, reason, now)

    def _finish_auth(self, session, ok: bool, reason: str, now: float, message: str = ''):
        """ ok: the call is reserved for this session already. """
        login = session.login
        call = login.call
        if ok and not self._port.node_station():
            self._port.release_call(call)
            ok, reason, message = False, 'no_node', 'Node not available.'
        session.send_raw(login.auth_result(ok, reason, now, message=message))
        if ok:
            self._online(session, call, reason)
        self._after_login_step(session)

    def _takeover_candidate(self, session, call: str, mode: str):
        """ The online session the new login may take over, or None. Only after a password check (never for call
        access or guests: anyone could claim the call), only from the same IP, only if the sysop allows it. """
        if mode != 'password' or not self._port.telnet_cfg.get('takeover_same_ip', True):
            return None
        for other in self._sessions.values():
            if other is not session and other.state == ONLINE and other.call == call and other.ip == session.ip:
                return other
        return None

    def _call_held(self, session, call: str) -> bool:
        """ Another session holds the call: online with it, or a login waiting for it already. """
        for other in self._sessions.values():
            if other is session:
                continue
            if other.state == ONLINE and other.call == call:
                return True
            if other.state == LOGIN and other.takeover_until and other.login.call == call:
                return True
        return False

    def _take_over(self, old, session, now: float):
        old.taken_over = True
        old.send(f'\r{MSG_TAKEN_OVER}\r'.encode())
        self._port.submit_client_closed(old)          # the port ends the old station, then the call is free
        session.takeover_until = now + TAKEOVER_WAIT_SEC
        session.takeover_mode = 'password'
        call = session.login.call
        # two clients reconnecting by themselves behind one address take turns: one log book line per call and
        # minute (SECURITY>TELNET-9 NIT-1); the audit keeps every takeover
        ok, suppressed = self._takeover_log.allow(call)
        if ok:
            line = f'Telnet port {self.port_id}: {call} logged in again from the same address, old session taken over'
            if suppressed:
                line += f' (+{suppressed} in {round(self._takeover_log.interval)} s)'
            LOG_BOOK.warning(line)
        self.security.audit_takeover(session.ip, call)

    def _takeover_step(self, session, now: float):
        """ A login waiting for the old session to end: online as soon as the call is free, else busy. """
        if session.state != LOGIN or session.login.state != AUTH_WAIT:
            session.takeover_until = 0.0
            return
        if self._port.reserve_call(session.login.call):
            session.takeover_until = 0.0
            # a takeover is a password login; a login waiting for a dropped session keeps its own mode
            self._finish_auth(session, True, getattr(session, 'takeover_mode', '') or 'password', now)
        elif now >= session.takeover_until:
            session.takeover_until = 0.0
            self._finish_auth(session, False, 'busy', now, MSG_ALREADY)

    def _online(self, session, call: str, mode: str):
        login = session.login
        session.state = ONLINE
        session.call = call
        session.mode = mode
        session.queued_lines = list(login.queued_lines)
        login.pop_events()
        login.queued_lines = []
        session.online_out = session.out_total
        session.queued_lines += session.editor.feed(b'')
        session.access_fp = self.auth.password_fingerprint(call) if mode == 'password' else ''
        session.access_checked = self._clock()
        session.decoder.allow_binary(True)        # RFC 856 from now on, never in the login dialog
        if mode == 'password':
            # only a checked password clears the brakes (FailLock, security system login_ok). A call or guest
            # login proves nothing: before, one between failed passwords emptied the brake (R42 rights hunt T8,
            # SECURITY>TELNET-20). The access log keeps the login with its mode.
            self.security.login_ok(session.ip, call, via=_via(session.radio))
        self.access_log.log('login_ok', self.port_id, session.ip, call, mode=mode)
        self._log_open(session, f'Telnet port {self.port_id}: {call} logged in from {mask_host(session.ip)} ({mode})',
                       'login')
        self._port.submit_session(session)

    def _access_ok(self, session, now: float, gap: float) -> bool:
        """ T7: False if the access of the online session was withdrawn (then the session is ending). """
        if session.revoked:
            return False
        if now - session.access_checked < gap:
            return True
        session.access_checked = now
        try:
            ok = self.auth.still_allowed(session.call, session.mode, session.access_fp)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('telnet_access_check', self.port_id, type(ex).__name__),
                          f'Port {self.port_id}: Telnet access check failed: {ex!r}')
            ok = False                              # fail closed (B-0318)
        if ok:
            return True
        session.revoked = True
        session.send(f'\r{MSG_REVOKED}\r'.encode())
        logger.info(f'Telnet port {self.port_id}: {session.call}: telnet access withdrawn, session ended')
        self._port.submit_client_closed(session)
        return False

    def _pause_reading(self, session):
        if session.read_paused:
            return
        try:
            self._sel.unregister(session.sock)
            session.read_paused = True
        except (KeyError, ValueError, OSError):
            pass

    def _resume_reading(self, session):
        if not session.read_paused or session.input_queued > RESUME_INPUT or session.eof_at:
            return
        try:
            self._sel.register(session.sock, selectors.EVENT_READ, session)
            session.read_paused = False
        except (KeyError, ValueError, OSError):
            pass

    def _service(self, session, now: float):
        if session.read_paused and session.state != CLOSED:
            self._resume_reading(session)
        # end requested by PoPT (or output overflow)
        by = session.pop_end_request()
        if by:
            if session.state != CLOSING:
                session.end_by = by
                session.state = CLOSING
                session.close_at = now + FLUSH_TIMEOUT
            if by == 'overflow':
                self._port.submit_client_closed(session)
        if session.state == LOGIN and session.takeover_until:
            self._takeover_step(session, now)
        if session.eof_at and session.state in (LOGIN, ONLINE):
            self._eof_step(session, now)
            if session.state == CLOSED:
                return
        if session.state == LOGIN:
            session.send_raw(session.login.tick(now))
            if session.login.state == CLOSED:
                self._after_login_step(session)
        elif session.state == ONLINE:
            self._access_ok(session, now, ACCESS_CHECK_SEC)
            idle = int(self._port.telnet_cfg.get('idle_timeout', 0))
            if idle and now - session.last_activity > idle:
                session.last_activity = now
                session.send(f'\r{MSG_IDLE}\r'.encode())
                self._port.submit_client_closed(session)
        self._flush(session, now)
        if session.state == CLOSING and (not session.has_out or now >= session.close_at):
            self._close(session, session.end_by or 'popt', notify_port=False)

    def _flush(self, session, now: float):
        if not session.has_out:
            session.stall_since = 0.0
            return
        if not self.security.allow_tx(session.ip):
            session.take_out()
            self._begin_close(session, 'banned')
            return
        data = session.take_out()
        try:
            sent = session.sock.send(data)
        except (BlockingIOError, InterruptedError):
            sent = 0
        except OSError:
            self._client_gone(session)
            return
        session.tx_count += sent              # output does not count as activity: only input (T12)
        if sent < len(data):
            session.unsent(data[sent:])
        if sent:
            session.stall_since = 0.0
        elif not session.stall_since:
            session.stall_since = now
        elif now - session.stall_since > SEND_STALL_S and session.state != CLOSING:
            logger.info(f'Telnet: {mask_host(session.ip)}: client reads nothing for {int(SEND_STALL_S)} s - ended')
            session.stall_since = float('inf')     # once: the end is under way
            session.end('stalled')
            self._port.submit_client_closed(session)

    def _begin_close(self, session, reason: str):
        if session.state == ONLINE:
            self._port.submit_client_closed(session)
            return
        if session.state != CLOSING:
            session.state = CLOSING
            session.end_by = reason
            session.close_at = self._clock() + FLUSH_TIMEOUT

    def _client_eof(self, session):
        """ recv() gave EOF: the client closed its sending side (or the whole connection). Complete lines that
        still wait (auth result pending, typed ahead, handed to the port just now) run first (decision A). """
        now = self._clock()
        login = session.login
        waiting = False
        if session.state == LOGIN:
            waiting = login.state == AUTH_WAIT or bool(session.takeover_until)
            del login.queued_lines[EOF_MAX_LINES:]
        elif session.state == ONLINE:
            del session.queued_lines[EOF_MAX_LINES:]
            waiting = bool(session.input_queued or session.queued_lines
                           or (session.last_line_at and now - session.last_line_at < EOF_QUIET_SEC))
        if not waiting:
            self._client_gone(session)
            return
        # FIN alone does not tell a half close from a client that is gone (connect, send, close: auth flood
        # R42). A harmless IAC NOP makes a gone client answer with RST -> _eof_step sees it and closes at once.
        session.send_raw(bytes((IAC, NOP)))
        if session.state == ONLINE:
            session.online_out += 2                 # the NOP is no answer of the link
        self._flush(session, now)
        if session.state == CLOSED:
            return
        session.eof_at = now
        session._eof_out_seen = session.out_total
        session._eof_quiet_since = now
        session._eof_state = session.state
        self._pause_reading(session)                # nothing more to read; never resumed
        session.read_paused = True

    @staticmethod
    def _peer_reset(session) -> bool:
        try:
            return bool(session.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR))
        except OSError:
            return True

    def _eof_step(self, session, now: float):
        if self._peer_reset(session):
            self._client_gone(session)               # fully closed (RST): no password check, no commands
            return
        if session.eof_done:
            if now >= session.eof_at + EOF_DRAIN_SEC + FLUSH_TIMEOUT:
                self._close(session, 'client')      # the port did not end it: close anyway
            return
        if session.state != session._eof_state:
            # the login finished after the EOF: the typed-ahead lines go with the link (port thread)
            session._eof_state = session.state
            session._eof_out_seen = session.out_total
            session._eof_quiet_since = now
        if session.out_total != session._eof_out_seen:
            session._eof_out_seen = session.out_total
            session._eof_quiet_since = now
        late = now >= session.eof_at + EOF_DRAIN_SEC
        if session.state == LOGIN:
            if not late and (session.login.state == AUTH_WAIT or session.takeover_until):
                return
            # login failed (or still no result): send what is queued, then close
            session.eof_done = True
            self._begin_close(session, 'client')
            return
        in_link = getattr(self._port, 'input_in_link', None)
        if not late and callable(in_link) and in_link(session):
            # KOORDINATION>AX25-91 (Testwache F3): the input is not at the node yet (lines typed during the password
            # check go with the login, never counted as input_queued; a busy node takes them late): the quiet
            # time counts from the moment the node has them. Before: closed EOF_QUIET_SEC after the connect text
            session._eof_quiet_since = now
            return
        # the link may still wait for the old link of the call (port: OPEN_WAIT_SEC): quiet counts once it answered
        link_quiet = session.out_total > session.online_out and now - session._eof_quiet_since >= EOF_QUIET_SEC
        if not late and (session.input_queued or not link_quiet):
            return
        session.eof_done = True
        self._port.submit_client_closed(session)    # the port ends the link -> session.end -> flush, close

    def _client_gone(self, session):
        """ TCP connection closed by the client (or broken). """
        if session.state == ONLINE:
            self._port.submit_client_closed(session)
            self._close(session, 'client', notify_port=False)
            return
        # a pending auth result is dropped later (session no longer in LOGIN)
        self._close(session, session.end_by or 'client', notify_port=False)

    def _close(self, session, reason: str, notify_port: bool = True):
        was_online = session.state == ONLINE
        if session.state != CLOSED:
            self._radio_leave(session.radio, session.ip)
        session.state = CLOSED
        fileno = None
        for key, value in list(self._sessions.items()):
            if value is session:
                fileno = key
        if fileno is not None:
            del self._sessions[fileno]
        try:
            self._sel.unregister(session.sock)
        except (KeyError, ValueError, OSError):
            pass
        self._hard_close(session.sock)
        if notify_port and was_online:
            self._port.submit_client_closed(session)
        if not session.call:
            # never logged in: no logout line, but keep the connect line meaningful
            if reason not in ('probe', 'banned'):     # already logged as 'rejected'
                self.access_log.log('rejected', self.port_id, session.ip, reason=f'closed:{reason}')

    def _count_traffic(self):
        for session in self._sessions.values():
            if session.rx_count or session.tx_count:
                self.security.count(session.ip, rx=session.rx_count, tx=session.tx_count)
                session.rx_count = session.tx_count = 0


_ACCESS_LOGS = {}
_ACCESS_LOGS_LOCK = threading.Lock()


def get_access_log(data_dir: str, retention_days: int = 180) -> TelnetAccessLog:
    """ One access log for all Telnet ports (same directory). """
    with _ACCESS_LOGS_LOCK:
        log = _ACCESS_LOGS.get(data_dir)
        if log is None:
            log = TelnetAccessLog(data_dir, retention_days)
            _ACCESS_LOGS[data_dir] = log
        else:
            log.set_retention(retention_days)
        return log
