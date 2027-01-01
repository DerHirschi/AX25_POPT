"""
S3.1 (doc/protokolle/fern_gui.md §2, §4-§7): the listener 'gui' of the remote GUI on the web stack.

It is the tested WebListener (limits, Slowloris, TLS, Host list, security service allow/admit/allow_tx) with its own
dispatch and no web page:

  * the ways under /gui/v1/ (login, resume [TB-FG-2], ticket, events/attach, events, query, call, logout, step_up), to
    core/ui_port/net/api.GuiApi; body and answer in the wire form of core/ui_port/wire.py;
  * no browser: a request with an Origin header is refused (403), so there is no cookie and no CSRF token;
    content type application/json only (415); a POST needs Content-Length (411), chunked is refused (411), a body
    over 256 KiB is refused before it is read (413); a Host header not on the list 403;
  * never behind a proxy: a request with X-Forwarded-For or a similar header is refused (400) - the address of
    the TCP connection is the one for audit, ban and binding (Security MUSS 2 to S3.0);
  * the token is bound to the TCP connection (ConnState.key); a closed control connection ends its token;
  * connections without a login: at most max_unauth at the same time, login_deadline_s to log in or attach;
  * off by default, 127.0.0.1; another address with TLS (the key file not readable by others) or, N199, without
    TLS: KOORDINATION>WEB-68 (the user's decision 29.12.) - also from a source outside the private networks (was
    closed after accept, SOLL B): a warning in the log and an audit line gui_plain_public at its login; the login
    and step-up audit says
    tls=False and no secret is revealed (SOLL D); "remote off" (remote_lock) answers 503 and ends every login;
    security switched off: no service.

Tk-free, standard library only (Python >= 3.8).
"""
import logging
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from cfg.web_cfg import GUI_AREA
from core.ui_port import wire
from core.ui_port.jobs import JobFailed
from core.ui_port.net import size_guard
from core.ui_port.net.api import error_answer
from core.ui_port.net.errors import Refused, TooLarge, Unavailable, WireError
from web.app import App, Response
from web.security_hook import WebSecurity
from web.server import AreaHTTPServer, WebListener, key_open_to_others
from web.session import SessionStore
from web.web_cfg import clean_area_cfg, gui_plain, is_loopback, start_problem, uses_tls

PREFIX = '/gui/v1/'
WIRE_TYPE = 'application/json; charset=utf-8'
POST_WAYS = ('login', 'resume', 'ticket', 'events/attach', 'query', 'call', 'logout', 'step_up', 'part',
             'parts')       # PRIO 168: the part size of the login (the core's api knows it, DEV-Core)
GET_WAYS = ('events',)


class WireResponse(Response):
    """ too_large: the size of an answer refused for its size (TW-P147-1), else 0 """
    __slots__ = ('too_large',)


def wire_response(status: int, data, keep: bool = True) -> Response:
    """ TW-P147-1: an answer over size_guard.ANSWER_BYTES (the client takes no larger wire message) goes out as
    JobFailed 'result too large' - never as it is (the client closed the connection on it). resp.too_large: the
    size then (the caller logs it with the way and name, _sized_note), else 0 """
    try:
        body = wire.dumps(data).encode('utf-8')
    except (TypeError, ValueError):
        status, body = 500, wire.dumps({'error': 'RuntimeError', 'msg': 'answer is no wire data'}).encode('utf-8')
    too_large = len(body) if len(body) > size_guard.ANSWER_BYTES else 0
    if too_large:
        status, error = error_answer(JobFailed(f'{size_guard.TOO_LARGE} ({too_large} bytes, at most '
                                               f'{size_guard.ANSWER_BYTES})'))
        body = wire.dumps(error).encode('utf-8')
    resp = WireResponse(status, body, WIRE_TYPE)
    resp.keep = keep
    resp.too_large = too_large
    return resp


