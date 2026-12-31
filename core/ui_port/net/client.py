"""
R71 (fern_gui.md §2-§7, interface GUI>WEB-11 / WEB>GUI-9): NetClient - the remote GUI's UiClient over the gui
listener of a station. The window uses it as it uses LocalClient; only login, relogin and step-up are its own.

    client = NetClient('192.0.2.10', 10093, tls=True, pin='<sha-256 of the certificate, 64 hex characters>')
    client.login_async('MD1ABC', password, done)    # done(ok, error, info) in a later poll()
    client.poll()                                   # the GUI's tick (Tk thread): every done and event is due here
    client.relogin_async(password, done)            # after state 'lost' (the token died with its connection)
    client.step_up_async(password, done)            # done(True, '', valid_s) / done(False, 'Refused: ...', None)
    client.close()                                  # logs out

Rules:
- Certificate first (SECURITY>KOORDINATION-448): every connection is opened and its certificate pinned before a
  byte goes out on it. pin None: CertUnknown, a different certificate: CertChanged (info 'fingerprint' = the
  SHA-256 of the certificate the station showed) - the connection is closed and no credential is sent.
  Without TLS only to this computer (an SSH tunnel), else Refused.
- The password goes out once in the login (or step-up) request and is kept nowhere: not in the client, not in a log.
- done and events run only inside poll(), in the thread that calls it; network errors always come through done,
  never as an exception (only wrong argument types raise at once).
- Two connections (§2): control (login, query, call, ticket, step_up, logout) and events (long poll). A broken event
  connection heals itself with a new ticket (state events_lost, no password); a broken control connection ends the
  login (state lost: the password is needed again, §4.2).
- Event client_state {state, why, since, remote_system} whenever the state changes, and after a login or relogin
  (why 'login' / 'relogin') in the same poll() right after its done. why of a lost login: password_changed,
  account_changed, remote_off, idle, max, connection_closed, replaced, unavailable or ended.
- Answers marked secret (reveal) are never cached or logged here. A refusal 429 is not sent again.
- Commands whose end got lost: result unknown (§5.2a, call_book), never sent again.

Tk-free, standard library only (Python >= 3.8).
"""
import collections
import contextlib
import hashlib
import hmac
import http.client
import ipaddress
import itertools
import json
import logging
import os
import queue
import re
import socket
import ssl
import tempfile
import threading
import time

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger
from core.ui_port import commands, queries, wire
from core.ui_port.async_tickets import NO_CONNECTION, AsyncTickets
from core.ui_port.call_book import RESULT_UNKNOWN, PendingCalls
from core.ui_port.client import CALL_TICKET_BASE, UiClient
from core.ui_port.clients import MAX_OPEN_ASYNC, MAX_OPEN_CALLS
from core.ui_port.commands import CommandRefused
from core.ui_port.jobs import JobFailed, lost_text
from core.ui_port.net import PROTOS, assemble, link_meter
from core.ui_port.net.size_guard import is_query_job
from core.ui_port.queries import QueryRefused, QueryTimeout

PREFIX = '/gui/v1/'
CLIENT_NAME = 'PoPT-GUI'
CONNECT_TIMEOUT_S = 10.0
REQUEST_TIMEOUT_S = queries.JOB_WAIT_S + 10.0   # the core answers a query within JOB_WAIT_S
EVENTS_WAIT_S = 25                              # the long poll (§6.1)
EVENTS_TIMEOUT_S = EVENTS_WAIT_S + 15.0
LOGOUT_TIMEOUT_S = 2.0
CTL_BUSY = 'control connection busy (a large result is on its way) - not sent, try again'   # WEB-56
ANSWER_MAX = 16 * 1024 * 1024                   # an answer larger than this is no answer of the station
SUB_QUEUE_MAX = 4000                            # events waiting in one subscription for poll(); beyond: resync
HEAL_WAITS_S = (0.5, 1.0, 2.0, 5.0, 10.0)       # a broken event connection: the waits between attempts
RECENT_DONE_MAX = 256                           # job_done seen before its request's answer bound the job ...
RECENT_KEEP_S = 30.0                            # ... kept at most this long (a result is not held longer)
PIN_RE = re.compile(r'^[0-9a-f]{64}\Z')
STATES = ('connecting', 'connected', 'events_lost', 'resuming', 'lost', 'closed')
RESUME_WAITS_S = (0.5, 1.0, 2.0, 3.0, 5.0)      # TB-FG-2: the waits between resume attempts ...
RESUME_MARGIN_S = 5.0
REFUSED_KEEP = 256                              # P176: names outside the login's list whose refusal is kept
REFUSED_FOR_S = 60.0                            # SECURITY>WEB-96 SOLL 2: a refusal that may end is kept this long
REFUSED_FOR_GOOD = ('unknown query', "only at the core's computer")   # ... these for the login (net_admin.CORE_ONLY)
REFUSED_NEVER = ('StepUpRequired',)             # SOLL 1: ends by the admin's password - never kept
TUNE_EVERY_S = 10.0                             # PRIO 168: POST parts at most this often (the core's brake: 10 s)
TUNE_RATIO = 1.5                                # ... and only when the wish differs this much from the size now
ASSEMBLE_AT_ONCE = 8                            # results put together at once (= the core's TRANSFERS_PER_LOGIN)
PART_BUSY_WAITS_S = (0.5, 1.0, 2.0)             # SECURITY>WEB-91 SOLL 1: a part refused by the brake (429)
GONE_AGAIN_NEVER = ('cfg.',)                    # WEB-151: names never asked again after a 410 (cfg.* reads)
TRANSFER_GONE = 'transfer gone'                 # the core dropped a transfer before it was whole (410)
RETRY_S_RANGE = (0.1, 5.0)                      # CORE>WEB-18: the core's retry_s of a 429, clamped
PROGRESS_MIN_PARTS = 4                          # CORE>WEB-17: a load display from this many parts on
TK_LOCK_WAIT_S = 0.25                           # TB-FG-4: the Tk (main) thread waits this long for the control line
# KOORDINATION>CORE-229: background requests marked yielding (NetClient.yielding: the remote config's preload) take
# the line only after the GUI thread asked nothing for YIELD_QUIET_S - a window being built goes first, and a
# yielding request holding the line makes the GUI thread wait up to YIELD_HOLD_WAIT_S (not TK_LOCK_WAIT_S): the
# own preload is never a CtlBusy of the window
YIELD_QUIET_S = 0.5
SMALL_AHEAD = 4         # PRIO 200: small queries in a row that a waiting part of a large result lets pass, then it goes
SMALL_RESERVE = 2       # PRIO 200: places of the open query_async kept for small ones (slow, reveal, probe: the rest)
YIELD_HOLD_WAIT_S = 2.0                           # ... until resume_s of the station less this is over
# why a login ended, as the listener names it (api.ENDED_WHY) -> as the GUI knows it (connect_model.WHY_KEYS)
WHY_OF = {'max_age': 'max', 'logout': 'connection_closed', 'check_failed': 'account_changed',
          'listener_stop': 'remote_off'}
STEP_UP_FAILED = 'Refused: step-up failed'


class CertProblem(Exception):
    """ the station's certificate is not the pinned one (kind CertUnknown / CertChanged) """

    def __init__(self, kind: str, fingerprint: str):
        super().__init__(kind)
        self.kind, self.fingerprint = kind, fingerprint


class Lost(ConnectionError):
    """ a request found no working connection (the transport() of ui_access makes it 'no connection') """


def fingerprint_of(der: bytes) -> str:
    """ the pin of a certificate: SHA-256 of its DER form, 64 lowercase hex characters without colons """
    return hashlib.sha256(der).hexdigest()


def norm_pin(pin):
    """ None, or the pin as 64 lowercase hex characters (colons and case of a copied fingerprint are allowed) """
    if pin is None:
        return None
    if not isinstance(pin, str):
        raise TypeError('pin must be a str or None')
    text = pin.replace(':', '').strip().lower()
    if not PIN_RE.match(text):
        raise ValueError('pin must be the SHA-256 of the certificate (64 hex characters)')
    return text


