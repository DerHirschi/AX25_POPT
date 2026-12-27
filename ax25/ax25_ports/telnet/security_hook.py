"""
Telnet port <-> PoPT security system (DEV-Security, core/security; spec doc/specs/security_api.txt).

Security API 1 (doc/specs/security_api.txt of DEV-Security): accept, check_data, allow,
allow_tx, report (login_fail/login_ok with call=, reason=, attempt=), count.
The security system is optional for the Telnet port: if core.security is not there (other
branch) or not started, a small own protection works instead (FailLock: n failed logins of one
IP in a time window lock that IP for some minutes, memory only). With an active security system
the IP bans, rules, archive and statistics are done there – FailLock then only counts, it never
locks (no double bans). "Active" is sec.is_active() (master switch on), not sec.active: that one is
True even when the system is switched off, which then brakes nothing (SECURITY>TELNET-10 MUSS-1).
IPv6 addresses count per /64 (ip_group), a host usually holds a whole /64 (SOLL-3).

All methods are called from the telnet server thread; nothing blocks, nothing raises.
"""
import inspect
import ipaddress
import logging
import time
from collections import OrderedDict, deque

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

SERVICE = 'telnet'
FAILLOCK_MAX_IPS = 1000

# fallback signatures if core.security.detect is missing (only unambiguous ones)
_FALLBACK_PROBES = (
    ('http', (b'GET ', b'POST ', b'HEAD ', b'PUT ', b'OPTIONS ', b'CONNECT ')),
    ('ssh', (b'SSH-1.', b'SSH-2.0-')),
)


def _load_security():
    try:
        from core.security import get_security
        return get_security
    except ImportError:
        return None


def _load_probe():
    try:
        from core.security.detect import probe
        return probe
    except ImportError:
        return None


def ip_group(ip: str) -> str:
    """ Key of the own FailLock and of the log throttles: IPv6 the /64 prefix (like web/session.py), IPv4 and
    anything unparsable unchanged. """
    ip = str(ip or '')
    if ':' not in ip:
        return ip
    try:
        net = ipaddress.ip_network(ip.split('%')[0] + '/64', strict=False)
    except ValueError:
        return ip
    return str(net)


def takes_detail(fnc) -> bool:
    """ Security API with report detail (587c3df21, SECURITY>CORE-107): accept / check_data take **detail (via).
    False for an older engine or anything unreadable - then the hook rebuilds the steps with via itself. """
    try:
        params = inspect.signature(fnc).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.kind is p.VAR_KEYWORD or p.name == 'via' for p in params)


def fallback_probe(data: bytes, expect: str = 'text') -> str:
    data = bytes(data[:64])
    if len(data) >= 3 and data[0] == 0x16 and data[1] == 0x03 and data[2] <= 0x04:
        return 'tls'
    # only a complete, case-sensitive protocol line (same rule as core.security.detect):
    # "connect DB0XYZ" or "Get ..." typed by a user is no probe
    line = data.split(b'\n', 1)[0].rstrip(b'\r')
    for name, prefixes in _FALLBACK_PROBES:
        if any(line.startswith(prefix) for prefix in prefixes):
            if name != 'http' or b' HTTP/' in line:
                return name
    return ''


class FailLock:
    """ Own protection without security system: failed logins per IP in a sliding window. """

    def __init__(self, count: int, window: float, lock_time: float, clock=time.time):
        self.count = int(count)
        self.window = float(window)
        self.lock_time = float(lock_time)
        self._clock = clock
        self._fails = OrderedDict()      # ip -> deque of times (LRU, bounded)
        self._locked = {}                # ip -> until

    def configure(self, count: int, window: float, lock_time: float):
        self.count, self.window, self.lock_time = int(count), float(window), float(lock_time)

    def is_locked(self, ip: str) -> bool:
        until = self._locked.get(ip)
        if until is None:
            return False
        if self._clock() >= until:
            del self._locked[ip]
            return False
        return True

    def fail(self, ip: str, lock: bool = True) -> bool:
        """ Count a failed login; True if the IP is locked now. """
        now = self._clock()
        times = self._fails.pop(ip, None) or deque(maxlen=max(1, self.count))
        times.append(now)
        self._fails[ip] = times
        while len(self._fails) > FAILLOCK_MAX_IPS:
            self._fails.popitem(last=False)
        recent = [t for t in times if now - t <= self.window]
        if lock and len(recent) >= self.count:
            self._locked[ip] = now + self.lock_time
            times.clear()
            if len(self._locked) > FAILLOCK_MAX_IPS:
                for old in sorted(self._locked, key=self._locked.get)[:len(self._locked) - FAILLOCK_MAX_IPS]:
                    del self._locked[old]
            return True
        return False

    def ok(self, ip: str):
        self._fails.pop(ip, None)

    def locked_ips(self) -> dict:
        now = self._clock()
        return {ip: until for ip, until in self._locked.items() if until > now}


