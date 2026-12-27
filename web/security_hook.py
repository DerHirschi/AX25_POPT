"""
Web listeners <-> PoPT security system (DEV-Security, core/security; doc/specs/security_api.txt,
DEV-Security/berichte/SECURITY_WEB_ANBINDUNG.md §5).

The security system is mandatory for the web server (user decision): there is no own fallback
protection and no switch "without security". Before the core started it, get_security() is the
NullSecurity that allows everything: then the listener does not start (active, R17b SOLL).

Call order of the server:
    accept()                  admit(peer_ip)                 False -> close
    first bytes               check_first(peer_ip, data)     False -> close
    every request             ip = client_ip(peer_ip, xff); allow(ip); count(ip, rx=…, packets=1)
    every response            allow_tx(ip); count(ip, tx=…, packets=0)
    400/413/431/Host/CSRF     bad_request(ip, reason)        (kind http_bad, A6)
    head deadline exceeded    slow_client(ip)                (kind slow_client, A6)

Fail closed: if the security system raises in accept/allow/allow_tx, the request is refused.
Not here: request paths, query strings, cookies, passwords, confirmation codes.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SERVICES = {'bbs': 'web_bbs', 'sys': 'web_sys', 'gui': 'gui'}     # gui: remote GUI listener (S3.1)
PORT_ID = -1        # the web listeners are no radio ports


def _load_security():
    try:
        from core.security import get_security
        return get_security
    except ImportError:         # pragma: no cover - core.security is part of PoPT since round 2
        return None


def _load_probe():
    try:
        from core.security.detect import probe
        return probe
    except ImportError:         # pragma: no cover
        return None


def _load_client_ip():
    """ DEV-Security A4: client_ip(service, peer_ip, xff) -> str """
    try:
        from core.security.proxy import client_ip
        return client_ip
    except ImportError:
        return None


def _load_fail_kinds():
    try:
        from core.security.engine import FAIL_KINDS
        return frozenset(FAIL_KINDS)
    except ImportError:         # pragma: no cover
        return frozenset()


def _plain(value, limit: int) -> str:
    """ Printable text only (the audit channel writes to the log: no line breaks, R18 NIT). """
    return ''.join(ch for ch in str(value or '') if ch.isprintable())[:limit]


def is_tls_hello(data: bytes) -> bool:
    data = bytes(data[:3])
    return len(data) == 3 and data[0] == 0x16 and data[1] == 0x03 and data[2] <= 0x04


class WebSecurity:
    def __init__(self, area: str, port_id: int = PORT_ID, get_security=None, probe=None, client_ip=None,
                 fail_kinds=None):
        self.area = area
        self.service = SERVICES[area]
        self.port_id = int(port_id)
        self._get_security = get_security if get_security is not None else _load_security()
        self._probe = probe if probe is not None else _load_probe()
        self._client_ip = client_ip if client_ip is not None else _load_client_ip()
        kinds = fail_kinds if fail_kinds is not None else _load_fail_kinds()
        self.a6 = 'http_bad' in kinds and 'slow_client' in kinds
        self.http_expect = self._http_expect_supported()

    # ------------------------------------------------------------------ capabilities
    def _http_expect_supported(self) -> bool:
        """ DEV-Security A2: an HTTP request line is no probe with expect='http'. """
        if self._probe is None:
            return False
        try:
            return self._probe(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n', 'http') == ''
        except Exception:
            return False

    @property
    def proxy_support(self) -> bool:
        return self._client_ip is not None

    @property
    def active(self) -> bool:
        """ The real security system runs (NullSecurity has active = False) AND its master switch is on:
        with security.enabled = False the engine allows everything and records nothing (R18 S4). """
        sec = self._sec()
        if sec is None or getattr(sec, 'active', False) is not True:
            return False
        admin = getattr(sec, 'admin', None)
        if admin is None:
            return False
        try:
            return (admin.get_cfg() or {}).get('enabled') is True
        except Exception as ex:
            _warn(self.service, 'enabled', ex)
            return False

    def is_trusted_proxy(self, peer_ip: str) -> bool:
        """ Is the socket peer a configured reverse proxy of this service (A4)? """
        return self._call('is_trusted_proxy', self.service, peer_ip, fail=False) is True

    @property
    def proxy_ready(self) -> bool:
        """ security.trusted_proxies has at least one entry for this service. Without one client_ip()
        never believes X-Forwarded-For: every request would count for the (protected) proxy address
        and nobody could ever be banned (SECURITY>WEB-1 SOLL 1). """
        sec = self._sec()
        admin = getattr(sec, 'admin', None)
        if admin is None:
            return False
        try:
            proxies = (admin.get_cfg() or {}).get('trusted_proxies') or {}
            return bool(proxies.get(self.service))
        except Exception as ex:
            _warn(self.service, 'trusted_proxies', ex)
            return False

    # ------------------------------------------------------------------ plumbing
    def _sec(self):
        if self._get_security is None:
            return None
        try:
            return self._get_security()
        except Exception as ex:
            _warn(self.service, 'get_security', ex)
            return None

    def _call(self, name: str, *args, fail=None, **kwargs):
        sec = self._sec()
        if sec is None:
            return fail
        try:
            return getattr(sec, name)(*args, **kwargs)
        except Exception as ex:
            _warn(self.service, name, ex)
            return fail

    # ------------------------------------------------------------------ service
    def register(self, local: tuple):
        self._call('register_service', self.service, proto='tcp', port_id=self.port_id, local=tuple(local))

    def unregister(self):
        self._call('unregister_service', self.service, port_id=self.port_id)

    def notice(self, kind: str, text: str, args=None, severity: str = 'info') -> int:
        """ a notice for the sysop in the area of this service (0 when Security is not there) """
        return self._call('notice', self.service, kind, text=text, args=dict(args or {}), severity=severity,
                          fail=0) or 0

    def notice_done(self, nid: int, who: str):
        """ a notice of this service is no longer true (the listener closed): state 'done' """
        sec = self._sec()
        admin = getattr(sec, 'admin', None) if sec is not None and nid else None
        if admin is None or not hasattr(admin, 'notice_state'):
            return
        try:
            admin.notice_state([int(nid)], 'done', who=who)
        except Exception as ex:     # noqa: BLE001 - only the notice state; the listener is closed anyway
            _warn(self.service, 'notice_state', ex)

    # ------------------------------------------------------------------ checks (fail closed)
    def admit(self, peer_ip: str) -> bool:
        """ Right after accept(); reports tcp_connect / not_whitelisted itself. """
        if self._get_security is None:
            return False
        return self._call('accept', self.service, peer_ip, port_id=self.port_id, fail=False) is True

    def allow(self, ip: str) -> bool:
        if self._get_security is None:
            return False
        return self._call('allow', self.service, ip, fail=False) is True

    def allow_tx(self, ip: str) -> bool:
        if self._get_security is None:
            return False
        return self._call('allow_tx', self.service, ip, fail=False) is True

    def check_first(self, peer_ip: str, data: bytes, tls: bool = False) -> bool:
        """ First bytes of a connection (decrypted ones on a TLS listener). False = close.
        A TLS ClientHello on a plain listener is no probe (someone typed https://), only http_bad. """
        if not tls and is_tls_hello(data):
            self.bad_request(peer_ip, 'tls_on_plain')
            return False
        if not self.http_expect:
            # before A2 check_data would call HTTP itself a protocol_probe (ban) - not called;
            # anything that is no HTTP request line is refused by the server with 400
            return True
        # only the head: a short request may carry its body (a login with a password) in the first 256 bytes
        head = bytes(data[:256])
        ends = [i + len(mark) for mark in (b'\r\n\r\n', b'\n\n') for i in (head.find(mark),) if i >= 0]
        if ends:
            head = head[:min(ends)]
        if self.service == 'gui':
            # SECURITY>CORE-46: the remote GUI gives the request line only (enough for probe(expect='http'))
            nl = head.find(b'\n')
            if nl >= 0:
                head = head[:nl + 1]
        return self._call('check_data', self.service, peer_ip, head, expect='http',
                          port_id=self.port_id, fail=False) is True

    def client_ip(self, peer_ip: str, xff=None) -> str:
        """ Real client IP. Only core.security decides about X-Forwarded-For (A4); without it the
        header is ignored. xff: header value or list of values. """
        if self._client_ip is None or not xff:
            return peer_ip
        try:
            return str(self._client_ip(self.service, peer_ip, xff) or peer_ip)
        except Exception as ex:
            _warn(self.service, 'client_ip', ex)
            return peer_ip

    # ------------------------------------------------------------------ events
    def count(self, ip: str, rx: int = 0, tx: int = 0, packets: int = 1):
        self._call('count', self.service, ip, rx=int(rx), tx=int(tx), port_id=self.port_id, packets=int(packets))

    def bad_request(self, ip: str, reason: str):
        if self.a6:
            self._call('report', self.service, ip, 'http_bad', port_id=self.port_id, reason=str(reason)[:32])

    def not_private(self, ip: str, **detail):
        """ N199 SOLL B: a source outside the private networks on a listener without TLS - reported like a refusal of
        the whitelist ('not_whitelisted', no reason of its own), also before A6 """
        self._call('report', self.service, ip, 'not_whitelisted', port_id=self.port_id, **detail)

    def slow_client(self, ip: str):
        if self.a6:
            self._call('report', self.service, ip, 'slow_client', port_id=self.port_id)

    def abuse(self, ip: str, call: str, reason: str):
        """ Repeated misuse of an account (webmail: many 429, SECURITY>WEB-12): http_abuse warns, never bans (N47). """
        self._call('report', self.service, ip, 'http_abuse', port_id=self.port_id, call=str(call or '')[:12],
                   reason=str(reason)[:32])

    def login_fail(self, ip: str, call: str, reason: str = '', attempt: int = 0):
        self._call('report', self.service, ip, 'login_fail', port_id=self.port_id, call=str(call or '')[:12],
                   reason=str(reason)[:32], attempt=int(attempt))

    def audit(self, action: str, call: str = '', ip: str = '', **detail):
        """ DEV-Security A5: who did what (login, password set/changed, sessions ended, sysop actions).
        Missing on older security states and a no-op in the NullSecurity - never fails the request. """
        self._call('audit', self.service, _plain(action, 32), call=_plain(call, 12), ip=_plain(ip, 64), **detail)

    def login_ok(self, ip: str, call: str):
        self._call('report', self.service, ip, 'login_ok', port_id=self.port_id, call=str(call or '')[:12])


def _warn(service: str, what: str, ex: Exception):
    """ Security system call failed: once a minute per call and error class, only the class name in the
    text (the message may carry an address or an X-Forwarded-For value); details at DEBUG (LOGS>WEB-1 W2/W3). """
    key = ('web_security', service, what, ex.__class__.__name__)
    log_throttled(logger, logging.WARNING, key, f'Web security ({service}): {what}: {ex.__class__.__name__}')
    if logger.isEnabledFor(logging.DEBUG):
        log_throttled(logger, logging.DEBUG, key + ('tb',), f'Web security ({service}): {what}', exc_info=True)