def is_local_host(host: str) -> bool:
    """ this computer: plain HTTP is allowed only here (an SSH tunnel, fern_gui.md §2) """
    name = str(host or '').strip().strip('[]').lower()
    if name == 'localhost':
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def loopback_address(host: str, port: int):
    """ plain HTTP (SECURITY>WEB-50 KANN 1): the address to connect to - the name resolved, and only if every address
    it resolves to is loopback (a 'localhost' bent in /etc/hosts never gets the password); None otherwise """
    if not is_local_host(host):
        return None
    try:
        infos = socket.getaddrinfo(str(host).strip('[]'), port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return None
    addrs = [info[4][0] for info in infos]
    try:
        if not addrs or not all(ipaddress.ip_address(a.split('%')[0]).is_loopback for a in addrs):
            return None
    except ValueError:
        return None
    return addrs[0]


def is_private_address(host) -> bool:
    """ N199: is host (an IP address as text, '[...]' allowed) a private one (core.security.private_source)?
    No name resolution; anything else, or an error of the helper: False. For the profile check of the GUI
    (gui/remote_connect/connect_model), which may import only the facade (test_ui_port_arch_s2) """
    try:
        from core.security.private_source import is_private_source
        return is_private_source(str(host).strip().strip('[]')) is True
    except Exception:       # noqa: BLE001 - fail closed
        return False


def plain_address(host: str, port: int, public_ok: bool = False):
    """ N199 (home network without TLS): the address to connect to without TLS - the name resolved, and only if
    every address it resolves to is a private one (core.security.private_source: loopback, 10/8, 172.16/12,
    192.168/16, link-local, fc00::/7; never CGNAT or a public one); None otherwise (fail closed).
    public_ok (KOORDINATION>WEB-68, the user's decision 29.12.): the user confirmed the warning for this target
    (plain_is_public, PlainConsent) - then any address it resolves to """
    try:
        infos = socket.getaddrinfo(str(host).strip().strip('[]'), port, type=socket.SOCK_STREAM)
        addrs = [info[4][0] for info in infos]
        if not addrs:
            return None
        if public_ok is not True:
            from core.security.private_source import is_private_source
            if not all(is_private_source(a) is True for a in addrs):
                return None
    except Exception:       # noqa: BLE001 - no name, no helper, any error: no plain connection
        return None
    return addrs[0]


def plain_is_public(host: str, port: int) -> bool:
    """ WEB-68: would a connection without TLS to host leave the home network (password and contents in clear text
    through the internet)? The GUI warns before such a connect (dialog with cancel). A name that does not resolve,
    or any error: True (warn rather than not) """
    return plain_address(host, port) is None


def plain_target(host: str, port: int) -> str:
    """ the key of a target for PlainConsent: host as typed (lower case, without brackets) and port """
    return f'{str(host or "").strip().strip("[]").lower()}:{int(port)}'


class PlainConsent:
    """ WEB-68 "remember for this target": the targets the user confirmed the warning for (no TLS to a public
    address). One JSON list in path (0600, written whole by a rename); never a password or an address the name
    resolved to - the key is what the user typed. Read errors: nothing remembered (the warning comes again). """
    MAX = 64

    def __init__(self, path: str):
        self.path = str(path)
        self._lock = threading.Lock()

    def _read(self) -> list:
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return []
        return [k for k in data if isinstance(k, str)][:self.MAX] if isinstance(data, list) else []

    def _write(self, keys: list) -> bool:
        """ a new temporary file of its own in the same folder (mkstemp: 0600, never one that is there already,
        SECURITY>WEB-100 KANN 1), then a rename """
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix='.plain_ok.', dir=os.path.dirname(os.path.abspath(self.path)))
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                if hasattr(os, 'fchmod'):           # mkstemp makes 0600 already; a umask never widens it
                    os.fchmod(f.fileno(), 0o600)
                json.dump(keys[-self.MAX:], f)
            os.replace(tmp, self.path)
            tmp = None
            return True
        except OSError as ex:
            logger.warning(f'Remote GUI: confirmed targets not stored ({type(ex).__name__})')
            return False
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def known(self, host: str, port: int) -> bool:
        with self._lock:
            return plain_target(host, port) in self._read()

    def remember(self, host: str, port: int) -> bool:
        key = plain_target(host, port)
        with self._lock:
            keys = [k for k in self._read() if k != key]
            return self._write(keys + [key])

    def forget(self, host: str, port: int) -> bool:
        key = plain_target(host, port)
        with self._lock:
            keys = self._read()
            return key not in keys or self._write([k for k in keys if k != key])


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(str(host).strip('[]'))
        return True
    except ValueError:
        return False


def _error_text(cls: str, msg) -> str:
    """ 'Class: text' - the class of §7 in front (connect_model.error_kind), the text through safe_text """
    text = safe_text(str(msg or ''), 160)
    return f'{cls}: {text}' if text else str(cls)


class _Conn:
    """ one connection to the listener. open() pins the certificate before anything is sent on it """

    def __init__(self, host: str, port: int, tls: bool, pin, plain_public_ok: bool = False):
        self.host, self.port, self.tls, self.pin = host, port, tls, pin
        self.plain_public_ok = plain_public_ok is True
        self.http = None
        self.last = (0, 0.0)            # (bytes, seconds) of the last request that got an answer (PRIO 168)

    def open(self, timeout: float = CONNECT_TIMEOUT_S):
        target = self.host.strip('[]')
        if not self.tls:
            target = plain_address(self.host, self.port, public_ok=self.plain_public_ok)
            if target is None:          # N199: plain outside the home network only after the warning (WEB-68)
                raise ConnectionRefusedError('plain HTTP to a public address: not confirmed')
        sock = socket.create_connection((target, self.port), timeout=timeout)
        try:
            if self.tls:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.check_hostname = False          # the pin decides (a station's own certificate, no CA)
                ctx.verify_mode = ssl.CERT_NONE
                sock = ctx.wrap_socket(sock, server_hostname=None if _is_ip(self.host) else self.host)
                der = sock.getpeercert(binary_form=True) or b''
                seen = fingerprint_of(der)
                if self.pin is None:
                    raise CertProblem('CertUnknown', seen)
                if not hmac.compare_digest(seen, self.pin):
                    raise CertProblem('CertChanged', seen)
        except BaseException:
            sock.close()
            raise
        conn = http.client.HTTPConnection(self.host.strip('[]'), self.port, timeout=timeout)
        conn.auto_open = 0          # never a new connection behind our back (it would carry no pin check)
        conn.sock = sock
        self.http = conn
        return self

    def request(self, method: str, way: str, body=None, token: str = '', timeout: float = REQUEST_TIMEOUT_S):
        """ (status, dict); Lost on any transport error (the connection is closed then). close() from another
        thread (NetClient.close while the events thread waits here) is such an error too: the socket is held
        here, and an AttributeError of a connection closed under it counts as 'closed' (TESTWACHE-114, WEB-51) """
        conn = self.http
        sock = conn.sock if conn is not None else None
        if sock is None:
            raise Lost(NO_CONNECTION)
        headers = {'Accept': 'application/json'}
        data = None
        if body is not None:
            data = wire.dumps(body).encode('utf-8')
            headers['Content-Type'] = 'application/json; charset=utf-8'
        started = time.monotonic()
        if token:
            headers['Authorization'] = f'Bearer {token}'
        try:
            sock.settimeout(timeout)
            conn.request(method, PREFIX + way, body=data, headers=headers)
            resp = conn.getresponse()
            length = resp.getheader('Content-Length')
            if length and length.strip().isdigit() and int(length) > ANSWER_MAX:
                raise ValueError('answer too large')    # not read: the connection is built anew (§5.3, S4)
            raw = resp.read(ANSWER_MAX + 1)
            status = resp.status
            # PRIO 168: bytes on the line and the whole time of this request, for the client's LinkMeter
            self.last = (len(raw) + (len(data) if data else 0), time.monotonic() - started)
            if resp.will_close:
                self.close()
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as ex:
            # AttributeError: http.client after a close() of another thread (sock / fp None) - closed, no traceback
            self.close()
            raise Lost(f'{NO_CONNECTION} ({type(ex).__name__})') from None
        if len(raw) > ANSWER_MAX:
            self.close()
            raise Lost(f'{NO_CONNECTION} (answer too large)')
        if len(raw) > wire.MAX_TEXT_BYTES and self.http is not None and not way.startswith('events'):
            # TW-P147-1: an answer read whole on a connection that stays open - only too large (an older core sends
            # it so): the caller gets JobFailed with the reason, the connection stays. The event stream keeps the
            # old way (Lost, heal): it cannot skip an answer
            log_throttled(logger, logging.WARNING, ('ui_net_too_large', way.split('?')[0]),
                          f"NetClient: answer to '{way.split('?')[0]}' too large ({len(raw)} bytes, at most "
                          f"{wire.MAX_TEXT_BYTES}) - dropped, the connection stays")
            return 413, {'error': 'JobFailed',
                         'msg': f'result too large ({len(raw)} bytes, at most {wire.MAX_TEXT_BYTES})'}
        try:
            answer = wire.loads(raw.decode('utf-8')) if raw else {}
        except (ValueError, UnicodeDecodeError):
            self.close()
            raise Lost(f'{NO_CONNECTION} (no wire data)') from None
        if not isinstance(answer, dict):
            self.close()
            raise Lost(f'{NO_CONNECTION} (no wire data)')
        return status, answer

    def close(self):
        conn, self.http = self.http, None
        if conn is not None:
            try:
                conn.close()
            except Exception:       # noqa: BLE001 - closing a dead socket
                pass


class _NetSub:
    """ a subscription: events wait here until poll() (or drain(), the collector's way) hands them over """

    def __init__(self, handler, kinds, name):
        self.handler = handler
        self.kinds = None if kinds is None else frozenset(kinds)
        self.name = name
        self._items = collections.deque()
        self._lock = threading.Lock()

    def wants(self, kind: str) -> bool:
        return self.kinds is None or kind in self.kinds

    def put(self, kind: str, fields: dict):
        with self._lock:
            if len(self._items) >= SUB_QUEUE_MAX:
                dropped = len(self._items)
                self._items.clear()
                self._items.append(('resync', {'dropped': dropped}))
                return
            self._items.append((kind, fields))

    def has_work(self) -> bool:
        return bool(self._items)

    def drain(self, budget_s: float = 0.02, max_n: int = 200) -> int:
        end = time.monotonic() + budget_s
        n = 0
        while n < max_n:
            with self._lock:
                if not self._items:
                    break
                kind, fields = self._items.popleft()
            n += 1
            try:
                self.handler(kind, fields)
            except Exception:       # noqa: BLE001 - one handler never stops the others
                logger.exception(f'NetClient: handler of {self.name} failed on {kind}')
            if time.monotonic() > end:
                break
        return n


