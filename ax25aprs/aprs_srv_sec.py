"""
    PoPT - built-in APRS server <-> PoPT security system (PRIO 74, SKIZZE_APRS_SERVER.md §3, §10-12;
    reviews SECURITY>APRS-1..4). Tk-free; called from the server thread only; never blocks, never raises.

    - admit(ip): sec.accept('aprs_srv', ip) right after accept(), before the first byte is sent.
    - check_first(ip, data): sec.check_data on the first received bytes (scanner detection).
    - login_wait(ip, call): max(login_wait per call, login_wait_ip); wait > 0 -> close without check.
    - login_ok / login_fail(ip, call, reason): reasons 'no_secret' | 'bad_secret' | 'bad_call'.
    - public_notice(open): sec.notice('aprs', 'srv_public', severity='warn', key=...) while the server is open
      to public networks; done when it closes again.
    A raising security system means refuse (B-0318): accept/check -> False, a raising wait check switches the
    own FailLock on (5 failed logins in 10 min -> 10 min) for LOCAL_BRAKE_SEC. Without a security system the
    own FailLock does the braking.
    SECURITY>APRS-9 (R40): the system counts only if sec.is_active() (master switch on, not only 'active');
    the own FailLock always counts and brakes (also with an active system and for addresses on its protection
    list); IPv6 is braked per /64; the system's wait is asked per address only, never per call (a stranger
    must not lock out the real user by his call).
"""
import ipaddress
import logging
import time

from ax25.ax25_ports.telnet.security_hook import FailLock
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SERVICE = 'aprs_srv'
NOTICE_KEY = 'aprs|srv_public'
LOCAL_BRAKE_SEC = 600.0
FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK = 5, 600.0, 600.0
_FAILED = object()


def norm_ip(ip) -> str:
    """ '::ffff:198.51.100.7' -> '198.51.100.7'; other text unchanged (as core.security hot_ip) """
    text = str(ip or '')
    try:
        addr = ipaddress.ip_address(text.split('%', 1)[0])
    except ValueError:
        return text
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def brake_key(ip) -> str:
    """ key of the own FailLock: IPv4 per address, IPv6 per /64 (one host owns a whole /64) """
    text = norm_ip(ip)
    try:
        addr = ipaddress.ip_address(text.split('%', 1)[0])
    except ValueError:
        return text
    if isinstance(addr, ipaddress.IPv6Address) and not addr.is_loopback:
        return str(ipaddress.ip_network(f'{addr}/64', strict=False))
    return str(addr)


def address_class(ip) -> str:
    """ 'loopback' | 'private' | 'public' of a client address (SECURITY>APRS-3 SOLL-2): private are only
    RFC 1918, fc00::/7 and link-local; CGNAT 100.64.0.0/10 and everything unreadable counts as public """
    try:
        addr = ipaddress.ip_address(norm_ip(ip).split('%', 1)[0])
    except ValueError:
        return 'public'
    if addr.is_loopback:
        return 'loopback'
    if addr.is_link_local:
        return 'private'
    if isinstance(addr, ipaddress.IPv4Address):
        if any(addr in net for net in _V4_PRIVATE):
            return 'private'
        return 'public'
    if addr in _V6_ULA:
        return 'private'
    return 'public'


def network_is_private(net) -> bool:
    """ an allow entry counts as private only inside RFC 1918, fc00::/7, link-local or loopback (Python's
    is_private would also take documentation and other reserved ranges) """
    if net.version == 4:
        return any(net.subnet_of(p) for p in _V4_PRIVATE + _V4_LOCAL)
    return any(net.subnet_of(p) for p in _V6_LOCAL)


_V4_PRIVATE = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
_V6_ULA = ipaddress.ip_network('fc00::/7')
_V4_LOCAL = tuple(ipaddress.ip_network(n) for n in ('127.0.0.0/8', '169.254.0.0/16'))
_V6_LOCAL = tuple(ipaddress.ip_network(n) for n in ('fc00::/7', 'fe80::/10', '::1/128'))


def _load_security():
    try:
        from core.security import get_security
        return get_security
    except ImportError:
        return None