LOCAL_BRAKE_SEC = 600.0    # a failed login wait check: own FailLock locks this long (even with security system)
CALL_FAILED = object()      # _call(..., fail=CALL_FAILED): tells "the security system raised" apart from None


class TelnetSecurity:
    def __init__(self, port_id: int, cfg: dict, clock=time.time, get_security=None, probe=None):
        self.port_id = int(port_id)
        self._get_security = get_security if get_security is not None else _load_security()
        self._probe = probe if probe is not None else (_load_probe() or fallback_probe)
        self.faillock = FailLock(cfg.get('fail_lock_count', 5), cfg.get('fail_lock_window', 600),
                                 cfg.get('fail_lock_time', 600), clock)
        self._clock = clock
        self._local_brake_until = 0.0     # login_wait failed: own FailLock locks until then (B-0318)

    def _sec(self):
        if self._get_security is None:
            return None
        try:
            sec = self._get_security()
        except Exception as ex:
            # B-0318 rule 1, own local lock: without a readable security system the port works as if there were
            # none - admit/rx/tx ask the own FailLock, and login_fail locks locally (external is False then).
            # Unlike a raising accept/allow/allow_tx (T1: refused), the IP bans of the security system do not apply
            # here. Accepted by DEV-Security (SECURITY>TELNET-4): get_security only raises on a broken import, that
            # is the documented state "no security system", and it is logged as ERROR.
            log_throttled(logger, logging.ERROR, ('telnet_sec_get', type(ex).__name__),
                          f'Telnet security: security system not available, own FailLock in use: {ex}')
            return None
        return sec if getattr(sec, 'active', True) else None

    @property
    def external(self) -> bool:
        """ True if the PoPT security system is running (reports go there; it may be switched off). """
        return self._sec() is not None

    @staticmethod
    def _switched_on(sec) -> bool:
        """ Does the security system brake logins? Only with is_active() True (master switch on). Missing or
        raising -> False: then the own FailLock brakes (B-0318: an error never means "no brake"). """
        check = getattr(sec, 'is_active', None)
        if not callable(check):
            return False
        try:
            return check() is True
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('telnet_sec_is_active', type(ex).__name__),
                          f'Telnet security: is_active: {ex}')
            return False

    @property
    def braking(self) -> bool:
        """ True if the security system brakes logins (bans, login waits); else the own FailLock locks. """
        sec = self._sec()
        return sec is not None and self._switched_on(sec)

    def _call(self, name: str, *args, fail=None, **kwargs):
        """ fail: the answer if the security system raises. Checks that let someone in pass fail=False
        (fail closed, like the web server): a broken check must not let a banned IP in. """
        sec = self._sec()
        if sec is None:
            return None
        try:
            return getattr(sec, name)(*args, **kwargs)
        except Exception as ex:
            # throttled: rx_allowed/allow_tx run per packet, a broken security system must not flood the log
            log_throttled(logger, logging.WARNING, ('telnet_sec', name, type(ex).__name__),
                          f'Telnet security: {name}: {ex}')
            return fail

    # ------------------------------------------------------------------ service
    def register(self, local: tuple):
        self._call('register_service', SERVICE, proto='tcp', port_id=self.port_id, local=tuple(local))

    def unregister(self):
        self._call('unregister_service', SERVICE, port_id=self.port_id)

    # ------------------------------------------------------------------ checks
    @staticmethod
    def _via(via: str) -> dict:
        """ PRIO 105 (SERVER_NETROM_IP.md §5a): the mark of a report from the NET/ROM IP listener """
        return {'via': via} if via else {}

    def admit(self, ip: str, via: str = '') -> str:
        """ Right after accept(). '' = ok, else the reason (locked | banned).
        Security API 1: sec.accept() reports tcp_connect / not_whitelisted itself. via (the NET/ROM IP listener,
        PRIO 105): accept(..., via=) carries it into its reports (SECURITY>CORE-107); an older engine whose accept
        takes no detail gets its steps here - allow, tcp_connect, whitelist - each reported with via """
        if self.faillock.is_locked(ip_group(ip)):
            return 'locked'
        sec = self._sec()
        if sec is None:
            return ''
        if via and takes_detail(getattr(sec, 'accept', None)):
            ok = self._call('accept', SERVICE, ip, port_id=self.port_id, via=via, fail=False)
            return 'banned' if ok is False else ''
        if via:
            # older engine: same steps as engine.accept: allow() (enabled, ban, whitelist; fail closed), a ban
            # closes without a report, every other connection reports tcp_connect, a whitelist miss also not_whitelisted
            if self._call('allow', SERVICE, ip, fail=False) is not False:
                self._call('report', SERVICE, ip, 'tcp_connect', port_id=self.port_id, via=via)
                return ''
            if self._call('is_banned', ip, fail=True) is not False:
                return 'banned'
            self._call('report', SERVICE, ip, 'tcp_connect', port_id=self.port_id, via=via)
            self._call('report', SERVICE, ip, 'not_whitelisted', port_id=self.port_id, via=via)
            return 'banned'
        if hasattr(sec, 'accept'):
            ok = self._call('accept', SERVICE, ip, port_id=self.port_id, fail=False)
        else:       # API before 'accept'
            ok = self._call('allow', SERVICE, ip, fail=False)
            if ok is not False:
                self._call('report', SERVICE, ip, 'tcp_connect', port_id=self.port_id)
        return 'banned' if ok is False else ''

    def rx_allowed(self, ip: str) -> bool:
        """ Every receive of a session: False = IP banned or locked by the own FailLock in the meantime (SOLL-2:
        a lock also ends the sessions of that address that are already open). """
        if self.faillock.is_locked(ip_group(ip)):
            return False
        return self._call('allow', SERVICE, ip, fail=False) is not False

    def allow_tx(self, ip: str) -> bool:
        return self._call('allow_tx', SERVICE, ip, fail=False) is not False

    def check_first(self, ip: str, data: bytes, via: str = '') -> str:
        """ First bytes of a session: '' = ok, else the foreign protocol (session must close).
        With the security system it reports protocol_probe itself (rule: ban at once). via (PRIO 105): check_data(...,
        via=) reports with it (SECURITY>CORE-107); over radio every foreign protocol closes, also in the rule modes
        warn/off - the own probe decides that, without a second report. An older engine: own probe and report. """
        sec = self._sec()
        if via and sec is not None and takes_detail(getattr(sec, 'check_data', None)):
            ok = self._call('check_data', SERVICE, ip, bytes(data[:256]), expect='text', port_id=self.port_id,
                            via=via)
            return self._probe_name(data) or ('other' if ok is False else '')
        if via:
            proto = self._probe_name(data)
            if proto and sec is not None:
                self._call('report', SERVICE, ip, 'protocol_probe', port_id=self.port_id, probe=proto, via=via)
            return proto
        if sec is not None and hasattr(sec, 'check_data'):
            # check_data raising -> None -> "no foreign protocol", the session goes on (DEV-Security decision,
            # SECURITY>TELNET-2 a): protocol detection reports, it is no access gate; every receive and send
            # is checked by allow/allow_tx, which fail closed. The error is logged (throttled) in _call.
            ok = self._call('check_data', SERVICE, ip, bytes(data[:256]), expect='text', port_id=self.port_id)
            if ok is not False:
                return ''
            return self._probe_name(data) or 'other'
        proto = self._probe_name(data)
        if proto and sec is not None:
            self._call('report', SERVICE, ip, 'protocol_probe', port_id=self.port_id, probe=proto)
        return proto

    def _probe_name(self, data: bytes) -> str:
        try:
            return self._probe(data, 'text') or ''
        except Exception as ex:
            # open on purpose like check_data (SECURITY>TELNET-2 a): detection reports, it is no access gate
            log_throttled(logger, logging.WARNING, ('telnet_sec_probe', type(ex).__name__),
                          f'Telnet security: probe: {ex}')
            return ''

    def login_wait(self, ip: str, call: str) -> float:
        """ Seconds this login attempt has to wait (SECURITY>TELNET-5 T-a): the security system's wait per call
        (LoginGuard) and per IP, the larger one. 0.0 = check the password now. Without security system 0.0: the
        own FailLock brakes (admit/login_fail). If a wait check raises (B-0318): 0.0 for this attempt, and the
        own FailLock locks from now on for LOCAL_BRAKE_SEC - never "no brake". Asked also while the system is
        switched off: its login brake works in both states (SECURITY>TELNET-11, c076366a); the own FailLock then
        locks as well (MUSS-1, harmless twice). """
        sec = self._sec()
        if sec is None:
            return 0.0
        base = str(call or '').upper().split('-')[0]
        waits = [self._call('login_wait', SERVICE, base, fail=CALL_FAILED)]
        if hasattr(sec, 'login_wait_ip'):
            waits.append(self._call('login_wait_ip', SERVICE, ip, fail=CALL_FAILED))
        return self._max_wait(waits)

    def ip_wait(self, ip: str) -> float:
        """ Seconds a login from this address has to wait, the call left aside (MUSS-2: invalid calls count against
        the address too). Same rules as login_wait. """
        sec = self._sec()
        if sec is None or not hasattr(sec, 'login_wait_ip'):
            return 0.0
        return self._max_wait([self._call('login_wait_ip', SERVICE, ip, fail=CALL_FAILED)])

    def _max_wait(self, waits: list) -> float:
        if any(w is CALL_FAILED for w in waits):
            self._local_brake_until = self._clock() + LOCAL_BRAKE_SEC
            return 0.0
        try:
            return max(0.0, *(float(w or 0.0) for w in waits))
        except (TypeError, ValueError) as ex:
            log_throttled(logger, logging.WARNING, ('telnet_sec_wait_value', type(ex).__name__),
                          f'Telnet security: login wait: bad value: {ex}')
            self._local_brake_until = self._clock() + LOCAL_BRAKE_SEC
            return 0.0

    def _local_brake(self) -> bool:
        return self._clock() < self._local_brake_until

    def call_block_state(self, call: str) -> int:
        """ Call block list of this port: 0 free, 1 ignore, 2 reject. With the security system its
        call_match() (R41 S6: exact base call or a pattern like 'MD2*' / '*-15', timed blocks included; call with
        SSID), else the port's block list in POPT_CFG (exact base calls only, SECURITY>TELNET-17). Any thread. """
        return self._call_match(call)[0]

    def _call_match(self, call: str) -> tuple:
        """ (state, entry); entry = the exact base call or the pattern that blocks, '' if none. """
        full = str(call or '').strip().upper()
        call = full.split('-')[0]
        sec = self._sec()
        if sec is not None and hasattr(sec, 'call_match'):
            # never raises by contract; if it does anyway: None -> 0 "not blocked", same decision as call_state
            # below (SECURITY>TELNET-2 b). Own calls are never hit by a pattern (done by call_match).
            res = self._call('call_match', self.port_id, full)
            try:
                state, entry = res
                return int(state or 0), str(entry or '')
            except (TypeError, ValueError) as ex:
                if res is not None:
                    log_throttled(logger, logging.WARNING, ('telnet_sec_call_match', type(ex).__name__),
                                  f'Telnet security: call_match: bad value: {ex}')
                return 0, ''
        if sec is not None and hasattr(sec, 'call_state'):
            # call_state raising -> None -> 0 "not blocked" on purpose (DEV-Security decision, SECURITY>TELNET-2 b,
            # same as S1 in the security core): 2 for all would refuse every call on a program error, and the
            # call block is no login gate (login has password/FailLock). Logged (throttled) in _call.
            state = int(self._call('call_state', self.port_id, call) or 0)
            return state, (call if state else '')
        try:
            from cfg.popt_config import POPT_CFG
            state = int(POPT_CFG.get_block_list_by_id(self.port_id).get(call, 0) or 0)
            return state, (call if state else '')
        except Exception as ex:
            # open on purpose like call_state (SECURITY>TELNET-2 b): 2 for all would refuse every call on a
            # program error; the call block is no login gate (password/FailLock are)
            log_throttled(logger, logging.WARNING, ('telnet_sec_blocklist', type(ex).__name__),
                          f'Telnet security: block list: {ex}')
            return 0, ''

    # ------------------------------------------------------------------ events
    def call_blocked(self, ip: str, call: str, via: str = ''):
        """ Login of a call on the block list (statistics, like ax25Port 'call_blocked'). A hit of a pattern counts at
        the pattern entry (detail pattern=, R41 S6). """
        detail = {}
        entry = self._call_match(call)[1]
        if '*' in entry or '?' in entry:
            detail['pattern'] = entry
        self._call('report', SERVICE, ip, 'call_blocked', port_id=self.port_id, call=str(call or ''),
                   action='reject', **detail, **self._via(via))

    def login_fail(self, ip: str, call: str, reason: str, attempt: int = 0, via: str = '') -> bool:
        """ True if the own FailLock locked the IP now (only without security system). """
        res = self._call('report', SERVICE, ip, 'login_fail', port_id=self.port_id, call=str(call or ''),
                         reason=str(reason), attempt=int(attempt), fail=CALL_FAILED, **self._via(via))
        # with the security system its rules lock the IP; if the report raised they never see this failure,
        # so the own FailLock locks (B-0318 rule 1: an error never means "no login brake")
        return self.faillock.fail(ip_group(ip), lock=not self.braking or res is CALL_FAILED or self._local_brake())

    def audit_takeover(self, ip: str, call: str):
        """ Sysop audit: a new login of the same call from the same IP took over the old session. """
        self._call('audit', SERVICE, 'session_takeover', call=str(call), ip=ip, port_id=self.port_id)

    def login_ok(self, ip: str, call: str, via: str = ''):
        self._call('report', SERVICE, ip, 'login_ok', port_id=self.port_id, call=str(call), **self._via(via))
        self.faillock.ok(ip_group(ip))

    def count(self, ip: str, rx: int = 0, tx: int = 0):
        if rx or tx:
            self._call('count', SERVICE, ip, rx=rx, tx=tx, port_id=self.port_id)