class NetClient(UiClient):
    origin = 'net'

    def __init__(self, host: str, port: int, tls: bool = True, pin=None, plain_public_ok: bool = False):
        """ plain_public_ok (WEB-68): the user confirmed the warning - without TLS also to a public address """
        if not isinstance(host, str) or not host.strip():
            raise TypeError('host must be a non-empty str')
        if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
            raise TypeError('port must be an int 1-65535')
        self.host, self.port, self.tls, self.pin = host.strip(), port, bool(tls), norm_pin(pin)
        self.plain_public_ok = plain_public_ok is True
        self.role = 'viewer'
        self.client_id = ''
        self.remote_system = False
        self.query_names = None                 # queries the core lets this login ask (login answer); None: unknown
        self.slow_names = None                  # GUI-2-124: the slow ones of them (login answer); None: unknown
        self._slow_listed = False               # slow_names came from the core's list (not only learnt, _learn_slow)
        self._refused = {}                      # P176: name outside the login's list -> (refusal text, until or None)
        self.command_names = None               # PRIO 137: commands the core lets this login send (login answer)
        self.state = 'closed'
        self.why = ''
        self._since = time.time()
        self._lock = threading.RLock()
        self._ctl_lock = _CtlLock()             # one request at a time on the control connection, GUI thread first
        self._yield = threading.local()         # CORE-229: this thread's requests yield to the GUI thread (yielding)
        self._jd_lock = threading.Lock()        # job_done of the stream against binding a job id to its ticket
        self._gen = 0                           # one per login: threads of an older one stop
        self._ctl = self._ev = None
        self._token = ''
        self._call = ''
        self._seq = 0
        self._versions = {}
        self._subs = []
        self._outbox = collections.deque()      # done calls for poll(), in order
        self._sendq = queue.Queue()
        self._sender = None
        self._events_thread = None
        self._recent = collections.OrderedDict()    # job id -> job_done fields (seen before it was bound)
        self._tickets = AsyncTickets(MAX_OPEN_ASYNC[self.origin])
        self._calls = AsyncTickets(MAX_OPEN_CALLS[self.origin])
        self._call_keys = itertools.count(1)
        self._book = PendingCalls()
        self._closed = False
        self._open_marks = {}                   # SECURITY>WEB-82: ticket of a marked query_async -> secret
        self._resume = ''                       # TB-FG-2: the resume secret of the login - memory only, never logged
        self._resume_s = 0.0
        self.result_limit = assemble.CLIENT_LIMIT      # §5.3: the largest result taken in parts (<= 64 MiB)
        self._part_bytes = None                         # the login's part size; None: the core sends no parts
        self._assembling = threading.BoundedSemaphore(ASSEMBLE_AT_ONCE)  # results put together at once (§5.3)
        self._meter = link_meter.LinkMeter()           # PRIO 168: the line, from the requests it carries
        self._parts_way = True                         # the core knows POST parts (False after a refusal of it)
        self._tuned_at = 0.0
        self._progress = {}                            # ticket -> (n, of) of a transfer being fetched (load display)
        self._job_ticket = {}                          # job id -> ticket of a query_async (its job_done transfer)

    # ------------------------------------------------------------------ properties
    @property
    def server(self) -> str:
        host = f'[{self.host}]' if ':' in self.host and not self.host.startswith('[') else self.host
        return f'{host}:{self.port}'

    # ------------------------------------------------------------------ login
    def login_async(self, call: str, password: str, done) -> int:
        if not isinstance(call, str) or not call.strip():
            raise TypeError('call must be a non-empty str')
        return self._start_login(call.strip().upper(), password, done, 'login')

    def relogin_async(self, password: str, done) -> int:
        if not self._call:
            raise RuntimeError('relogin_async without a login before')
        return self._start_login(self._call, password, done, 'relogin')

    def _start_login(self, call, password, done, why) -> int:
        if not isinstance(password, str):
            raise TypeError('password must be a str')
        if not callable(done):
            raise TypeError('done must be callable')
        if self._closed:
            raise RuntimeError('NetClient: closed')
        with self._lock:
            old = self._end_login_locked()
            self._gen += 1
            gen = self._gen
            self._call = call
            self._resume, self._resume_s = '', 0.0
            self._set_state('connecting', '')
        self._forget_recent()
        self._logout_quietly(old)
        if old:
            self._end_open()            # the tickets of the login before end here, as on a lost login
        self._ensure_sender()
        self._sendq.put(lambda: self._login(gen, call, password, done, why))
        return gen

    def _login(self, gen, call, password, done, why):
        """ sender thread: pinned connection, then the login request, then the event connection """
        info, error = self._login_steps(gen, call, password)
        password = None         # noqa: F841 - kept nowhere after the request
        with self._lock:
            if gen != self._gen:
                return          # a newer login or close() took over: this one is dropped
            if error:
                self._close_conns_locked()
                self._token = ''
                self._set_state('closed', '')
                self._outbox.append((done, (False, error, info)))
                return
            self._set_state('connected', why)
            self._outbox.append((done, (True, '', info)))
            self._emit_state_locked(why)
            self._events_thread = threading.Thread(target=self._events_loop, args=(gen,), daemon=True,
                                                   name='NetClient-events')
            self._events_thread.start()

    def _login_steps(self, gen, call, password) -> tuple:
        """ (info, '') or (info or None, 'Class: text'); nothing of the password in either """
        if not self.tls and plain_address(self.host, self.port, public_ok=self.plain_public_ok) is None:
            # WEB-68: a public address without TLS only after the warning (plain_public_ok); no name: no connect
            return None, 'Refused: without TLS only after the warning to a public address'
        try:
            ctl = self._open()
        except CertProblem as ex:
            return {'fingerprint': ex.fingerprint}, f'{ex.kind}: the certificate of the station is not the known one'
        except OSError as ex:
            return None, f'NoConnection: {type(ex).__name__}'
        body = {'call': call, 'password': password, 'proto': list(PROTOS), 'popt_ver': _own_version(),
                'client': CLIENT_NAME, 'caps': [assemble.CAP], 'parts': {'want': link_meter.START_WANT}}
        try:
            with self._ctl_lock:
                status, answer = ctl.request('POST', 'login', body)
        except Lost as ex:
            return None, f'NoConnection: {ex}'
        finally:
            body = None         # noqa: F841 - the password leaves this scope with the request
        if status != 200 or not isinstance(answer.get('token'), str):
            ctl.close()
            return None, _error_text(answer.get('error') or 'NoConnection', answer.get('msg'))
        token = answer['token']
        role = answer.get('role') if answer.get('role') in ('viewer', 'operator', 'admin') else 'viewer'
        with self._lock:
            if gen != self._gen:
                ctl.close()
                return None, 'NoConnection: replaced'
            self._ctl, self._token = ctl, token
            self.role, self.client_id = role, str(answer.get('client_id') or '')
            self.remote_system = answer.get('remote_system') is True
            names = answer.get('queries')
            self.query_names = frozenset(n for n in names if isinstance(n, str)) if isinstance(names, list) else None
            self._refused = {}                  # a new login: its own lists, the core asked again
            names = answer.get('slow_queries')
            self._slow_listed = isinstance(names, list)
            self.slow_names = frozenset(n for n in names if isinstance(n, str)) if self._slow_listed else None
            names = answer.get('commands')
            self.command_names = frozenset(n for n in names if isinstance(n, str)) if isinstance(names, list) \
                else None
            self._seq, self._versions = 0, {}
            self._take_resume(answer)
            self._take_parts(answer)
        try:
            self._attach(gen, answer.get('ticket'))
        except CertProblem as ex:
            self._logout_quietly((ctl, token))
            return {'fingerprint': ex.fingerprint}, f'{ex.kind}: the certificate of the station is not the known one'
        except (OSError, RuntimeError) as ex:
            self._logout_quietly((ctl, token))
            return None, f'NoConnection: events ({type(ex).__name__})'
        warn = [w for w in answer.get('warn') or [] if isinstance(w, str)]
        return {'role': role, 'remote_system': self.remote_system, 'proto': str(answer.get('proto') or ''),
                'popt_ver': str(answer.get('popt_ver') or ''), 'warn': warn, 'fingerprint': self.pin or ''}, ''

    def _open(self) -> _Conn:
        return _Conn(self.host, self.port, self.tls, self.pin, self.plain_public_ok).open()

    def _attach(self, gen, ticket):
        """ a new event connection, bound by the one-time ticket (§4.3) """
        if not isinstance(ticket, str):
            raise RuntimeError('no ticket')
        ev = self._open()
        try:
            status, answer = ev.request('POST', 'events/attach', {'ticket': ticket}, self._token)
        except Lost:
            ev.close()
            raise
        if status != 200:
            ev.close()
            raise RuntimeError(str(answer.get('error') or 'attach refused'))
        with self._lock:
            if gen != self._gen:
                ev.close()
                raise RuntimeError('replaced')
            old, self._ev = self._ev, ev
            if not self._seq:
                self._seq = int(answer.get('seq') or 0)
        if old is not None:
            old.close()

    # ------------------------------------------------------------------ step-up
    def step_up_async(self, password: str, done) -> int:
        if not isinstance(password, str):
            raise TypeError('password must be a str')
        if not callable(done):
            raise TypeError('done must be callable')
        gen = self._gen
        self._ensure_sender()
        self._sendq.put(lambda: self._step_up(gen, password, done))
        return gen or 1

    def _step_up(self, gen, password, done):
        no_conn = _error_text('NoConnection', NO_CONNECTION)
        try:
            status, answer = self._ctl_request(gen, 'step_up', {'password': password})
        except Lost:
            result = (False, no_conn, None)
        else:
            # R72 hunt (KOORDINATION): only the listener's refusal (403 Refused: wrong password, brake, not admin)
            # is a failed step-up - the dialog counts those against the login brake. A login that ended (401), a
            # listener going down (503) is no connection; a limit (429) and the rest keep their class. Before every
            # one of them read 'step-up failed', and the dialog counted a right password as a wrong one
            if status == 200 and answer.get('ok') is True:
                result = (True, '', int(answer.get('valid_s') or 0))
            elif status == 403 and answer.get('error') == 'Refused':
                result = (False, STEP_UP_FAILED, None)
            elif status in (401, 503):
                result = (False, no_conn, None)
            else:
                ex = self._refusal(answer, commands.CommandRefused)
                cls = str(answer.get('error') or type(ex).__name__)
                text = str(ex)
                if isinstance(ex, Lost):
                    text = no_conn
                elif not text.startswith(cls):
                    text = _error_text(cls, text)
                result = (False, text, None)
        password = None     # noqa: F841
        with self._lock:
            self._outbox.append((done, result))

    # ------------------------------------------------------------------ queries
    def query(self, name: str, /, **args):
        gen = self._gen
        status, answer = self._ctl_request(gen, 'query', {'name': name, 'args': args})
        if status != 200:
            raise self._refusal(answer, QueryRefused)
        if 'transfer' in answer:
            try:
                value = self._pull(gen, name, answer)
            except JobFailed as ex:
                if not _gone_again(name, ex):
                    raise
                # WEB-151 (N1 narrowed): a reading query whose transfer is gone is asked ONCE again, then the error
                status, answer = self._ctl_request(gen, 'query', {'name': name, 'args': args})
                if status != 200:
                    raise self._refusal(answer, QueryRefused)
                value = self._pull(gen, name, answer) if 'transfer' in answer else answer.get('value')
            answer = dict(answer, value=value)
        self._note_version(name, answer)
        if 'job_id' in answer and 'value' not in answer:
            self._learn_slow(name)
            return int(answer['job_id'])
        return answer.get('value')

    def _learn_slow(self, name):
        """ GUI-2-124: the core answered a query with a job - it is slow. An older core sends no slow_queries with the
        login: the name joins slow_names here, so the GUI (ui_access.query_slow) never takes the job id as the value
        and asks it the slow way from then on. Only a name of the login's list (a broken answer heaps up nothing) """
        with self._lock:
            offered = self.query_names
            if isinstance(name, str) and isinstance(offered, frozenset) and name in offered:
                self.slow_names = frozenset(self.slow_names or ()) | {name}

    @contextlib.contextmanager
    def yielding(self):
        """ KOORDINATION>CORE-229: the requests of this (background) thread inside yield to the GUI thread - each
        waits until the GUI thread asked nothing for YIELD_QUIET_S, and the GUI thread waits for one on the line up
        to YIELD_HOLD_WAIT_S instead of refusing it CtlBusy after TK_LOCK_WAIT_S. For a preload (the remote
        config's loader); in the GUI thread nothing changes. Nesting is fine """
        before = getattr(self._yield, 'on', False)
        self._yield.on = threading.current_thread() is not threading.main_thread()
        try:
            yield self
        finally:
            self._yield.on = before

    def query_marked(self, name: str, /, **args) -> tuple:
        """ SECURITY>WEB-82: (value, secret) of a synchronous query - secret is True unless the station said False
        (an older core without the mark: fail closed). The GUI never keeps a secret answer (ui_access) """
        status, answer = self._ctl_request(self._gen, 'query', {'name': name, 'args': args})
        if status != 200:
            raise self._refusal(answer, QueryRefused)
        secret = answer.get('secret') is not False
        if not secret:
            self._note_version(name, answer)
        if 'job_id' in answer and 'value' not in answer:
            self._learn_slow(name)
            return int(answer['job_id']), True
        return answer.get('value'), secret

    def query_reveal(self, name: str, /, **args):
        gen = self._gen
        status, answer = self._ctl_request(gen, 'query', {'name': name, 'args': args, 'reveal': True})
        if status != 200:
            raise self._refusal(answer, QueryRefused)
        if 'transfer' in answer:
            return self._pull(gen, name, answer)
        return answer.get('value')

    # ------------------------------------------------------------------ §5.3 large results in parts
    def _pull(self, gen, name, answer, key=None):
        """ the value of a transfer answer (part 0 in it), pulled part by part on the control connection;
            JobFailed 'transfer broken: ...' / 'transfer gone' (never a half result), Lost passes """
        try:
            return self._assemble(gen, answer.get('transfer'), answer.get('part'), answer.get('secret') is True, key)
        except assemble.Broken as ex:
            log_throttled(logger, logging.WARNING, ('ui_net_transfer', str(name)[:60]),
                          f"NetClient: '{safe_text(str(name), 60)}' {ex}")
            raise JobFailed(f'{name}: {ex}') from None

    def _assemble(self, gen, meta, part0, secret, key=None):
        """ key: the ticket whose load display shows this transfer (progress()) """
        tid = meta.get('id') if isinstance(meta, dict) else None
        if not self._assembling.acquire(timeout=REQUEST_TIMEOUT_S):
            self._cancel_transfer(gen, tid)
            raise assemble.Broken(f'busy: {ASSEMBLE_AT_ONCE} large results are being fetched')
        # PRIO 168: the part size of THIS transfer (SECURITY>WEB-91 SOLL 2); an older core names none: the login's
        size = meta.get('part_bytes') if isinstance(meta, dict) else None
        part_bytes = size if isinstance(size, int) and not isinstance(size, bool) else self._part_bytes
        main = threading.current_thread() is threading.main_thread()
        try:
            def fetch(n):
                for wait in PART_BUSY_WAITS_S + (None,):
                    status, got = self._ctl_request(gen, 'part', {'transfer': tid, 'n': n}, part=True)
                    if status != 429:
                        break
                    if wait is None or main:        # the GUI thread never sleeps here
                        raise assemble.Broken(f'{assemble.BROKEN}: too many requests')
                    time.sleep(_retry_s(got, wait))     # SOLL 1: the brake counts parts too - wait, never a loop
                if status == 410:
                    raise assemble.Broken(TRANSFER_GONE)
                if status != 200:
                    why = _error_text(got.get('error') or 'JobFailed', got.get('msg'))
                    raise assemble.Broken(f'{assemble.BROKEN}: {why}')
                return got

            def progress(n, of):
                if key is not None and of >= PROGRESS_MIN_PARTS:
                    self._progress[key] = (n, of)
            return assemble.assemble(meta, part0, fetch, part_bytes, min(self.result_limit,
                                                                         assemble.CLIENT_LIMIT_MAX), secret,
                                     progress=progress)
        finally:
            self._progress.pop(key, None)
            self._assembling.release()
            self._cancel_transfer(gen, tid)     # whole or broken: the core frees it now (idempotent)

    # ------------------------------------------------------------------ PRIO 168 part size of this login
    def _maybe_tune(self, gen):
        """ after a request: ask the core for the part size the measured line wants - at most every TUNE_EVERY_S,
        only when it differs by TUNE_RATIO, never from the GUI thread's request (the sender thread sends it) """
        size = self._part_bytes
        if not self._parts_way or size is None:
            return
        now = time.monotonic()
        if now - self._tuned_at < TUNE_EVERY_S:
            return
        want = self._meter.want()
        if size / TUNE_RATIO < want < size * TUNE_RATIO:
            return
        self._tuned_at = now
        self._ensure_sender()
        self._sendq.put(lambda: self._send_parts(gen, want))

    def _send_parts(self, gen, want):
        try:
            status, answer = self._ctl_request(gen, 'parts', {'want': want})
        except (Lost, CtlBusy):
            return
        got = answer.get('part_bytes')
        if status == 200 and isinstance(got, int) and not isinstance(got, bool) and \
                assemble.PART_BYTES_RANGE[0] <= got <= assemble.PART_BYTES_RANGE[1]:
            with self._lock:
                if gen == self._gen:
                    self._part_bytes = got
            return
        if status == 429:
            return              # the core's brake: next time
        self._parts_way = False     # an older core: it keeps its size, never asked again in this client
        log_throttled(logger, logging.INFO, ('netclient_parts_way', status),
                      f'NetClient: the station sets no part size (POST parts: {status}) - its own size stays')

    def progress(self, ticket):
        """ PRIO 168 load display: (parts fetched, parts) of the large result of a query_async ticket while it is
        fetched (from PROGRESS_MIN_PARTS parts on), else None. Local only: nothing of it goes over the net """
        return self._progress.get(ticket)

    def _pull_ticket(self, gen, ticket, name, answer, body=None):
        """ body: the query to send once again after a 410 (WEB-151); None - it was sent again already """
        try:
            value = self._pull(gen, name, answer, key=ticket)
        except JobFailed as ex:
            if body is not None and _gone_again(name, ex):
                self._send_query(gen, ticket, name, body, again=True)
                return
            self._tickets.answer(ticket, False, _error_text('JobFailed', str(ex)), None)
            return
        except Lost:
            self._tickets.answer(ticket, False, NO_CONNECTION, None)
            return
        if not answer.get('secret'):
            self._note_version(name, answer)
        self._tickets.answer(ticket, True, '', value)

    def _cancel_transfer(self, gen, tid):
        if not isinstance(tid, str):
            return
        try:
            self._ctl_request(gen, 'part', {'transfer': tid, 'cancel': True})
        except (Lost, CtlBusy):
            pass                # the login's end (or PART_IDLE_S) frees it in the core anyway

    def _pull_job(self, gen, fields):
        """ a job_done that announced a transfer: fetched in its own thread (never in the events thread), then
            delivered as if it had come with its result. A query that fails gets ok False; a command ran -
            ok stays, result_lost says why (PLAN-PROTOKOLL>CORE-2 M1) """
        out = {k: v for k, v in fields.items() if k != 'transfer'}
        key, name, body = self._job_ticket.pop(fields.get('id'), None) or (None, '', None)
        try:
            out['result'] = self._assemble(gen, fields.get('transfer'), None, fields.get('secret') is True, key)
        except (assemble.Broken, Lost) as ex:
            why = str(ex) if isinstance(ex, assemble.Broken) else NO_CONNECTION
            if key is not None and body is not None and is_query_job(fields.get('name')) and \
                    _gone_again(name, ex):
                # WEB-151: the slow query's result transfer is gone - the query once again, its ticket moves along
                self._send_query(gen, key, name, body, again=True, old_job=fields.get('id'))
                return
            log_throttled(logger, logging.WARNING, ('ui_net_transfer', 'job_done'), f'NetClient: job_done {why}')
            if is_query_job(fields.get('name')):
                out.update(ok=False, error=why, result=None)
            else:
                out.update(result=None, result_lost=why)
        with self._lock:
            if gen != self._gen:
                return
        self._take_event('job_done', out)

    def snapshot_version(self, name: str) -> int:
        return int(self._versions.get(name, 0))

    def snapshot_versions(self, names) -> dict:
        if not isinstance(names, (list, tuple)) or len(names) > queries.SNAP_NAMES_MAX or \
                not all(isinstance(n, str) for n in names):
            raise ValueError(f'snapshot_versions: a list of at most {queries.SNAP_NAMES_MAX} names')
        versions = self._versions
        return {n: int(versions[n]) for n in names if n in versions}

    def query_async(self, name: str, args=None, done=None, owner=None, reveal: bool = False,
                    marked: bool = False) -> int:
        """ marked (SECURITY>WEB-82): done gets (value, secret) as its result - secret True unless the station said
        False for this answer (a job answer, an older core: True, fail closed) """
        if not isinstance(reveal, bool):
            raise TypeError('reveal must be a bool')
        if marked is True and done is not None:
            done = self._marked_done(done)
        q = queries.QUERIES.get(name)
        offered = self.query_names
        probe, refused = False, None
        if q is None and not (isinstance(offered, frozenset) and name in offered):
            # P176 (KOORDINATION>WEB-66): a name outside the login's list - the core is asked once per login, as the
            # sync way asks it, and its reason ('unknown query', "needs the switch 'remote system' ...") is the
            # answer; later asks get that reason here, not sent (PRIO 137: no refusal on the line each tick)
            with self._lock:
                kept = self._refused.get(name) if isinstance(name, str) else None
                if kept is not None and kept[1] is not None and time.monotonic() >= kept[1]:
                    del self._refused[name]                 # SOLL 2: past REFUSED_FOR_S - the core asked again
                    kept = None
                refused = kept[0] if kept is not None else None
                full = len(self._refused) >= REFUSED_KEEP
            if not isinstance(name, str) or not name or (refused is None and full):
                log_throttled(logger, logging.WARNING, ('ui_async_refused', 'net', '(unregistered)'),
                              "NetClient: query_async '(unregistered)' refused: unknown query")
                return 0
            probe = refused is None
        # R73: the answer comes as job_done over the stream after the core's round - as long as locally (a long core
        # round must not let it run out), never shorter than one request. PRIO 137: an area query this process does
        # not know (only in the login's list) may be slow: the long deadline - unless the core's list of slow ones
        # (GUI-2-124 slow_queries) leaves it out; learnt names alone (an older core) never shorten it
        if q is not None:
            slow = q.slow
        else:
            slow = not self._slow_listed or name in (self.slow_names or ())
        deadline = queries.SLOW_DEADLINE_S if slow else max(REQUEST_TIMEOUT_S, queries.ASYNC_DEADLINE_S)
        # PRIO 200: slow, reveal and probe leave SMALL_RESERVE places to the small ones (the core's bound is the same)
        big = slow or reveal or probe
        ticket = self._tickets.new(name, done, owner, deadline, reserve_free=SMALL_RESERVE if big else 0)
        if not ticket:
            log_throttled(logger, logging.WARNING, ('ui_async_full', 'net', 'reserve' if big else 'full', name),
                          f"NetClient: '{name}' refused: too many open queries")
            return 0
        if refused is not None:
            self._tickets.answer(ticket, False, refused, None)     # the core's own reason, done from poll()
            return ticket
        body = {'name': name, 'args': dict(args or {}), 'async': True}
        if reveal:
            body['reveal'] = True
        if marked is True and done is not None:
            done.ticket = ticket
            with self._lock:
                self._open_marks[ticket] = True     # secret until the answer says False
        gen = self._gen
        self._ensure_sender()
        self._sendq.put(lambda: self._send_query(gen, ticket, name, body, probe))
        return ticket

    def _is_small(self, name, body, probe: bool) -> bool:
        """ PRIO 200 (hunt R82): the core's slow list counts for the names this process does not know """
        return _is_small(name, body, probe, self.slow_names if self._slow_listed else None)

    def _send_query(self, gen, ticket, name, body, probe: bool = False, attempt: int = 0, again: bool = False,
                    old_job=None):
        """ probe: a name outside the login's list (P176) - a refusal of the core is kept as its answer;
        old_job: the job id the ticket hangs on - a slow query asked again after its result transfer was gone
        (WEB-151): the ticket moves to the new job (AsyncTickets.rebind_job), the old one hits no ticket any more """
        try:
            status, answer = self._ctl_request(gen, 'query', body, small=self._is_small(name, body, probe))
        except Lost:
            self._tickets.answer(ticket, False, NO_CONNECTION, None)
            return
        if status == 429 and 'retry_s' in answer and attempt < len(PART_BUSY_WAITS_S):
            # CORE>WEB-18 (SOLL 3): the core holds too many transfers of all logins ('busy', retry_s) - sent again
            # after its wait from a timer (the sender thread never sleeps), at most len(PART_BUSY_WAITS_S) times
            wait = _retry_s(answer, PART_BUSY_WAITS_S[attempt])
            threading.Timer(wait, lambda: self._sendq.put(
                lambda: self._send_query(gen, ticket, name, body, probe, attempt + 1, again, old_job))).start()
            return
        if status != 200:
            text = _error_text(answer.get('error') or 'QueryRefused', answer.get('msg'))
            if probe and status in (403, 404) and answer.get('error') not in REFUSED_NEVER:
                msg = str(answer.get('msg') or '')
                # SECURITY>WEB-96: unknown or core-only for the login; anything else (the switch 'remote system', a
                # role) may end while logged in - kept REFUSED_FOR_S only
                until = None if any(t in msg for t in REFUSED_FOR_GOOD) else time.monotonic() + REFUSED_FOR_S
                with self._lock:
                    if gen == self._gen and len(self._refused) < REFUSED_KEEP:
                        self._refused[name] = (text, until)
            self._tickets.answer(ticket, False, text, None)
            return
        if 'transfer' in answer:      # the parts in their own thread: the sender goes on with other requests
            threading.Thread(target=self._pull_ticket, args=(gen, ticket, name, answer, _once_more(body, again)),
                             daemon=True, name='NetClient-parts').start()
            return
        if 'value' in answer:
            if not answer.get('secret'):
                self._note_version(name, answer)
            if answer.get('secret') is False:
                with self._lock:
                    if ticket in self._open_marks:
                        self._open_marks[ticket] = False
            self._tickets.answer(ticket, True, '', answer.get('value'))
            return
        job_id = answer.get('job_id')
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            self._tickets.answer(ticket, False, 'QueryRefused: no job id', None)
            return
        with self._jd_lock:
            if old_job is None:
                self._tickets.bind_job(ticket, job_id)
            elif not self._tickets.rebind_job(ticket, old_job, job_id):
                self._tickets.answer(ticket, False, _error_text('JobFailed', f'{name}: {TRANSFER_GONE}'), None)
                return
            self._job_ticket[job_id] = (ticket, name, _once_more(body, again))   # job_done transfer: display, 410
            while len(self._job_ticket) > RECENT_DONE_MAX:
                self._job_ticket.pop(next(iter(self._job_ticket)))
            early = self._early(job_id)
        if early is not None:
            self._tickets.answer_job(job_id, *self._job_end(early[1]))

    def _marked_done(self, done):
        """ the done of a marked query_async: (value, secret); the mark of its ticket is read once """
        client = self

        def marked(ok, error, result):
            with client._lock:
                secret = client._open_marks.pop(getattr(marked, 'ticket', None), True)
            done(ok, error, (result, secret) if ok else result)
        marked.ticket = None
        return marked

    # ------------------------------------------------------------------ commands
    def call(self, name: str, /, **args) -> int:
        return self._call_sync(name, args, False)

    def call_reveal(self, name: str, /, **args) -> int:
        return self._call_sync(name, args, True)

    def _call_sync(self, name, args, reveal) -> int:
        local, ends = self._book.sending(name)
        self._deliver(ends)
        if not local:
            raise CommandRefused(f'{name}: too many open commands')
        body = {'name': name, 'args': args}
        if reveal:
            body['reveal'] = True
        try:
            status, answer = self._ctl_request(self._gen, 'call', body, sent_matters=True)
        except _NotSent:
            self._book.refused(local)
            raise Lost(NO_CONNECTION) from None
        except CtlBusy:
            self._book.refused(local)       # nothing went out: refused, not unknown
            raise
        except Lost:
            self._deliver(self._book.no_answer(local))
            return local
        if status != 200:
            self._book.refused(local)
            raise self._refusal(answer, CommandRefused)
        job_id = answer.get('job_id')
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            self._deliver(self._book.no_answer(local))
            return local
        with self._jd_lock:
            got = self._book.accepted(local, job_id)
            early = self._early(job_id)
        if early is not None:
            self._book.done(job_id)     # it ended already (the subscribers had its job_done): not open any more
        return got

    def call_async(self, name: str, args=None, done=None, owner=None, reveal: bool = False) -> int:
        if not isinstance(reveal, bool):
            raise TypeError('reveal must be a bool')
        offered = self.command_names
        if name not in commands.COMMANDS and not (isinstance(offered, frozenset) and name in offered):
            # PRIO 137: an area command is in the login's list (this process has only the base table)
            log_throttled(logger, logging.WARNING, ('ui_call_async_refused', 'net', '(unregistered)'),
                          "NetClient: call_async '(unregistered)' refused: unknown command")
            return 0
        no = self._calls.new(f'call#{next(self._call_keys)}', done or _no_done, owner, float('inf'))
        if not no:
            log_throttled(logger, logging.WARNING, ('ui_call_async_refused', 'net', name, 'full'),
                          f"NetClient: call_async '{name}' refused: too many open commands")
            return 0
        body = {'name': name, 'args': dict(args or {})}
        if reveal:
            body['reveal'] = True
        gen = self._gen
        self._ensure_sender()
        self._sendq.put(lambda: self._send_call(gen, no, body))
        return CALL_TICKET_BASE + no

    def _send_call(self, gen, no, body):
        try:
            status, answer = self._ctl_request(gen, 'call', body, sent_matters=True)
        except _NotSent:
            self._calls.answer(no, False, NO_CONNECTION, None)
            return
        except Lost:
            self._calls.answer(no, False, RESULT_UNKNOWN, None)
            return
        if status != 200:
            self._calls.answer(no, False, _error_text(answer.get('error') or 'CommandRefused', answer.get('msg')),
                               None)
            return
        job_id = answer.get('job_id')
        if isinstance(job_id, bool) or not isinstance(job_id, int):
            self._calls.answer(no, False, RESULT_UNKNOWN, None)
            return
        with self._jd_lock:
            self._calls.bind_job(no, job_id)
            early = self._early(job_id)
        if early is not None:
            self._calls.answer_job(job_id, *self._job_end(early[1]))

    # ------------------------------------------------------------------ tickets
    def cancel(self, ticket: int):
        if ticket >= CALL_TICKET_BASE:
            self._calls.cancel(ticket - CALL_TICKET_BASE)
        else:
            self._tickets.cancel(ticket)

    def cancel_owner(self, owner):
        self._tickets.cancel_owner(owner)
        self._calls.cancel_owner(owner)

    # ------------------------------------------------------------------ events
    def subscribe(self, handler, kinds=None, name: str = None):
        if not callable(handler):
            raise TypeError('handler must be callable')
        sub = _NetSub(handler, kinds, name or 'net')
        with self._lock:
            self._subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)

    def poll(self) -> int:
        """ the GUI's tick: the due done calls (login, step-up, tickets), then the events of every subscription """
        n = 0
        while True:
            with self._lock:
                if not self._outbox:
                    break
                fnc, args = self._outbox.popleft()
            n += 1
            try:
                fnc(*args)
            except Exception:       # noqa: BLE001 - a done that raises is logged, never raised
                logger.exception('NetClient: done failed')
        n += self._tickets.poll() + self._calls.poll()
        with self._lock:
            subs = list(self._subs)
        for sub in subs:
            if sub.has_work():
                n += sub.drain(0.05, 1000)
        return n

    def _events_loop(self, gen):
        """ events thread of one login: the long poll; a broken event connection heals, a lost login ends it """
        while True:
            with self._lock:
                if gen != self._gen:
                    return
                ev, token, seq = self._ev, self._token, self._seq
            try:
                if ev is None:
                    raise Lost(NO_CONNECTION)
                status, answer = ev.request('GET', f'events?seq={seq}&wait={EVENTS_WAIT_S}', None, token,
                                            timeout=EVENTS_TIMEOUT_S)
            except Lost:
                if not self._heal(gen):
                    return
                continue
            if status != 200:
                self._login_gone(gen, answer)
                return
            if not self._take_bundle(gen, answer):
                return

    def _take_bundle(self, gen, answer) -> bool:
        """ False when the login ended """
        rs = answer.get('remote_system')
        changed = False
        with self._lock:
            if gen != self._gen:
                return False
            if isinstance(rs, bool) and rs != self.remote_system:
                self.remote_system, changed = rs, True
            versions = answer.get('versions')
            if isinstance(versions, dict):
                self._versions = {k: v for k, v in versions.items() if isinstance(v, int)}
        if changed:
            with self._lock:
                self._emit_state_locked('remote_system')
        if answer.get('resync') is True:
            self._resync(gen, answer.get('seq'))
        for event in answer.get('events') or []:
            if isinstance(event, dict) and isinstance(event.get('kind'), str):
                self._take_event(event['kind'], event.get('f') if isinstance(event.get('f'), dict) else {}, gen)
        with self._lock:
            if gen != self._gen:
                return False
            if answer.get('resync') is not True and isinstance(answer.get('seq'), int):
                self._seq = max(self._seq, answer['seq'])
        ended = answer.get('ended')
        if ended:
            self._lost(gen, WHY_OF.get(str(ended), str(ended)))
            return False
        return True

    def _take_event(self, kind, fields, gen=None):
        """ gen: the login whose event connection read it (None: no check - callers of tests). GCV-30: the APRS
        kinds come in their wire form and are turned back here (events.from_client_wire) - the handlers get the
        local window's types (rx_time a datetime, 'addresse') """
        from core.ui_port.events import WIRE_KINDS, from_client_wire
        if kind in WIRE_KINDS:
            try:
                fields = from_client_wire(kind, fields)
            except (TypeError, ValueError, AttributeError) as ex:
                logger.warning(f'NetClient: {kind} event not readable, left out: {ex!r}')
                return
        if kind == 'snapshot_changed':
            name, version = fields.get('name'), fields.get('version')
            if isinstance(name, str) and isinstance(version, int):
                with self._lock:
                    if version > self._versions.get(name, 0):
                        self._versions[name] = version
        if kind == 'job_done' and isinstance(fields.get('transfer'), dict):
            gen = self._gen
            threading.Thread(target=self._pull_job, args=(gen, fields), daemon=True,
                             name='NetClient-parts').start()
            return
        if kind == 'job_done':
            job_id = fields.get('id')
            if gen is not None and gen != self._gen:
                return      # P151-6: a job_done of an older login - its job ids may start at 1 again (core restart)
            with self._jd_lock:
                if self._tickets.answer_job(job_id, *self._job_end(fields)) or \
                        self._calls.answer_job(job_id, *self._job_end(fields)):
                    return
                if isinstance(job_id, int) and not isinstance(job_id, bool):
                    now = time.monotonic()
                    self._recent[job_id] = (now, fields, self._gen if gen is None else gen)
                    while self._recent and (len(self._recent) > RECENT_DONE_MAX or
                                            next(iter(self._recent.values()))[0] < now - RECENT_KEEP_S):
                        self._recent.popitem(last=False)
            if not self._book.done(job_id):
                return
        self._put(kind, fields)

    @staticmethod
    def _job_end(fields) -> tuple:
        """ (ok, error, result) for done(); a command that ran but whose result did not arrive (result_lost,
            §5.3 M1): done(True, 'ran, result not received: <why>', None) - never ok False (TW-R77-3) """
        ok = fields.get('ok') is True
        lost = fields.get('result_lost')
        if ok and lost:
            return True, lost_text(safe_text(str(lost), 200)), None
        error = '' if ok else (_error_text('JobFailed', fields.get('error')) if fields.get('error') else 'JobFailed')
        return ok, error, fields.get('result') if ok else None

    def _resync(self, gen, seq):
        """ events were lost: every open ticket ends, every open command is unknown; the subscribers read again """
        with self._lock:
            if gen != self._gen:
                return
            if isinstance(seq, int):
                self._seq = seq
        self._end_open()
        self._put('resync', {'dropped': 0})

    def _heal(self, gen) -> bool:
        """ the event connection broke: a new ticket on the control connection, a new event connection (no
        password). False when the login is gone """
        with self._lock:
            if gen != self._gen:
                return False
            if self.state == 'connected':
                self._set_state('events_lost', 'connection_closed')
                self._emit_state_locked('connection_closed')
        for wait in itertools.chain(HEAL_WAITS_S, itertools.repeat(HEAL_WAITS_S[-1])):
            time.sleep(wait)
            with self._lock:
                if gen != self._gen:
                    return False
            try:
                status, answer = self._ctl_request(gen, 'ticket', {})
            except Lost:
                return False            # _ctl_request ended the login
            if status != 200:
                self._login_gone(gen, answer)
                return False
            try:
                self._attach(gen, answer.get('ticket'))
            except CertProblem:
                self._lost(gen, 'cert_changed')
                return False
            except (OSError, RuntimeError):
                continue
            with self._lock:
                if gen != self._gen:
                    return False
                self._set_state('connected', 'events')
                self._emit_state_locked('events')
            return True
        return False

    def _login_gone(self, gen, answer):
        cls = str(answer.get('error') or '')
        self._lost(gen, 'unavailable' if cls == 'Unavailable' else 'ended')

    # ------------------------------------------------------------------ control requests
    def _ctl_request(self, gen, way, body, sent_matters: bool = False, small: bool = False,
                     part: bool = False) -> tuple:
        """ (status, answer) on the control connection of login gen; Lost (login ended) on a transport error.
        sent_matters: _NotSent when nothing went out (no connection at all).
        PRIO 200: small - a small reading query of the sender thread (_send_query), part - one part of a large result
        (_assemble): a waiting small one goes before the next part (_CtlLock); a yielding thread stays low """
        with self._lock:
            ctl, token = (self._ctl, self._token) if gen == self._gen else (None, '')
        if ctl is None or not token:
            if sent_matters:
                raise _NotSent(NO_CONNECTION)
            raise Lost(NO_CONNECTION)
        # TB-FG-4 (R75): one request at a time on the control connection; while the sender thread's request hangs
        # in a stall (up to REQUEST_TIMEOUT_S), a synchronous query of the Tk thread waited for the lock - the whole
        # GUI stood. The main thread waits TK_LOCK_WAIT_S at most, then nothing is sent; the login stays, nothing
        # is resumed. Other threads wait as before.
        # WEB-56: that is CtlBusy (a refusal, 'try again'), not 'no connection' - the connection is there. And the
        # GUI thread goes first: while it waits, the next part of a large result waits for it (_CtlLock)
        main = threading.current_thread() is threading.main_thread()
        low = not main and getattr(self._yield, 'on', False)
        small, part = small and not main and not low, part and not main and not low
        if not self._ctl_lock.acquire(main, TK_LOCK_WAIT_S if main else None, low=low, small=small, part=part):
            log_throttled(logger, logging.WARNING, ('netclient_busy', way),
                          f"NetClient: control connection busy - '{way}' from the GUI thread not sent")
            raise CtlBusy(f'{way}: {CTL_BUSY}')
        try:
            status, answer = ctl.request('POST', way, body, token)
        except Lost:
            self._stalled(gen, 'connection_closed')     # TB-FG-2: resume without password, else lost
            raise
        finally:
            self._ctl_lock.release()
        last = getattr(ctl, 'last', None)
        if isinstance(last, tuple) and len(last) == 2:
            self._meter.note(*last)
        if way != 'parts':
            self._maybe_tune(gen)
        if status == 401 and answer.get('error') == 'AuthFailed':
            self._lost(gen, 'ended')
        elif status == 503:
            self._lost(gen, 'unavailable')
        return status, answer

    @staticmethod
    def _refusal(answer, default_cls):
        cls = str(answer.get('error') or default_cls.__name__)
        msg = answer.get('msg')
        if cls == 'QueryTimeout':
            return QueryTimeout(safe_text(str(msg or ''), 160))
        if cls == 'JobFailed':
            return JobFailed(safe_text(str(msg or ''), 160))
        if cls in ('AuthFailed', 'Unavailable'):
            return Lost(NO_CONNECTION)
        if cls == default_cls.__name__:
            return default_cls(safe_text(str(msg or ''), 160))
        return default_cls(_error_text(cls, msg))       # StepUpRequired, Refused ...: the class leads the text

    def _note_version(self, name, answer):
        version = answer.get('version')
        if isinstance(version, int) and not isinstance(version, bool):
            with self._lock:
                if version > self._versions.get(name, 0):
                    self._versions[name] = version

    # ------------------------------------------------------------------ resume after a stall (TB-FG-2)
    def _take_resume(self, answer):
        """ under the lock: the resume secret of a login or resume answer (memory only, fern_gui.md §4.2a) """
        secret, keep = answer.get('resume'), answer.get('resume_s')
        ok = isinstance(secret, str) and 0 < len(secret) <= 128 and isinstance(keep, (int, float)) \
            and not isinstance(keep, bool) and keep > 0
        self._resume, self._resume_s = (secret, float(keep)) if ok else ('', 0.0)

    def _take_parts(self, answer):
        """ under the lock: §5.3 - the part size the core offers in a login or resume answer (None: no parts) """
        parts = answer.get('parts') if assemble.CAP in (answer.get('caps') or ()) else None
        size = parts.get('part_bytes') if isinstance(parts, dict) else None
        self._part_bytes = size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else None

    def _stalled(self, gen, why: str):
        """ the control connection broke: with a resume secret the login goes on on a new connection (state
        'resuming', the sender thread; never in the caller's thread - a Tk thread does not wait); else lost.
        The new login generation drops every thread of the old connections; what was open ends as on a resync
        (tickets: no connection, commands: result unknown, §5.2a) """
        with self._lock:
            if gen != self._gen or self.state in ('lost', 'closed', 'resuming'):
                return
            secret, keep = self._resume, self._resume_s
            if not secret or self._closed or self.state not in ('connected', 'events_lost'):
                resume = False
            else:
                resume = True
                self._resume, self._resume_s = '', 0.0      # single use
                self._gen += 1
                new_gen = self._gen
                self._close_conns_locked()
                self._token = ''
                self._set_state('resuming', why)
                self._emit_state_locked(why)
        if not resume:
            self._lost(gen, why)
            return
        self._end_open()
        logger.info('NetClient: connection broke - resuming the login')
        deadline = time.monotonic() + max(keep - RESUME_MARGIN_S, 1.0)
        self._ensure_sender()
        self._sendq.put(lambda: self._resume_login(new_gen, secret, deadline, why))

    def _resume_login(self, gen, secret, deadline, why):
        """ sender thread: POST resume on a new connection until it answers or the time is over """
        waits = itertools.chain(RESUME_WAITS_S, itertools.repeat(RESUME_WAITS_S[-1]))
        while True:
            with self._lock:
                if gen != self._gen:
                    return          # close(), a new login: this one is dropped
            answer, error = self._resume_once(gen, secret)
            if answer is not None:
                break
            if error != 'retry' or time.monotonic() + RESUME_WAITS_S[0] >= deadline:
                self._resume_failed(gen, why if error in ('retry', 'refused') else error)
                return
            time.sleep(min(next(waits), max(deadline - time.monotonic(), 0.0)))
        secret = None       # noqa: F841 - void now; the answer carries the next one
        try:
            self._attach(gen, answer.get('ticket'))
        except CertProblem:
            self._lost(gen, 'cert_changed')
            return
        except (OSError, RuntimeError):
            pass            # the events thread heals it (a new ticket on the control connection)
        with self._lock:
            if gen != self._gen:
                return
            self._set_state('connected', 'resumed')
            self._emit_state_locked('resumed')
            self._events_thread = threading.Thread(target=self._events_loop, args=(gen,), daemon=True,
                                                   name='NetClient-events')
            self._events_thread.start()
        self._put('resync', {'dropped': 0})     # the stream of the station is new: the subscribers read again
        logger.info('NetClient: login resumed')

    def _resume_once(self, gen, secret) -> tuple:
        """ (answer, '') or (None, 'retry' | 'refused' | 'unavailable' | 'cert_changed') """
        try:
            ctl = self._open()
        except CertProblem:
            return None, 'cert_changed'
        except OSError:
            return None, 'retry'
        try:
            with self._ctl_lock:
                status, answer = ctl.request('POST', 'resume', {'proto': list(PROTOS), 'resume': secret,
                                                                'parts': {'want': self._meter.want()}})
        except Lost:
            ctl.close()
            return None, 'retry'
        if status != 200 or not isinstance(answer.get('token'), str):
            ctl.close()
            return None, 'unavailable' if status == 503 else 'refused'
        with self._lock:
            if gen != self._gen:
                ctl.close()
                return None, 'refused'
            self._ctl, self._token = ctl, answer['token']
            role = answer.get('role')
            if role in ('viewer', 'operator', 'admin'):
                self.role = role
            self.remote_system = answer.get('remote_system') is True
            names = answer.get('queries')
            if isinstance(names, list):
                self.query_names = frozenset(n for n in names if isinstance(n, str))
                self._refused = {}
            names = answer.get('slow_queries')
            if isinstance(names, list):         # an older core sends none: what was learnt stays
                self.slow_names = frozenset(n for n in names if isinstance(n, str))
                self._slow_listed = True
            names = answer.get('commands')
            if isinstance(names, list):
                self.command_names = frozenset(n for n in names if isinstance(n, str))
            self._seq, self._versions = 0, {}
            self._take_resume(answer)
            self._take_parts(answer)
        return answer, ''

    def _resume_failed(self, gen, why):
        self._lost(gen, why)                # the station refused or the time is over: log in again

    def _early(self, job_id):
        """ under _jd_lock: the job_done seen before its ticket was bound - only of THIS login (P151-6) """
        early = self._recent.pop(job_id, None)
        if early is not None and early[2] != self._gen:
            return None
        return early

    def _forget_recent(self):
        """ P151-6 (Testwache): a new login or a lost one forgets the early job_done of the one before - after a
            core restart its job ids begin at 1 again and an old answer would be taken for a new ticket """
        with self._jd_lock:
            self._recent.clear()

    # ------------------------------------------------------------------ the end of a login
    def _lost(self, gen, why: str):
        with self._lock:
            if gen != self._gen or self.state in ('lost', 'closed'):
                return
            self._gen += 1
            self._close_conns_locked()
            self._token = ''
            self._resume, self._resume_s = '', 0.0
            self._set_state('lost', why)
            self._emit_state_locked(why)
        self._forget_recent()
        self._end_open()
        logger.info(f'NetClient: login ended ({why})')

    def _end_open(self):
        self._tickets.fail_all(NO_CONNECTION)
        self._calls.fail_all(RESULT_UNKNOWN)
        self._deliver(self._book.lost())

    def _end_login_locked(self):
        """ under the lock: the current login stops here; (ctl, token) to log out outside the lock, or None """
        old = (self._ctl, self._token) if self._ctl is not None and self._token else None
        if self._ev is not None:
            self._ev.close()
            self._ev = None
        self._ctl, self._token = None, ''
        self._gen += 1
        return old

    def _logout_quietly(self, old):
        if not old:
            return
        ctl, token = old
        try:
            with self._ctl_lock:
                ctl.request('POST', 'logout', {}, token, timeout=LOGOUT_TIMEOUT_S)
        except Lost:
            pass        # the connection is gone: its login ended with it on the station (§4.2)
        finally:
            ctl.close()

    def _close_conns_locked(self):
        for conn in (self._ev, self._ctl):
            if conn is not None:
                conn.close()
        self._ev = self._ctl = None

    def close(self):
        """ logs out; every open ticket gets its done once here (as LocalClient.close) """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._resume, self._resume_s = '', 0.0
            old = self._end_login_locked()
            was = self.state
            self._set_state('closed', '')
            if was != 'closed':
                self._emit_state_locked('')
        self._logout_quietly(old)
        self._end_open()
        self._sendq.put(None)
        try:
            self.poll()
        finally:
            self._tickets.clear()
            self._calls.clear()
            with self._lock:
                self._subs.clear()
                self._outbox.clear()

    # ------------------------------------------------------------------ helpers
    def _set_state(self, state, why):
        self.state, self.why, self._since = state, why, time.time()

    def _emit_state_locked(self, why):
        self._put_locked('client_state', {'state': self.state, 'why': why, 'since': self._since,
                                          'remote_system': self.remote_system})

    def _put(self, kind, fields):
        with self._lock:
            self._put_locked(kind, fields)

    def _put_locked(self, kind, fields):
        for sub in self._subs:
            if sub.wants(kind):
                sub.put(kind, fields)

    def _deliver(self, ends):
        for fields in ends or ():
            self._put('job_done', fields)

    def _ensure_sender(self):
        with self._lock:
            if self._sender is None or not self._sender.is_alive():
                self._sender = threading.Thread(target=self._send_loop, daemon=True, name='NetClient-send')
                self._sender.start()

    def _send_loop(self):
        while True:
            job = self._sendq.get()
            if job is None:
                return
            try:
                job()
            except Exception:       # noqa: BLE001 - one request never stops the sender
                log_throttled(logger, logging.ERROR, 'netclient_send', 'NetClient: a request failed', exc_info=True)


