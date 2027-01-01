"""
Web listener of one area (DEV-Web W0, PLAN_WEB §3.9, SECURITY_WEB_ANBINDUNG §5/§6).
Standard library only (http.server, socketserver, ssl). Tk-free.

One ThreadingHTTPServer per area ('bbs', 'sys') with its own port, cookie and security service.
Protection, in the order a connection meets it:
  * security: accept() right after the TCP accept, check_data() on the first bytes, allow()
    and count() on every request (keep-alive too), allow_tx() before every answer;
  * limits: max_conn per listener, max_conn_ip per IP, head deadline counted from the first
    byte of a request (not per recv: Slowloris), body deadline, keep-alive idle time,
    head and body size;
  * HTTP: only GET/HEAD/POST/DELETE, Host header from a fixed list (DNS rebinding), Origin and
    Sec-Fetch-Site on POST/DELETE, CSRF token on every state changing route, no chunked bodies;
  * answers: CSP without inline script, nosniff, no-referrer, frame-ancestors 'none',
    no-store for the API, HSTS with TLS; cookies HttpOnly, SameSite=Strict, Secure (+__Host-)
    with TLS or behind a proxy.
Refused clients of the security system get no answer, the connection is just closed.
The access log never contains query strings, cookies or bodies; hosts only masked.
"""
import email.utils
import hashlib
import hmac
import io
import os
import re
import socket
import socketserver
import ssl
import threading
import time
import http.server
from urllib.parse import urlsplit

import logging

from cfg.log_helpers import log_throttled, mask_host, safe_text
from cfg.logger_config import logger
from fnc.socket_fnc import set_listen_reuse
from web.app import App, Request, Response, error_response, json_response, REASONS
from web.security_hook import WebSecurity
from web.session import SessionStore, ip_group
from web.static_files import load_area
from web.web_cfg import clean_area_cfg, is_loopback, start_problem, sys_net, sys_plain, uses_tls

METHODS = ('GET', 'HEAD', 'POST', 'DELETE')
POLL_POSTS = frozenset(('/api/ui/query',))     # POST reads that may say X-Poll (System-Web W1, PRIO 100)
REAPER_INTERVAL = 0.2
TICK_INTERVAL = 1.0                 # tick_hooks of the area APIs (converse: idle members, ended sessions)
SECURITY_CHECK_INTERVAL = 5.0     # seconds between two checks of security.enabled
FIRST_BYTE_TIMEOUT = 5.0          # seconds from accept to the first byte (R20b W-S2); head_timeout caps it
SILENT_PER_IP = 2                 # connections of one IP that have not sent a byte yet (R20b W-S2)


def proxy_said_https(headers) -> bool:
    """ PRIO 100 W3-3: the trusted proxy says the client spoke https - exactly one X-Forwarded-Proto 'https', or
    (without it) every proto= of Forwarded 'https'; nothing, both disagreeing or anything else: False (fail closed) """
    try:
        xfp = headers.get_all('X-Forwarded-Proto') or []
        fwd = headers.get_all('Forwarded') or []
    except Exception:       # noqa: BLE001 - headers of an odd kind: no https said
        return False
    protos = []
    for value in xfp:
        protos += [p.strip().lower() for p in str(value).split(',')]
    for value in fwd:
        for part in str(value).replace(',', ';').split(';'):
            name, _, val = part.strip().partition('=')
            if name.strip().lower() == 'proto':
                protos.append(val.strip().strip('"').lower())
    return bool(protos) and all(p == 'https' for p in protos)