def _sized_note(resp, way: str, body) -> Response:
    """ TW-P147-1: the log line of a refused oversized answer, with the way and the name asked """
    size = getattr(resp, 'too_large', 0)
    if size:
        name = body.get('name') if way in ('query', 'call') and isinstance(body, dict) else ''
        size_guard.note(way, name if isinstance(name, str) and name else way, size)
    return resp


def error_wire(ex, keep: bool = True) -> Response:
    resp = wire_response(ex.status, {'error': type(ex).__name__, 'msg': str(ex)}, keep=keep)
    return resp


def _bad(resp: Response, reason: str) -> Response:
    resp.reason = reason
    return resp


# PRIO 135: the text of a refused Host header (core/ui_port/net/client and gui/remote_connect/connect_model read it)
HOST_REFUSED = 'host name not allowed'
_STATUS_CLASS = {400: WireError, 403: Refused, 411: WireError, 413: TooLarge, 415: WireError, 503: Unavailable}


def secrets_plain_on() -> bool:
    """ N201: the local switch gui.secrets_plain ('show secrets without TLS'), read at each reveal so a save on the
    page counts at once. Only exactly True counts; a read error counts as off (no secret in clear text) """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get(GUI_AREA) or {}
        return isinstance(gui, dict) and gui.get('secrets_plain') is True
    except Exception:       # noqa: BLE001 - fail closed
        return False


def _private(ip: str) -> bool:
    """ N199 SOLL B: core.security.private_source (Security's helper; never raises, fail closed) """
    try:
        from core.security.private_source import is_private_source
        return is_private_source(ip) is True
    except Exception:       # noqa: BLE001 - no helper or any error: no private source (fail closed)
        return False


class GuiHTTPServer(AreaHTTPServer):
    """ the web stack's server with the limit and the deadline of connections without a login """

    def _verify(self, request, client_address) -> bool:
        listener = self.listener
        ip = str(client_address[0])
        if listener.plain and not _private(ip):
            # KOORDINATION>WEB-68 (the user's decision 29.12., was N199 SOLL B, a refusal): without TLS also from a
            # public address - the user sees to the encryption (TLS, VPN, SSH tunnel). A warning here, the audit
            # line at the login (gui_plain_public); ban and whitelist decide as for every source
            log_throttled(logger, logging.WARNING, ('gui_not_private',),
                          f'GUI listener without TLS: connection from the public address {mask_host(ip)} - password '
                          f'and contents in clear text')
        if not super()._verify(request, client_address):
            return False
        with self._conn_lock:
            # E11.23b: a connection that had a login (its session ended: replaced, password_changed, account_changed,
            # logout) is no connection "without a login" - reap closes it at the deadline; counted, the old event
            # connections of a relogin refused every new login of the address for login_deadline_s
            unbound = [st for st in self._conns.values()
                       if not getattr(st, 'was_bound', False) and not listener.api.store.bound(st.key)]
        # SECURITY>CORE-45 KANN 1: one connection without a login per address (the new one is counted already);
        # all addresses together max_unauth, plus one free place for an address that logged in within 24 h
        # (loopback is exempt from the per-address rule: every local client has the same address)
        same_ip = 0 if is_loopback(ip) else sum(1 for st in unbound if st.peer_ip == ip)
        limit = listener.cfg['max_unauth'] + (1 if listener.known_ip(ip) else 0)
        if same_ip > 1 or len(unbound) > limit:
            with self._conn_lock:
                state = self._conns.pop(request, None)
                if state is not None:
                    left = self._per_ip.get(state.peer_ip, 1) - 1
                    if left > 0:
                        self._per_ip[state.peer_ip] = left
                    else:
                        self._per_ip.pop(state.peer_ip, None)
            log_throttled(logger, logging.WARNING, ('gui_unauth_full',),
                          f'GUI listener: too many connections without a login - '
                          f'{mask_host(str(client_address[0]))} refused')
            return False
        return True

    def reap(self, now: float):
        super().reap(now)
        listener = self.listener
        deadline = listener.cfg['login_deadline_s']
        late = []
        with self._conn_lock:
            for state in self._conns.values():
                if not state.timed_out and state.accepted and now - state.accepted > deadline \
                        and state.phase not in ('work', 'send') and not listener.api.store.bound(state.key):
                    state.timed_out = True
                    late.append(state)
        for state in late:
            # the deadline exceeded: reported like a slow head, the ban rule decides about repeats; a connection
            # that had a login (logout, idle_s/max_s, "remote off", account end) is closed without a report -
            # else a remote admin could get banned for it (SECURITY>KOORDINATION-405 S3)
            if not state.was_bound:
                listener.security.slow_client(state.peer_ip)
            try:
                state.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass            # already closed by the client: nothing to end