def _once_more(body, again: bool):
    """ the query to send once again after a 410 (WEB-151), or None: never a second time, never a reveal (it would
    pass the gate and step-up again and send the secrets over the line once more, SECURITY>WEB-94) """
    if again or not isinstance(body, dict) or body.get('reveal'):
        return None
    return body


def _gone_again(name, ex) -> bool:
    """ WEB-151 (KOORDINATION, N1 narrowed): a reading query whose transfer is gone (410) may be asked once again -
    never a command, never cfg.*; the caller asks only once per original request. Logged throttled """
    if not str(ex).endswith(TRANSFER_GONE) or not isinstance(name, str) or name.startswith(GONE_AGAIN_NEVER):
        return False
    log_throttled(logger, logging.INFO, ('netclient_gone_again', name[:60]),
                  f"NetClient: '{safe_text(name, 60)}' - its result was gone before it was whole, asked once again")
    return True


def _retry_s(answer, default: float) -> float:
    """ CORE>WEB-18: the wait a 429 names (retry_s), clamped to RETRY_S_RANGE; none or no number: default """
    value = answer.get('retry_s') if isinstance(answer, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return default
    return max(RETRY_S_RANGE[0], min(RETRY_S_RANGE[1], float(value)))


class _NotSent(Lost):
    """ nothing went out: no connection at all (a command is then refused, not unknown) """


class CtlBusy(QueryRefused):
    """ WEB-56: the GUI thread found the control connection in use longer than TK_LOCK_WAIT_S (a large result
    on a slow link): nothing went out, the login stays. A refusal - the caller asks again later; never the text
    'no connection' (ui_access.no_connection is False for it). A CommandRefused, as every caller handles """


class _CtlLock:
    """ the lock of the control connection: one request at a time, the GUI (main) thread first (WEB-56). While
    the GUI thread waits, no other thread takes the line: between two parts of a large result the GUI's request
    goes out next. Other threads wait without a bound, as with the plain lock before.
    CORE-229: a low (yielding) request also waits until the GUI thread asked nothing for YIELD_QUIET_S; while a low
    one holds the line, the GUI thread waits up to YIELD_HOLD_WAIT_S (at least its own timeout).
    PRIO 200 (PRP-136: routing.health 11.7 s behind the parts of large results): a part waits while a small query
    of the sender waits - main > small > part > low; after SMALL_AHEAD small ones that a part had to let pass, the
    part goes first (no starving). A request with neither flag waits as before """

    def __init__(self):
        self._cond = threading.Condition(threading.Lock())
        self._held = False
        self._held_low = False
        self._main_waiting = 0
        self._main_at = None        # monotonic time of the GUI thread's last request (None: none yet)
        self._small_waiting = 0     # PRIO 200: small queries at the lock (one sender: 0 or 1, more after a restart)
        self._parts_waiting = 0     # PRIO 200: parts of large results at the lock
        self._small_ahead = 0       # PRIO 200: small ones taken while a part waited, since a part last went

    def _quiet_left(self) -> float:
        return 0.0 if self._main_at is None else self._main_at + YIELD_QUIET_S - time.monotonic()

    def acquire(self, main: bool = False, timeout=None, low: bool = False, small: bool = False,
                part: bool = False) -> bool:
        with self._cond:
            if not main:
                if low or (small and part):
                    small = part = False        # CORE-229: a yielding request stays low, never ahead
                if small or part:
                    return self._take_ranked(small)
                while True:
                    self._cond.wait_for(lambda: not self._held and not self._main_waiting)
                    left = self._quiet_left() if low else 0.0
                    if left <= 0:
                        break
                    self._cond.wait(left)       # a GUI request meanwhile moves the end on (_main_at)
                self._held, self._held_low = True, low
                return True
            self._main_waiting += 1
            self._main_at = time.monotonic()
            try:
                got = self._cond.wait_for(lambda: not self._held or self._held_low, timeout)
                if got and self._held:          # a yielding request on the line: it ends soon, the window waits
                    rest = None if timeout is None else max(timeout, YIELD_HOLD_WAIT_S) - \
                        (time.monotonic() - self._main_at)
                    got = self._cond.wait_for(lambda: not self._held, rest)
                if got:
                    self._held, self._held_low = True, False
                return bool(got)
            finally:
                self._main_waiting -= 1
                self._main_at = time.monotonic()
                self._cond.notify_all()

    def _take_ranked(self, small: bool) -> bool:
        """ under _cond: a small query or a part (PRIO 200), the GUI thread first as for every request """
        if small:
            self._small_waiting += 1
            try:
                # after SMALL_AHEAD a waiting part goes first, also against a small one waiting since then
                self._cond.wait_for(lambda: not self._held and not self._main_waiting and not (
                    self._parts_waiting and self._small_ahead >= SMALL_AHEAD))
                if self._parts_waiting:
                    self._small_ahead += 1      # a part let it pass
            finally:
                self._small_waiting -= 1
                self._cond.notify_all()
        else:
            self._parts_waiting += 1
            try:
                self._cond.wait_for(lambda: not self._held and not self._main_waiting and (
                    not self._small_waiting or self._small_ahead >= SMALL_AHEAD))
                self._small_ahead = 0
            finally:
                self._parts_waiting -= 1
                self._cond.notify_all()
        self._held, self._held_low = True, False
        return True

    def release(self):
        with self._cond:
            if not self._held:
                raise RuntimeError('release of a free control lock')
            self._held = self._held_low = False
            self._cond.notify_all()

    def locked(self) -> bool:
        return self._held

    def __enter__(self):
        self.acquire(threading.current_thread() is threading.main_thread())
        return self

    def __exit__(self, *_exc):
        self.release()
        return False


def _is_small(name, body, probe: bool, slow_names=None) -> bool:
    """ PRIO 200: a query that goes before the parts of large results - not slow, no reveal, no probe of an unknown
    one. Slow from the registry; a name it does not know (the remote GUI has no area modules) from the core's list
    of slow queries (slow_names, GUI-2-124) - without that list it is never small (fail closed: as slow) """
    if not isinstance(name, str) or probe or (isinstance(body, dict) and body.get('reveal')):
        return False
    q = queries.QUERIES.get(name)
    if q is not None:
        return not q.slow
    return isinstance(slow_names, frozenset) and name not in slow_names


def _no_done(ok, error, result):
    return None


def _own_version() -> str:
    try:
        from cfg.constant import VER
        return str(VER)
    except Exception:       # noqa: BLE001 - without a version the station warns popt_version, nothing else
        return ''