def _silent_limit(cfg: dict) -> int:
    """ Silent connections allowed per IP; behind a proxy (one IP for all clients) half of max_conn. """
    if cfg.get('behind_proxy'):
        return max(SILENT_PER_IP, int(cfg.get('max_conn') or 0) // 2)
    return SILENT_PER_IP
SEND_MIN_RATE = 2048.0            # bytes per second a reader must take at least (Slow-Read, SECURITY>WEB-19 SOLL-1)
SESSION_RECHECK = 60.0            # seconds between two account checks of a logged-in session (R20b W-N5)
RECHECK_NOW_TIME = 24 * 3600.0    # after a failed session end: recheck on every request this long (B10)
STALE_COOKIE_MAX = 10             # unknown session cookies on CSRF routes per IP group and window: then http_bad (O-8)
STALE_COOKIE_WINDOW = 600.0       # seconds
PRE_TOKEN_TTL = 1800.0            # seconds a login token without session is good (O-9, Sec-24: TTL 30 min)
STALE_GROUPS_MAX = 2048           # IP groups counted at most (bounded memory)
_LENGTH_RE = re.compile(r'^[0-9]{1,9}\Z')      # \Z: '$' lets a trailing '\n' through
# sure sign of a proxy in front; some proxies only set the host/proto ones or Via (SECURITY>WEB-16 NIT)
PROXY_HEADERS = ('X-Forwarded-For', 'Forwarded', 'X-Real-IP', 'X-Forwarded-Host', 'X-Forwarded-Proto', 'Via')
SINGLE_HEADERS = ('Host', 'Content-Length', 'Transfer-Encoding', 'X-Forwarded-For', 'Cookie', 'X-CSRF', 'Origin')

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


def _accepts_gzip(value) -> bool:
    """ Accept-Encoding allows gzip (q=0 means NO, RFC 9110 12.5.3). An explicit gzip entry wins over
    '*' wherever it stands ('*;q=0, gzip' = gzip yes, R20b W-N7). """
    found = {}
    for part in str(value or '').lower().split(','):
        name, _, params = part.strip().partition(';')
        name = name.strip()
        if name not in ('gzip', '*') or name in found:
            continue
        q = 1.0
        for param in params.split(';'):
            key, _, val = param.strip().partition('=')
            if key.strip() == 'q':
                try:
                    q = float(val)
                except ValueError:
                    q = 0.0
        found[name] = q > 0
    if 'gzip' in found:
        return found['gzip']
    return found.get('*', False)


class ConnState:
    """ One TCP connection; the reaper thread closes it when a deadline is over. """
    __slots__ = ('peer_ip', 'sock', 'deadline', 'timed_out', 'phase', 'accepted', 'idle_since', 'key', 'was_bound')

    def __init__(self, peer_ip: str, sock):
        self.key = os.urandom(12).hex()     # never reused: binds a gui token to this connection (S3.1)
        self.peer_ip = peer_ip
        self.sock = sock
        self.deadline = 0.0
        self.timed_out = False
        self.phase = ''
        self.accepted = 0.0
        self.idle_since = 0.0
        self.was_bound = False              # a gui token was bound to it once (S3.1): unbound later is no slow client


def _norm_ip(ip: str) -> str:
    ip = str(ip or '')
    if ip.lower().startswith('::ffff:') and '.' in ip:
        return ip[7:]
    return ip


def _with_port(entry, port: int) -> list:
    """ PRIO 135: the Host header values an allowed_hosts entry stands for - one without a port also for the
    listener's port (a client always sends the port it connects to: 'popt.home' never matched 'popt.home:10083');
    IPv6 in brackets. Lower case; [] for an empty entry """
    host = str(entry or '').strip().lower()
    if not host:
        return []
    if host.startswith('['):
        return [host] if ']:' in host else [host, f'{host}:{port}']
    if host.count(':') > 1:             # a bare IPv6 address: the Host header has it in brackets
        return [f'[{host}]', f'[{host}]:{port}']
    if ':' in host:
        return [host]
    return [host, f'{host}:{port}']


def host_shown(host) -> str:
    """ PRIO 135: a refused Host header for the log - a name as it came (safe_text), an address only masked
    (mask_host: no address in clear text in a log) """
    import ipaddress
    text = str(host or '').strip()
    name = text
    if name.startswith('['):
        name = name[1:].split(']', 1)[0]
    elif name.count(':') == 1:
        name = name.split(':', 1)[0]
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return safe_text(text, 64) if text else '(none)'
    return mask_host(name)


def _host_names(host: str) -> list:
    names = ['127.0.0.1', 'localhost', '[::1]']
    host = str(host or '').strip()
    if host and host not in ('0.0.0.0', '::'):
        names.append(f'[{host}]' if ':' in host else host)
    return names


class AreaHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False     # set_listen_reuse in server_bind: Windows exclusive, else REUSEADDR (P11)
    request_queue_size = 32

    def server_bind(self):
        set_listen_reuse(self.socket)
        super().server_bind()

    def __init__(self, listener):
        self.listener = listener
        cfg = listener.cfg
        if ':' in cfg['host']:
            self.address_family = socket.AF_INET6
        self._conn_lock = threading.Lock()
        self._conns = {}            # request socket -> ConnState
        self._per_ip = {}           # peer ip -> open connections
        self._per_client = {}       # client ip (behind a proxy) -> requests in work
        super().__init__((cfg['host'], cfg['port']), WebHandler, bind_and_activate=True)

    # ------------------------------------------------------------------ connection limits
    def verify_request(self, request, client_address) -> bool:
        """ socketserver calls this outside its try: an error here would end serve_forever for good
        (CLEANUP>WEB-4 L6). Fail closed: any error refuses the connection and is logged. """
        try:
            return self._verify(request, client_address)
        except Exception as ex:     # noqa: BLE001 - fail closed, the accept loop must go on
            log_throttled(logger, logging.ERROR, ('web_verify', self.listener.area, ex.__class__.__name__),
                          f'Web {self.listener.area}: connection check failed for '
                          f'{mask_host(str(client_address[0]) if client_address else "")} '
                          f'({ex.__class__.__name__}) - refused', exc_info=True)
            return False

    def _verify(self, request, client_address) -> bool:
        peer = _norm_ip(client_address[0])
        if not self.listener.security_on:
            return False                    # security switched off at run time: no service (R18 S4)
        if not self.listener.security.admit(peer):
            return False
        if not self.listener.source_ok(peer):
            return False                    # PRIO 100 W3-2: System-Web 'home' takes private sources only
        cfg = self.listener.cfg
        if cfg['behind_proxy'] and not self.listener.security.is_trusted_proxy(peer):
            # behind a proxy only the proxy may connect - nobody past it in clear text (R18 S6)
            self.listener.security.bad_request(peer, 'not_proxy')
            return False
        with self._conn_lock:
            if not cfg['behind_proxy'] and self._per_ip.get(peer, 0) >= cfg['max_conn_ip'] \
                    and not self._drop_idle(peer):
                return False
            if len(self._conns) >= cfg['max_conn'] and not self._drop_idle():
                return False
            # silent sockets of one IP: a few (browser pre-connect), never all slots of the IP (W-S2).
            # Behind a proxy every client shares the proxy IP: there the limit is half of all slots, so
            # pre-connects of the proxy do not block everybody, and a stuck proxy still leaves room (R21c NIT)
            silent = sum(1 for st in self._conns.values() if st.peer_ip == peer and st.phase == 'first')
            if silent >= _silent_limit(cfg):
                return False
            state = ConnState(peer, request)
            # the first byte must come soon after the accept (R20b W-S2): a silent socket gets no slot for long
            state.accepted = time.monotonic()
            first = self.listener.first_byte_timeout or FIRST_BYTE_TIMEOUT
            state.deadline = state.accepted + min(first, cfg['head_timeout'])
            state.phase = 'first'
            self._conns[request] = state
            self._per_ip[peer] = self._per_ip.get(peer, 0) + 1
        return True

    def _drop_idle(self, peer: str = '') -> bool:
        """ Listener (or the IP of peer) full: end the longest idle keep-alive connection (between two
        requests) so a new connection gets its slot; nothing is lost, the browser opens a new one.
        A silent or slow connection is never idle - it ends by its deadline. Lock held. """
        idle = [st for st in self._conns.values()
                if st.phase == 'idle' and not st.timed_out and (not peer or st.peer_ip == peer)]
        if not idle:
            return False
        state = min(idle, key=lambda st: st.idle_since)
        state.timed_out = True
        try:
            state.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        return True

    def enter_client(self, ip: str) -> bool:
        with self._conn_lock:
            n = self._per_client.get(ip, 0)
            if n >= self.listener.cfg['max_conn_ip']:
                return False
            self._per_client[ip] = n + 1
            return True

    def leave_client(self, ip: str):
        with self._conn_lock:
            left = self._per_client.get(ip, 1) - 1
            if left > 0:
                self._per_client[ip] = left
            else:
                self._per_client.pop(ip, None)

    def shutdown_request(self, request):
        with self._conn_lock:
            state = self._conns.pop(request, None)
            if state is not None:
                left = self._per_ip.get(state.peer_ip, 1) - 1
                if left > 0:
                    self._per_ip[state.peer_ip] = left
                else:
                    self._per_ip.pop(state.peer_ip, None)
        if state is not None:
            self.listener.conn_closed(state)
        super().shutdown_request(request)

    def finish_request(self, request, client_address):
        state = self._conns.get(request)
        if state is None:       # pragma: no cover - verify_request always registers
            return
        sock = request
        ctx = self.listener.ssl_ctx
        if ctx is not None:
            # until the first byte the socket stays 'first' with the accept deadline: silent TLS sockets
            # get the same 5 s and count for SILENT_PER_IP like on a plain port (R21c W-S2)
            if not self._tls_first_bytes(request, state):
                return
            try:
                sock = ctx.wrap_socket(request, server_side=True)
            except (ssl.SSLError, OSError):
                if not state.timed_out:
                    self.listener.security.bad_request(state.peer_ip, 'tls_handshake')
                return
            state.sock = sock
            state.deadline = 0.0
        try:
            WebHandler(sock, client_address, self, state)
        finally:
            if sock is not request:
                try:
                    sock.close()
                except OSError:
                    pass

    def _tls_first_bytes(self, request, state) -> bool:
        """ TLS listener: peek at the first bytes before the handshake. Anything that is no TLS record
        goes through check_first like on a plain port, so scanners (SSH, SIP, ...) end as protocol_probe
        in the security system; plain HTTP on the TLS port is http_bad 'plain_on_tls'. """
        try:
            first = request.recv(1, socket.MSG_PEEK)
        except OSError:
            return False
        if not first or state.timed_out:
            return False
        with self._conn_lock:
            if state.timed_out:
                return False
            # a byte came: the handshake (or the probe) gets head_timeout counted from the accept
            state.phase = 'head'
            state.deadline = (state.accepted or time.monotonic()) + self.listener.cfg['head_timeout']
        if first[0] == 0x16:
            return True
        try:
            data = request.recv(256, socket.MSG_PEEK)
        except OSError:
            return False
        if self.listener.security.check_first(state.peer_ip, data, tls=False):
            self.listener.security.bad_request(state.peer_ip, 'plain_on_tls')
        return False

    def handle_error(self, request, client_address):
        # scanners break connections all the time: one traceback per minute is enough (LOGS>WEB-1 W6)
        if logger.isEnabledFor(logging.DEBUG):
            log_throttled(logger, logging.DEBUG, ('web_conn_error', self.listener.security.service),
                          f'Web {self.listener.security.service}: connection error', exc_info=True)

    # ------------------------------------------------------------------ reaper
    def reap(self, now: float):
        expired = []
        with self._conn_lock:
            for state in self._conns.values():
                if state.deadline and now > state.deadline and not state.timed_out:
                    state.timed_out = True
                    expired.append(state)
        for state in expired:
            if state.phase in ('head', 'first', '', 'send'):
                self.listener.security.slow_client(state.peer_ip)
            try:
                state.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close_all(self):
        with self._conn_lock:
            states = list(self._conns.values())
        for state in states:
            try:
                state.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def open_connections(self) -> int:
        with self._conn_lock:
            return len(self._conns)


class WebHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'PoPT'
    sys_version = ''

    def __init__(self, request, client_address, server, state):
        self.st = state
        self.ip = state.peer_ip
        self.first_checked = False
        self.timeout = server.listener.cfg['keepalive']
        super().__init__(request, client_address, server)

    # ------------------------------------------------------------------ silence http.server
    def log_message(self, format, *args):
        pass

    def handle_expect_100(self):
        return True     # no interim answer; the client sends its body after a short wait

    def send_error(self, code, message=None, explain=None):
        self.server.listener.security.bad_request(self.ip, 'parse')
        self.close_connection = True
        self._send(error_response(code))

    # ------------------------------------------------------------------ reading
    def _close(self):
        self.close_connection = True

    def _read_head(self):
        """ Request head up to the empty line; None if the connection is to be closed. """
        limit = self.server.listener.cfg['max_head']
        head = bytearray()
        while True:
            try:
                line = self.rfile.readline(limit + 1 - len(head))
            except (OSError, ValueError):
                return None
            if not line:
                return None
            head += line
            if len(head) > limit or (not line.endswith(b'\n') and len(head) >= limit):
                self._refuse(431, 'head_size')
                return None
            if line in (b'\r\n', b'\n') and len(head) > len(line):
                return bytes(head)
            if line in (b'\r\n', b'\n'):
                head = bytearray()      # empty lines before a request line (RFC 9112 2.2)

    def handle_one_request(self):
        listener = self.server.listener
        cfg = listener.cfg
        st = self.st
        self.close_connection = True
        now = time.monotonic()
        if self.first_checked:              # keep-alive: idle until the next request (socket timeout)
            st.deadline = 0.0
            st.phase = 'idle'
            st.idle_since = now
        else:                               # first request: the accept deadline runs (W-S2)
            if not st.deadline:             # TLS: handshake done, the head gets head_timeout from here
                st.deadline = now + min(listener.first_byte_timeout or FIRST_BYTE_TIMEOUT, cfg['head_timeout'])
            st.phase = 'first'
        try:
            first = self.rfile.peek(1)
        except (OSError, ValueError):
            return
        if not first or st.timed_out:
            return
        if not listener.security_on:        # switched off at run time: keep-alive ends too (R20b W-N1)
            return
        st.phase = 'head'
        st.deadline = (st.accepted if not self.first_checked and st.accepted and not listener.ssl_ctx
                       else time.monotonic()) + cfg['head_timeout']
        if not self.first_checked:
            self.first_checked = True
            try:
                data = self.rfile.peek(256)[:256]
            except (OSError, ValueError):
                return
            if not listener.security.check_first(st.peer_ip, data, tls=listener.ssl_ctx is not None):
                return
        head = self._read_head()
        if head is None or st.timed_out:
            return
        request_line, _, rest = head.partition(b'\n')
        self.raw_requestline = request_line + b'\n'
        real_rfile, self.rfile = self.rfile, io.BytesIO(rest)
        try:
            parsed = self.parse_request()
        finally:
            self.rfile = real_rfile
        if not parsed:
            self._close()
            return
        keep_alive = not self.close_connection
        self.close_connection = True

        # security on every request (keep-alive included)
        xff = (self.headers.get_all('X-Forwarded-For') or []) if cfg['behind_proxy'] else []
        self.ip = listener.security.client_ip(st.peer_ip, xff)
        if not listener.security.allow(self.ip):
            return                              # silently closed
        rx = len(head)
        if cfg['behind_proxy']:
            # behind a proxy max_conn_ip cannot count sockets: limit the requests of one client IP
            if not self.server.enter_client(self.ip):
                self._refuse(503, 'client_limit', rx=rx)
                return
            try:
                self._handle_request(rx, keep_alive)
            finally:
                self.server.leave_client(self.ip)
        else:
            self._handle_request(rx, keep_alive)

    def _handle_request(self, rx: int, keep_alive: bool):
        listener = self.server.listener
        cfg = listener.cfg
        st = self.st

        method = self.command
        if method not in METHODS:
            self._refuse(405 if method.isalpha() and method.isupper() else 400, 'method', rx=rx)
            return
        try:
            url = urlsplit(self.path)
        except ValueError:
            self._refuse(400, 'url', rx=rx)
            return
        if not self.path.startswith('/') or url.scheme or url.netloc:
            self._refuse(400, 'url', rx=rx)
            return
        if getattr(self.headers, 'defects', None):
            # 'Forwarded : x' (space before the colon) is no header for the parser: it and every line after it
            # vanish, so no check below would see them - such a request is refused (RFC 9112 5.1, W-23 N6)
            self._refuse(400, 'header', rx=rx)
            return
        for name in SINGLE_HEADERS:         # request smuggling / ambiguity behind a proxy
            if len(self.headers.get_all(name) or ()) > 1:
                self._refuse(400, 'dup_header', rx=rx)
                return
        if not listener.host_allowed(self.headers.get('Host', '')):
            listener.host_refused(self.headers.get('Host', ''), self.ip)
            self._refuse(listener.host_status, 'host', rx=rx)
            return
        if listener.refuse_proxy_headers and any(self.headers.get(name) is not None for name in PROXY_HEADERS):
            self._refuse(400, 'proxy_header', rx=rx)      # System-Web stage A: this computer only (SECURITY>WEB-15)
            return
        if listener.proxy_https and not proxy_said_https(self.headers):
            self._refuse(403, 'proxy_plain', rx=rx)       # PRIO 100 W3-3: System-Web behind a proxy only with TLS there
            return
        if listener.proxy_https and not listener.source_ok(self.ip):
            self._refuse(403, 'source', rx=rx)            # W3-3: 'home' - the client behind the proxy, not the proxy
            return

        body = b''
        if self.headers.get('Transfer-Encoding') is not None:      # also an empty one (R20b W-N2)
            self._refuse(listener.chunked_status, 'chunked', rx=rx)
            return
        length_raw = self.headers.get('Content-Length')
        if length_raw is not None:
            if not _LENGTH_RE.match(length_raw.strip()):
                self._refuse(400, 'length', rx=rx)
                return
            length = int(length_raw)
            if length > cfg['max_body']:
                self._refuse(413, 'body_size', rx=rx)
                return
            if length:
                st.phase = 'body'
                st.deadline = time.monotonic() + cfg['body_timeout']
                try:
                    body = self.rfile.read(length)
                except (OSError, ValueError):
                    return
                if len(body) != length or st.timed_out:
                    return
        elif method == 'POST':
            self._refuse(411, 'length', rx=rx)
            return
        st.deadline = 0.0
        st.phase = 'work'
        listener.security.count(self.ip, rx=rx + len(body), packets=1)

        req = Request(method, url.path, url.query, self.headers, body, self.ip, listener.area)
        req.conn = st
        try:
            resp = listener.dispatch(req)
        except Exception as ex:
            # one line, no traceback flood; counted by the security system as http_bad 'internal' (R20b W-S1)
            # throttled per error class, path from the network made printable (LOGS>WEB-1 W1/W6)
            key = ('web_handler', listener.security.service, ex.__class__.__name__)
            log_throttled(logger, logging.ERROR, key, f'Web {listener.security.service}: handler error '
                          f'{safe_text(method, 8)} {safe_text(url.path, 80)}: {ex.__class__.__name__}')
            if logger.isEnabledFor(logging.DEBUG):
                log_throttled(logger, logging.DEBUG, key + ('tb',), 'Web handler error', exc_info=True)
            resp = error_response(500, 'internal')
        if resp.reason:
            listener.security.bad_request(self.ip, resp.reason)
        self.close_connection = not keep_alive or (resp.status >= 400 and resp.status not in (401, 403, 404, 405)
                                                   and not resp.keep)
        self._send(resp, head_only=method == 'HEAD')
        listener.access_log(self.ip, method, url.path, resp.status, len(resp.body))

    def _refuse(self, status: int, reason: str, rx: int = 0):
        listener = self.server.listener
        if rx:
            listener.security.count(self.ip, rx=rx, packets=1)
        listener.security.bad_request(self.ip, reason)
        self.close_connection = True
        self._send(listener.refusal(status, reason))

    # ------------------------------------------------------------------ writing
    def _send(self, resp: Response, head_only: bool = False):
        # resp.sent(ok) on every way out - sent, refused by the tx limit, a failed write, an error while building
        # the head (PLAN-PROTOKOLL>CORE-3 N3: a transfer is never left 'on its way')
        ok = False
        try:
            ok = self._write(resp, head_only)
        finally:
            _after_send(resp, ok)

    def _write(self, resp: Response, head_only: bool) -> bool:
        listener = self.server.listener
        if not listener.security.allow_tx(self.ip):
            self.close_connection = True
            return False
        lines = [f'HTTP/1.1 {resp.status} {REASONS.get(resp.status, "Unknown")}',
                 f'Date: {email.utils.formatdate(usegmt=True)}',
                 'Server: PoPT']
        if resp.status != 304 or resp.body:
            lines.append(f'Content-Type: {resp.ctype}')
        lines.append(f'Content-Length: {len(resp.body)}')
        lines.extend(listener.security_headers)
        lines.append(f'Cache-Control: {resp.cache}')
        for name, value in resp.headers:
            lines.append(f'{name}: {value}')
        if self.close_connection:
            lines.append('Connection: close')
        data = ('\r\n'.join(lines) + '\r\n\r\n').encode('latin-1')
        if not head_only:
            data += resp.body
        # Slow-Read (SECURITY>WEB-19 SOLL-1): sending has a deadline too - body_timeout plus the time a slow but
        # honest reader needs; the reaper shuts the socket, the write fails, the slot is free again
        st = getattr(self, 'st', None)
        if st is not None:
            st.phase = 'send'
            rate = listener.send_min_rate or SEND_MIN_RATE
            st.deadline = time.monotonic() + listener.cfg['body_timeout'] + len(data) / rate
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except OSError:
            self.close_connection = True
            return False
        finally:
            if st is not None and not st.timed_out:
                st.deadline = 0.0           # sent (or failed): no deadline until the next request
                st.phase = 'work'
        listener.security.count(self.ip, tx=len(data), packets=0)
        return True


def _after_send(resp, ok: bool):
    """ resp.sent(ok) once the answer is written (fern_gui.md §5.3 M2: the idle clock of a large result starts on
    delivery); never raises """
    fnc = getattr(resp, 'sent', None)
    if fnc is None:
        return
    try:
        fnc(ok)
    except Exception as ex:     # noqa: BLE001 - a hook of the listener: the answer went out anyway
        log_throttled(logger, logging.WARNING, ('web_after_send', ex.__class__.__name__),
                      f'Web: after-send hook failed ({ex.__class__.__name__})')


def key_open_to_others(path: str) -> bool:
    """ The key file may be read or written by group or others (POSIX only: Windows has no such mode bits,
        os.stat always says 0o666 there; the ACL of the folder protects it). """
    if os.name != 'posix':
        return False
    return bool(os.stat(path).st_mode & 0o077)


def _loopback_host(host) -> bool:
    """ the bind host is loopback only (localhost, 127.x, ::1); anything else or unreadable: no """
    import ipaddress
    text = str(host or '').strip().strip('[]').lower()
    if text == 'localhost':
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


class WebListener:
    """ One area: config, security service, sessions, routes, static files, server thread. """
    server_class = AreaHTTPServer
    first_byte_timeout = None   # accept -> first byte; None: FIRST_BYTE_TIMEOUT (the radio listener waits longer)
    send_min_rate = None        # bytes per second a reader must take; None: SEND_MIN_RATE (radio: 1200 Bd)

    def __init__(self, area: str, area_cfg: dict, app: App = None, security: WebSecurity = None,
                 static_root: str = None):
        self.area = area
        self.cfg = clean_area_cfg(area, area_cfg)
        self.security = security or WebSecurity(area)
        self.app = app or App(area)
        self.static = load_area(area, static_root) if static_root else load_area(area)
        self.sessions = SessionStore(self.cfg['idle_minutes'] * 60, self.cfg['abs_hours'] * 3600)
        self.ssl_ctx = None
        self.secure = uses_tls(self.cfg) or bool(self.cfg['behind_proxy'])
        self.cookie_name = ('__Host-popt_' if self.secure else 'popt_') + area
        self.server = None
        self._threads = []
        self._running = threading.Event()
        self._allowed_hosts = set()
        self.security_on = False            # real security system with enabled = True (R18 S4)
        self.account_check = None          # callable(user, session data) -> bool, set by the area API (W-N5)
        self.recheck_every = SESSION_RECHECK  # seconds between two account checks of a session; 0 = every request
        self.refuse_proxy_headers = False   # True (System-Web stage A): a request with a proxy header -> 400
        # PRIO 100 W3-2: the source filter of System-Web from its own config (web.sys.net), not from an area API -
        # a listener without SysApi keeps it too; 'home': a public source is refused, 'public' without TLS: warned
        net = sys_net(self.cfg) if area == 'sys' else 'off'
        self.private_only = net == 'home'
        self.plain_public = net == 'public' and sys_plain(self.cfg)
        # W3-3: System-Web behind a reverse proxy - every request must come by https to the proxy (proxy_said_https)
        self.proxy_https = area == 'sys' and net != 'off' and bool(self.cfg['behind_proxy'])
        self.host_status = 400              # answer to a Host header not on the list (gui listener: 403)
        self.chunked_status = 501           # answer to Transfer-Encoding (gui listener: 411, fern_gui.md §2)
        self._recheck_now = {}             # user -> monotonic time until every request rechecks (B10)
        self.tick_hooks = []                # callables, about once a second from the reaper (PRIO 42 converse)
        self.stop_hooks = []                # callables, first thing in stop() (end long-polls, leave the converse)
        self._ticked = 0.0
        self._recheck_lock = threading.Lock()
        self._stale = {}                    # ip group -> [count, window start] of unknown session cookies (O-8)
        self._stale_lock = threading.Lock()
        self._pre_key = os.urandom(32)      # login tokens without session (O-9); a restart makes old ones stale
        self._security_checked = 0.0
        self.security_headers = [
            f'Content-Security-Policy: {CSP}',
            'X-Content-Type-Options: nosniff',
            'Referrer-Policy: no-referrer',
            'X-Frame-Options: DENY',
            'Cross-Origin-Opener-Policy: same-origin',
            'Cross-Origin-Resource-Policy: same-origin',
            'Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()',
        ]
        if uses_tls(self.cfg) and not _loopback_host(self.cfg.get('host')):
            # PRIO 100 W3-1 review: no HSTS on a loopback bind - a browser keys HSTS by host name, not port, so
            # https://localhost would force every plain http://localhost service (other listeners) to HTTPS
            self.security_headers.append('Strict-Transport-Security: max-age=31536000')
        self.app.route('GET', '/api/health', self._api_health)
        self.app.route('GET', '/api/session', self._api_session)

    # ------------------------------------------------------------------ life cycle
    @property
    def address(self):
        return self.server.server_address[:2] if self.server else None

    def start(self) -> str:
        """ '' if the listener runs, else the reason it does not start (logged). """
        problem = start_problem(self.area, self.cfg, self.security.proxy_support, self.security.active,
                                self.security.proxy_ready if self.cfg['behind_proxy'] else True)
        if not problem and '/index.html' not in self.static:
            # exe built without web/static (gap audit R42 P5): say it instead of 404 for every page
            problem = 'web pages missing (web/static/%s not found - exe built without its data?)' % self.area
        if not problem and uses_tls(self.cfg):
            try:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                ctx.load_cert_chain(self.cfg['tls_cert'], self.cfg['tls_key'])
                if key_open_to_others(self.cfg['tls_key']):
                    if self.area == 'sys':
                        # SECURITY N5 (before stage B): whoever reads the key can pose as the System-Web
                        problem = 'TLS key file is readable for group/others (chmod 600)'
                    else:
                        logger.warning(f'Web {self.security.service}: TLS key file is readable for group/others '
                                       f'(chmod 600)')
                if not problem:
                    self.ssl_ctx = ctx
            except (ssl.SSLError, OSError, ValueError) as ex:
                problem = f'TLS: {ex.__class__.__name__}'
        if not problem:
            try:
                self.server = self.server_class(self)
            except OSError as ex:
                problem = f'bind: {ex.strerror or ex}'
        if problem:
            logger.error(f'Web {self.security.service}: not started: {problem}')
            return problem
        host, port = self.address
        if self.area == 'sys' and not self.ssl_ctx and not is_loopback(host) and sys_net(self.cfg) != 'off':
            logger.warning(f'Web {self.security.service}: !!! SYSTEM-WEB WITHOUT TLS on the network '
                           f'(web.sys.net {sys_net(self.cfg)}): the SYSOP password and session go over the net in '
                           f'clear text - anyone on the path can take over the station !!!')
        elif not self.ssl_ctx and not is_loopback(host) and self.cfg['allow_plain']:
            if self.area == 'sys':
                logger.warning(f'Web {self.security.service}: !!! SYSTEM-WEB WITHOUT TLS outside loopback '
                               f'(allow_plain): the SYSOP password and session go over the net in clear text - '
                               f'anyone on the path can take over the station !!!')
            else:
                logger.warning(f'Web {self.security.service}: outside loopback WITHOUT TLS (allow_plain): '
                               f'passwords and cookies go over the net in clear text')
        self._allowed_hosts = self._make_allowed_hosts(port)
        self.security.register((host, port))
        self.security_on = True             # start() checked security.active above
        self._security_checked = time.monotonic()
        self._running.set()
        for name, target in ((f'web_{self.area}', self._serve), (f'web_{self.area}_reaper', self._reaper)):
            th = threading.Thread(target=target, name=name, daemon=True)
            th.start()
            self._threads.append(th)
        logger.info(f'Web {self.security.service}: listening on port {port}'
                    f'{" (TLS)" if self.ssl_ctx else ""}{" (proxy)" if self.cfg["behind_proxy"] else ""}')
        return ''

    def _run_hooks(self, hooks, what: str):
        for hook in list(hooks):
            try:
                hook()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('web_hook', self.area, what, ex.__class__.__name__),
                              f'Web {self.area}: {what} hook failed ({ex.__class__.__name__})', exc_info=True)

    def stop(self):
        if self.server is None:
            return
        self._run_hooks(self.stop_hooks, 'stop')
        self._running.clear()
        self.server.shutdown()
        self.server.close_all()
        self.server.server_close()
        for th in self._threads:
            th.join(timeout=2)
        self._threads = []
        self.security.unregister()
        self.sessions.clear()
        self.server = None
        logger.info(f'Web {self.security.service}: stopped')

    def _serve(self):
        self.server.serve_forever(poll_interval=0.5)

    def _reaper(self):
        """ Deadlines, tick hooks, security switch. Every round is guarded on its own (CLEANUP>WEB-4 L6): if
        this thread died, slow clients would keep their max_conn slots for good and the page would take
        nothing any more. """
        while self._running.is_set():
            server = self.server
            if server is None:
                break
            try:
                self._reap_round(server, time.monotonic())
            except Exception as ex:     # noqa: BLE001 - next round tries again, logged throttled
                log_throttled(logger, logging.ERROR, ('web_reaper', self.area, ex.__class__.__name__),
                              f'Web {self.area}: reaper round failed ({ex.__class__.__name__})', exc_info=True)
            time.sleep(REAPER_INTERVAL)

    def _reap_round(self, server, now: float):
        server.reap(now)
        if self.tick_hooks and now - self._ticked >= TICK_INTERVAL:
            self._ticked = now
            self._run_hooks(self.tick_hooks, 'tick')
        if now - self._security_checked >= SECURITY_CHECK_INTERVAL:
            self._security_checked = now
            self.check_security()

    def check_security(self):
        """ Security switched off (or back on) at run time: refuse new connections while it is off. """
        on = self.security.active
        if on != self.security_on:
            self.security_on = on
            if on:
                logger.info(f'Web {self.security.service}: security system active again, accepting connections')
            else:
                logger.warning(f'Web {self.security.service}: security system switched OFF - '
                               f'new connections are refused until it is on again')

    # ------------------------------------------------------------------ checks
    def source_ok(self, peer: str) -> bool:
        """ PRIO 100 W3-2: loopback always; with private_only only private sources (core.security.private_source,
        fail closed); plain_public: a public source gets in with a warning in the log (the audit at its login) """
        if not (self.private_only or self.plain_public) or _loopback_host(peer):
            return True
        try:
            from core.security.private_source import is_private_source
            private = is_private_source(peer) is True
        except Exception:       # noqa: BLE001 - no helper or any error: no private source (fail closed)
            private = False
        if private:
            return True
        if self.private_only:
            log_throttled(logger, logging.WARNING, ('web_not_private', self.area),
                          f'Web {self.area}: connection from the public address {mask_host(peer)} refused '
                          f'(web.sys.net: home network only)')
            return False
        log_throttled(logger, logging.WARNING, ('web_plain_public', self.area),
                      f'Web {self.area}: connection without TLS from the public address {mask_host(peer)} - password '
                      f'and contents in clear text')
        return True

    def _make_allowed_hosts(self, port: int) -> set:
        hosts = {f'{name}:{port}' for name in _host_names(self.cfg['host'])}
        for entry in self.cfg['allowed_hosts']:
            hosts.update(_with_port(entry, port))         # PRIO 135: an entry without a port: the listener's port
        return hosts

    def host_allowed(self, host: str) -> bool:
        return str(host or '').strip().lower() in self._allowed_hosts

    def host_refused(self, host, ip: str):
        """ PRIO 135: one log line (throttled per listener) for a Host header not on the list - the name as it came,
        an address and the client masked (host_shown, mask_host); the sysop sees what to add to allowed_hosts """
        log_throttled(logger, logging.WARNING, ('web_host_refused', self.area),
                      f'Web {self.security.service}: Host {host_shown(host)} is not an allowed host name - '
                      f'{mask_host(ip)} refused (allowed_hosts: the name or address of this station)')

    def origin_allowed(self, headers) -> bool:
        site = headers.get('Sec-Fetch-Site')
        if site is not None and site not in ('same-origin', 'none'):
            return False
        origin = headers.get('Origin')
        if origin is None:
            return True
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        scheme = 'https' if self.secure else 'http'
        return parts.scheme == scheme and self.host_allowed(parts.netloc)

    # ------------------------------------------------------------------ dispatch
    def _cookie(self, headers, name: str = '') -> str:
        raw = headers.get('Cookie', '') or ''
        name = name or self.cookie_name
        for part in raw.split(';'):
            key, sep, value = part.strip().partition('=')
            if sep and key == name:
                return value.strip()
        return ''

    # ------------------------------------------------------------------ login token without session (O-9)
    # Hunt O-1 / Sec-24 (1): the login needed an anonymous session for its CSRF token; a flood of anonymous
    # sessions from a few nets pushed out the one of a person typing the password. Now GET /api/session without
    # a session hands out a signed token (time.nonce.HMAC) as cookie and in the answer, nothing is stored; a POST
    # on a route without login (login, register) is good when the X-CSRF header equals the cookie, the HMAC is
    # right and the token is at most PRE_TOKEN_TTL old (double submit, SameSite=Strict, Origin check before).
    @property
    def pre_cookie_name(self) -> str:
        return self.cookie_name + '_pre'

    def _pre_mac(self, stamp: str, nonce: str) -> str:
        msg = f'{self.area}|{stamp}|{nonce}'.encode('ascii', 'replace')
        return hmac.new(self._pre_key, msg, hashlib.sha256).hexdigest()[:32]

    def new_pre_token(self, now: float = None) -> str:
        stamp = str(int(time.monotonic() if now is None else now))
        nonce = os.urandom(8).hex()
        return f'{stamp}.{nonce}.{self._pre_mac(stamp, nonce)}'

    def _pre_check(self, token: str, now: float = None) -> str:
        """ 'ok', 'stale' (signed here, too old) or 'bad' (not signed by this listener). """
        parts = str(token or '').split('.')
        if len(parts) != 3:
            return 'bad'
        stamp, nonce, mac = parts
        if not stamp.isdigit() or len(stamp) > 12 or len(nonce) > 32 \
                or not hmac.compare_digest(mac.encode('ascii', 'replace'), self._pre_mac(stamp, nonce).encode()):
            return 'bad'
        age = (time.monotonic() if now is None else now) - int(stamp)
        return 'ok' if -5 <= age <= PRE_TOKEN_TTL else 'stale'

    def pre_token_state(self, req: Request, now: float = None) -> str:
        """ 'ok', 'stale' (the page fetches a new one), 'none' (no token cookie) or 'bad'. Header and cookie
            both signed here but different (two login tabs, the second one's cookie won): 'stale', no attack. """
        cookie = self._cookie(req.headers, self.pre_cookie_name)
        if not cookie:
            return 'none'
        header = req.headers.get('X-CSRF') or ''
        state = self._pre_check(cookie, now)
        if state != 'ok':
            return state
        if hmac.compare_digest(header.encode('ascii', 'replace'), cookie.encode('ascii', 'replace')):
            return 'ok'
        return 'stale' if self._pre_check(header, now) != 'bad' else 'bad'

    def cookie_header(self, token: str, expire: bool = False, name: str = '') -> tuple:
        value = f'{name or self.cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict'
        if expire:
            value += '; Max-Age=0'
        if self.secure:
            value += '; Secure'
        return 'Set-Cookie', value

    def dispatch(self, req: Request) -> Response:
        if req.method in ('GET', 'HEAD') and req.path in self.static:
            return self._static(req)
        route, allowed = self.app.find(req.method, req.path)
        if route is None:
            if allowed:
                resp = error_response(405)
                allow = sorted(set(allowed) | ({'HEAD'} if 'GET' in allowed else set()))
                resp.headers.append(('Allow', ', '.join(allow)))        # RFC 9110 (SECURITY>WEB-23 N3)
                return resp
            return error_response(404)
        req.cookie = self._cookie(req.headers)
        # a background poll of the page (X-Poll: 1, only on GET) is no activity: an open tab nobody uses ends
        # by the idle timeout, not only after abs_hours (hunt R42 W-H4); also the reads of System-Web W1, which
        # are POSTs (PRIO 100: POST /api/ui/query) - only fewer touches, never more rights
        touch = not ((req.method in ('GET', 'HEAD') or req.path in POLL_POSTS) and req.headers.get('X-Poll') == '1')
        req.session = self.sessions.get(req.cookie, touch) if req.cookie else None
        if req.method in ('POST', 'DELETE') and not self.origin_allowed(req.headers):
            return error_response(403, 'origin')
        if route.auth and (req.session is None or not req.session.user):
            # not logged in (any more): 401 before the CSRF check - an ended session is no attack, and the page
            # shows the login (hunt R42 W-H1). Nothing runs either way.
            return error_response(401)
        if route.csrf and not route.auth and req.session is None:
            pre = self.pre_token_state(req)
            if pre == 'ok':
                return route.fn(req)            # login / register with a login token (O-9), no session needed
            if pre == 'stale':
                return json_response({'error': 403, 'key': 'session'}, 403)    # the page fetches a new one
            if pre == 'bad':
                resp = json_response({'error': 403, 'key': 'csrf'}, 403)
                resp.reason = 'csrf'
                return resp
        if route.csrf and req.session is None and req.cookie:
            # the cookie of a session that ended (idle, logout in another tab): the page fetches a new token
            # and asks once more; not reported as http_bad (normal use, hunt R42 W-H1). The server cannot tell
            # an ended cookie from a made-up one: from STALE_COOKIE_MAX of them in STALE_COOKIE_WINDOW from one
            # address group it is no normal use any more -> http_bad 'session_unknown' (hunt O-8, Sec-24 NIT)
            resp = json_response({'error': 403, 'key': 'session'}, 403)
            if self._stale_cookie(req.ip):
                resp.reason = 'session_unknown'
            return resp
        if route.csrf and (req.session is None or not req.session.check_csrf(req.headers.get('X-CSRF'))):
            resp = json_response({'error': 403, 'key': 'csrf'}, 403)
            resp.reason = 'csrf'
            return resp
        if route.auth and not self._session_still_valid(req):
            self.sessions.drop(req.cookie)
            return error_response(401)
        if route.role and req.session.role != route.role:
            return error_response(403)
        return route.fn(req)

    def _stale_cookie(self, ip: str, now: float = None) -> bool:
        """ Count one unknown session cookie of ip's group; True at the STALE_COOKIE_MAX-th in the window and at
        every STALE_COOKIE_MAX-th after it (one report per batch, not one per request). Bounded. """
        now = time.monotonic() if now is None else now
        group = ip_group(ip)
        with self._stale_lock:
            entry = self._stale.get(group)
            if entry is None or now - entry[1] > STALE_COOKIE_WINDOW:
                if entry is None and len(self._stale) >= STALE_GROUPS_MAX:
                    old = [g for g, e in self._stale.items() if now - e[1] > STALE_COOKIE_WINDOW]
                    for g in old or sorted(self._stale, key=lambda g: self._stale[g][1])[:len(self._stale) // 4]:
                        del self._stale[g]
                entry = self._stale[group] = [0, now]
            entry[0] += 1
            return entry[0] % STALE_COOKIE_MAX == 0

    def _session_still_valid(self, req: Request) -> bool:
        """ A logged-in session ends when the account is blocked or switched off (R20b W-N5): the API of
        the area sets account_check(user, session data) -> bool; it runs at most every recheck_every seconds
        (SESSION_RECHECK; System-Web: every request, N7). """
        check = self.account_check
        sess = req.session
        if check is None:
            return True
        now = time.monotonic()
        if now - sess.data.get('checked', 0.0) < self.recheck_every and not self._must_recheck(sess.user, now):
            return True
        try:
            ok = check(sess.user, sess.data) is True
        except Exception as ex:
            ok = False              # fail closed, logged (B-0318)
            log_throttled(logger, logging.ERROR, ('web_recheck', self.area, ex.__class__.__name__),
                          f'Web {self.area}: account recheck failed ({ex.__class__.__name__}) - session ended')
        if ok:
            sess.data['checked'] = now
        return ok

    def recheck_user(self, user: str, seconds: float = RECHECK_NOW_TIME):
        """ Ending the sessions of user at once failed (CLEANUP>WEB-2 B10): for a while every request of
        user rechecks the account at once instead of every SESSION_RECHECK s. Never raises. """
        with self._recheck_lock:
            now = time.monotonic()
            self._recheck_now = {u: t for u, t in self._recheck_now.items() if t > now}
            self._recheck_now[str(user)] = now + float(seconds)

    def _must_recheck(self, user: str, now: float) -> bool:
        with self._recheck_lock:
            return self._recheck_now.get(user, 0.0) > now

    def _static(self, req: Request) -> Response:
        item = self.static[req.path]
        use_gz = item.gz is not None and _accepts_gzip(req.headers.get('Accept-Encoding', ''))
        etag = item.etag[:-1] + '-gz"' if use_gz else item.etag      # own ETag per representation
        headers = [('ETag', etag), ('Vary', 'Accept-Encoding')]
        if req.headers.get('If-None-Match', '') == etag:
            return Response(304, b'', item.ctype, headers, cache='no-cache')
        body = item.body
        if use_gz:
            body = item.gz
            headers.append(('Content-Encoding', 'gzip'))
        return Response(200, body, item.ctype, headers, cache='no-cache')

    # ------------------------------------------------------------------ base API
    def _api_health(self, req: Request) -> Response:
        return json_response({'ok': True, 'area': self.area})

    def _api_session(self, req: Request) -> Response:
        """ CSRF token for the page: the one of the session, or without a session a login token (O-9) - no
            anonymous session any more, a flood of them cannot push out anyone. """
        if req.session is not None:
            return json_response({'csrf': req.session.csrf, 'user': req.session.user})
        token = self._cookie(req.headers, self.pre_cookie_name)
        if self._pre_check(token) == 'ok' and self._pre_check(token, time.monotonic() + 300) == 'ok':
            return json_response({'csrf': token, 'user': ''})       # still good for 5 min: the same (other tabs)
        token = self.new_pre_token()
        return json_response({'csrf': token, 'user': ''},
                             headers=[self.cookie_header(token, name=self.pre_cookie_name)])

    def refusal(self, status: int, reason: str = '') -> Response:
        """ the body of a refusal of the transport (the gui listener answers in its own wire form; reason: the
        check that refused, e.g. 'host') """
        return error_response(status)

    def conn_closed(self, state):
        """ a connection of this listener closed (the gui listener ends the token bound to it) """

    # ------------------------------------------------------------------ access log
    def access_log(self, ip: str, method: str, path: str, status: int, size: int):
        logger.debug(f'Web {self.security.service}: {mask_host(ip)} {safe_text(method, 8)} {safe_text(path, 80)} '
                     f'{status} {size}')

    def open_connections(self) -> int:
        return self.server.open_connections() if self.server else 0