class GuiListener(WebListener):
    def __init__(self, area_cfg: dict, core=None, api=None, security: WebSecurity = None):
        cfg = clean_area_cfg(GUI_AREA, area_cfg)
        self.core = core
        self._api = api
        super().__init__(GUI_AREA, cfg, app=App(GUI_AREA), security=security or WebSecurity(GUI_AREA),
                         static_root='/nonexistent')
        self.refuse_proxy_headers = True
        self.host_status = 403
        self.chunked_status = 411
        self.secure = uses_tls(self.cfg)
        self.plain = gui_plain(self.cfg)        # N199: outside loopback without TLS (WEB-68: public sources too, audited)
        if self._api is not None:               # a given api (tests, the core) learns the case as well
            self._api.tls, self._api.clear_net = self.secure, self.plain
            self._api.drop_conn = self.drop_conn
        self._known_ips = {}            # address -> time.monotonic() of its last valid login (free place, 24 h)
        self._known_lock = threading.Lock()     # logins and _verify run in several threads (KANN, R68)
        self.security_headers = ['X-Content-Type-Options: nosniff', 'Referrer-Policy: no-referrer',
                                 'Cross-Origin-Resource-Policy: same-origin']
        if self.secure:
            self.security_headers.append('Strict-Transport-Security: max-age=31536000')
        self.sessions = SessionStore(60, 60)     # unused: no cookies on this listener
        self.tick_hooks.append(self._tick)
        self._remote_off = False
        self._open_args = None          # the listener_open notice went out (listener_closed at the stop)
        self._open_id = 0

    @property
    def api(self):
        if self._api is None:
            from core.ui_port.net.api import GuiApi
            from core.ui_port.net import transfers
            transfers.set_result_max(self.cfg.get('result_max', transfers.RESULT_MAX_DEFAULT))     # §5.3, clamped
            self._api = GuiApi(self.core, tls=self.secure, clear_net=self.plain, secrets_plain=secrets_plain_on,
                               idle_s=self.cfg['idle_s'], max_s=self.cfg['max_s'], max_gui=self.cfg['max_gui'])
        if getattr(self._api, 'drop_conn', None) is None:
            self._api.drop_conn = self.drop_conn        # TB-FG-2: a resume closes the login's old connection
        return self._api

    # ------------------------------------------------------------------ life cycle
    def start(self) -> str:
        """ '' if the listener runs, else the reason (logged) """
        cfg = self.cfg
        problem = start_problem(GUI_AREA, cfg, False, self.security.active, True)
        if not problem and uses_tls(cfg):
            try:
                if key_open_to_others(cfg['tls_key']):
                    problem = 'TLS key file is readable for group/others (chmod 600)'
                else:
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                    ctx.load_cert_chain(cfg['tls_cert'], cfg['tls_key'])
                    self.ssl_ctx = ctx
            except (ssl.SSLError, OSError, ValueError) as ex:
                problem = f'TLS: {ex.__class__.__name__}'
        if not problem:
            try:
                self.api                                    # built before the first connection
                self.server = GuiHTTPServer(self)
            except OSError as ex:
                problem = f'bind: {ex.strerror or ex}'
        if problem:
            logger.error(f'GUI listener: not started: {problem}')
            return problem
        host, port = self.address
        self._allowed_hosts = self._make_allowed_hosts(port)
        self.security.register((host, port))
        self.security_on = True
        self._security_checked = time.monotonic()
        self._running.set()
        for name, target in (('web_gui', self._serve), ('web_gui_reaper', self._reaper)):
            th = threading.Thread(target=target, name=name, daemon=True)
            th.start()
            self._threads.append(th)
        logger.info(f'GUI listener: listening on port {port}{" (TLS)" if self.ssl_ctx else ""}')
        # KOORDINATION>CORE-110 (Security 376): every way the remote control goes on is seen by the sysop
        self._open_args = {'host': str(host), 'port': int(port), 'tls': bool(self.ssl_ctx)}
        # SECURITY>CORE-50: outside loopback the remote control is reachable from the net - 'warn' (the same test
        # as the TLS duty above)
        # N199 (SECURITY>KOORDINATION-594 b): without TLS its own text - only home network addresses
        text = (f'remote GUI listener open on {host}:{port}, without TLS '
                f'(password and contents in clear text, also to public addresses)' if self.plain else
                f"remote GUI listener open on {host}:{port}, TLS {'yes' if self.ssl_ctx else 'no'}")
        self._open_args['plain'] = self.plain
        self._open_id = self.security.notice('listener_open', text, self._open_args,
                                             severity='info' if is_loopback(cfg['host']) else 'warn')
        return ''

    def stop(self):
        if self._api is not None:
            self._api.close('listener_stop')
        super().stop()
        opened, self._open_args = getattr(self, '_open_args', None), None
        if opened:
            self.security.notice_done(getattr(self, '_open_id', 0), 'gui_listener')   # KANN: only what is open
            self._open_id = 0
            self.security.notice('listener_closed', f"remote GUI listener closed ({opened['host']}:"
                                                    f"{opened['port']})", opened)

    def _tick(self):
        """ about once a second: lifetimes and account checks; "remote off" ends every login """
        api = self._api
        if api is None:
            return
        try:
            locked = api._lock_state()[0]
        except Exception as ex:     # noqa: BLE001 - not readable counts as locked (fail closed), B-0318: logged
            log_throttled(logger, logging.WARNING, ('gui_lock_state',),
                          f'GUI listener: remote lock not readable ({ex.__class__.__name__}) - counts as off')
            locked = True
        if locked and not self._remote_off:
            logger.warning('GUI listener: remote control off - every remote GUI logged out')
        self._remote_off = locked
        if locked:
            api.store.clear('remote_off')
        api.tick()

    def conn_closed(self, state):
        api = self._api
        if api is not None:
            api.conn_closed(state.key)

    def drop_conn(self, conn_key):
        """ TB-FG-2 (SECURITY>WEB-81 SOLL 1): a resume took the login over - its old (half open) connection is
        closed at once; a login never has two control connections """
        server = self.server
        if server is None or conn_key is None:
            return
        with server._conn_lock:
            socks = [st.sock for st in server._conns.values() if st.key == conn_key]
        for sock in socks:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass            # already closed: nothing to end

    def refusal(self, status: int, reason: str = '') -> Response:
        cls = _STATUS_CLASS.get(status)
        # PRIO 135: the client tells a refused Host header apart (its own text, not "refused (403)")
        msg = HOST_REFUSED if reason == 'host' else f'refused ({status})'
        if cls is None:
            return wire_response(status, {'error': 'Refused', 'msg': msg}, keep=False)
        return wire_response(status, {'error': cls.__name__, 'msg': msg}, keep=False)

    def _api_health(self, req):     # no /api/health on this listener (no route)
        return error_wire(Refused('unknown way'))

    # ------------------------------------------------------------------ requests
    KNOWN_S = 24 * 3600
    KNOWN_MAX = 64

    def _note_login(self, ip: str):
        now = time.monotonic()
        with self._known_lock:
            known = self._known_ips
            known[ip] = now
            for old in [k for k, t in known.items() if now - t > self.KNOWN_S]:
                known.pop(old, None)
            while len(known) > self.KNOWN_MAX:
                known.pop(min(known, key=known.get), None)

    def _audit_plain_public(self, way: str, ip: str, body):
        """ WEB-68: a login (or resume) without TLS from a public address - one audit line, the call as the login
        named it (never the password) """
        if not self.plain or _private(ip):
            return
        call = body.get('call') if isinstance(body, dict) and way == 'login' else ''
        try:
            self.security.audit('gui_plain_public', str(call or '')[:12], ip, way=way)
        except Exception as ex:     # noqa: BLE001 - the audit never fails the login
            log_throttled(logger, logging.WARNING, ('gui_plain_audit', type(ex).__name__),
                          f'GUI listener: audit of a plain login failed ({type(ex).__name__})')

    def known_ip(self, ip: str) -> bool:
        with self._known_lock:
            t = self._known_ips.get(ip)
        return t is not None and time.monotonic() - t <= self.KNOWN_S

    def dispatch(self, req) -> Response:
        # refusals the PoPT GUI never causes carry a reason: http_bad for http_abuse (KANN, R68); a 401 of a
        # token does not (an idle or replaced login gives it to the real GUI too, S3)
        if not req.path.startswith(PREFIX):
            return _bad(error_wire(Refused('unknown way'), keep=False), 'gui_way')
        way = req.path[len(PREFIX):]
        if req.method == 'POST' and way in POST_WAYS:
            pass
        elif req.method == 'GET' and way in GET_WAYS:
            pass
        elif way in POST_WAYS or way in GET_WAYS:
            resp = error_wire(Refused('method'), keep=False)
            resp.status = 405
            return _bad(resp, 'gui_method')
        else:
            return _bad(error_wire(Refused('unknown way'), keep=False), 'gui_way')
        if req.headers.get('Origin') is not None or req.headers.get('Sec-Fetch-Site') is not None:
            resp = error_wire(Refused('no browser'), keep=False)
            resp.reason = 'origin'
            return resp
        if self._remote_off:
            return error_wire(Unavailable('remote control is off'), keep=False)
        body = {}
        if req.method == 'POST':
            ctype = (req.headers.get('Content-Type') or '').split(';')[0].strip().lower()
            if ctype != 'application/json':
                resp = wire_response(415, {'error': 'WireError', 'msg': 'content type application/json only'},
                                     keep=False)
                return _bad(resp, 'gui_ctype')
            try:
                body = wire.loads(req.body) if req.body else {}
            except ValueError:
                return _bad(error_wire(WireError('body is no wire data'), keep=False), 'gui_wire')
        query = dict(parse_qsl(req.query or '', keep_blank_values=False)) if way == 'events' else {}
        conn = req.conn
        key = conn.key if conn is not None else None
        peer = conn.peer_ip if conn is not None else req.ip
        api = self.api
        if way == 'login':
            status, answer = api.login(body, key, peer)
            if status == 200:
                self._note_login(peer)
                self._audit_plain_public(way, peer, body)
        elif way == 'resume':           # TB-FG-2: the login of a stalled connection goes on here (no password)
            status, answer = api.resume(body, key, peer)
            if status == 200:
                self._note_login(peer)
                self._audit_plain_public(way, peer, body)
        else:
            token = self._bearer(req.headers)

            def still_open():
                return self._running.is_set() and conn is not None and not conn.timed_out
            status, answer = api.request(way, token, body, key, peer, query=query, still_bound=still_open)
        if status == 200 and conn is not None and not conn.was_bound and api.store.bound(key):
            conn.was_bound = True       # login or event attach: no slow_client once it is unbound again (S3)
        resp = wire_response(status, answer)
        if status == 200 and not getattr(resp, 'too_large', 0):
            resp.sent = api.delivery_hook(way, answer)     # §5.3 M2: a large result's idle clock from the delivery
        return _sized_note(resp, way, body)

    @staticmethod
    def _bearer(headers) -> str:
        value = headers.get('Authorization') or ''
        scheme, _, token = value.partition(' ')
        return token.strip() if scheme.lower() == 'bearer' else ''

    def access_log(self, ip: str, method: str, path: str, status: int, size: int):
        logger.debug(f'GUI listener: {mask_host(ip)} {method[:8]} {path[:40]} {status} {size}')