class APRSServerSecurity:
    def __init__(self, clock=time.time, get_security=None):
        self._get_security = get_security if get_security is not None else _load_security()
        self._clock = clock
        self.faillock = FailLock(FAIL_COUNT, FAIL_WINDOW, FAIL_LOCK, clock)
        self._local_brake_until = 0.0
        self._notice_id = 0

    def _sec(self):
        """ None: the documented state 'no security system' (not importable, active False);
        _FAILED: get_security() raised - never treated as 'allowed' (B-0318, SECURITY>APRS-6 MUSS-1) """
        if self._get_security is None:
            return None
        try:
            sec = self._get_security()
        except Exception as ex:     # noqa: BLE001 - fail closed, see _call
            log_throttled(logger, logging.ERROR, ('aprs_srv_sec_get', type(ex).__name__),
                          f'APRS server: security system failed, refusing: {ex}')
            return _FAILED
        if sec is None or not getattr(sec, 'active', True):
            return None
        is_active = getattr(sec, 'is_active', None)
        if callable(is_active):
            try:
                if is_active() is not True:
                    return None             # system switched off: the own FailLock brakes (R40 SOLL-1)
            except Exception as ex:     # noqa: BLE001 - fail closed, see _call
                log_throttled(logger, logging.ERROR, ('aprs_srv_sec_active', type(ex).__name__),
                              f'APRS server: security state not readable, refusing: {ex}')
                return _FAILED
        return sec

    def _call(self, name, *args, fail=None, **kwargs):
        sec = self._sec()
        if sec is None:
            return None
        if sec is _FAILED or not hasattr(sec, name):
            return fail                     # active system without the method: also fail closed
        try:
            return getattr(sec, name)(*args, **kwargs)
        except Exception as ex:     # noqa: BLE001 - the caller decides fail closed via `fail`
            log_throttled(logger, logging.WARNING, ('aprs_srv_sec', name, type(ex).__name__),
                          f'APRS server security: {name}: {ex}')
            return fail

    @property
    def external(self) -> bool:
        sec = self._sec()
        return sec is not None and sec is not _FAILED

    # ------------------------------------------------------------------ service
    def register(self, local: tuple):
        self._call('register_service', SERVICE, proto='tcp', local=tuple(local))

    def unregister(self):
        self._call('unregister_service', SERVICE)

    # ------------------------------------------------------------------ checks
    def admit(self, ip) -> bool:
        """ right after accept(), before any byte: False = close at once """
        ip = norm_ip(ip)
        if self.faillock.is_locked(brake_key(ip)):
            return False
        return self._call('accept', SERVICE, ip, fail=False) is not False

    def check_first(self, ip, data: bytes) -> bool:
        """ first received bytes: False = foreign protocol (scanner), close """
        return self._call('check_data', SERVICE, norm_ip(ip), bytes(data[:256]), expect='text',
                          fail=False) is not False

    def allow_tx(self, ip) -> bool:
        return self._call('allow_tx', SERVICE, norm_ip(ip), fail=False) is not False

    def login_wait(self, ip, call: str) -> float:
        """ seconds this login attempt has to wait; > 0: close without checking the password """
        ip = norm_ip(ip)
        if self.faillock.is_locked(brake_key(ip)):
            return FAIL_LOCK                # own brake first, whatever the system says (R40 MUSS-1)
        sec = self._sec()
        if sec is None:
            return 0.0
        if sec is _FAILED:
            self._local_brake_until = self._clock() + LOCAL_BRAKE_SEC
            return 0.0
        # R40 SOLL-2: per address only; a wait per call would let a stranger lock out the real user
        wait = self._call('login_wait_ip', SERVICE, ip, fail=_FAILED)
        if wait is _FAILED:
            self._local_brake_until = self._clock() + LOCAL_BRAKE_SEC
            return 0.0
        try:
            return max(0.0, float(wait or 0.0))
        except (TypeError, ValueError):
            self._local_brake_until = self._clock() + LOCAL_BRAKE_SEC
            return 0.0

    def not_allowed(self, ip):
        """ address outside the allowed networks (SECURITY>APRS-6 SOLL-1): counted by the rule set """
        self._call('report', SERVICE, norm_ip(ip), 'not_whitelisted')

    def login_ok(self, ip, call: str):
        ip = norm_ip(ip)
        self.faillock.ok(brake_key(ip))
        self._call('report', SERVICE, ip, 'login_ok', call=str(call or '')[:12])

    def login_fail(self, ip, call: str, reason: str):
        """ every login without a valid server password from outside loopback (SECURITY>APRS-3 SOLL-1) """
        ip = norm_ip(ip)
        self.faillock.fail(brake_key(ip))   # R40 MUSS-1: always counted and braked, also with the system on
        self._call('report', SERVICE, ip, 'login_fail', call=str(call or '')[:12], reason=str(reason)[:16])

    # ------------------------------------------------------------------ notice
    def public_notice(self, is_open: bool):
        """ SECURITY>APRS-2 MUSS-P5 / APRS-3 NIT-1: one notice while open to public networks, done when closed """
        if is_open:
            nid = self._call('notice', 'aprs', 'srv_public', severity='warn', key=NOTICE_KEY,
                             text_key='sec_ntc_aprs_srv_public',
                             text='APRS server is reachable from public networks (read only, server password)')
            self._notice_id = int(nid or 0)
            return
        if not self._notice_id:
            return
        sec = self._sec()
        admin = getattr(sec, 'admin', None) if sec is not None else None
        if admin is not None and hasattr(admin, 'notice_state'):
            try:
                admin.notice_state([self._notice_id], 'done', who='aprs_srv')
            except Exception as ex:     # noqa: BLE001 - only the notice state, the server is closed anyway
                log_throttled(logger, logging.WARNING, ('aprs_srv_notice', type(ex).__name__),
                              f'APRS server security: notice: {ex}')
        self._notice_id = 0
