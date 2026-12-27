"""
Test helpers for the planned POP3 server of the PoPT BBS (spec pop3_spec 621689c74, DEV-Testwache R57).

Written from the spec only (no DEV-BBS code existed). Three parts:

1. Spec constants and pure helpers (dot-stuffing, CRLF octet count, header unfolding, control character rule,
   local address table of item 38). Self-tested in tests/test_proto_pop3_helpers.py, they run without the server.
2. Fakes with the REAL API names: FakeSecurity (doc/specs/security_api.txt, core/security/api.py; the call brake
   maps pop3/nntp/smtp to the group 'mail' like the login guard of 6.13 point 4, SECURITY>BBS-55), FakeUserDB
   (get_entry(call, add_new=False) with mail_access / mail_pw / blocked), FakeClock, FakeTimer, LogCapture, and the
   BBS DB: the real sql_db.SQL_Database on in-memory SQLite (tests/db_fixtures) so bbs_trash_apply,
   bbs_get_pn_msg_Tab_by_call, untrash are the real ones.
3. THE ADAPTER (section "ADAPTER" below): the only place that knows constructor and method signatures the spec does
   not fix. TODO DEV-BBS: bind to the real signature when DEV-BBS builds it - only this section changes.

Rules of the project: Python 3.8, calls MD<n>xxx only, ports 10093+n only, IPs 127.0.0.1 / RFC 5737, no data/.
"""
import cli  # noqa: F401  (import order of the PoPT packages: before cfg / UserDB / sql_db)
import contextlib
import importlib
import importlib.util
import ipaddress
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from types import SimpleNamespace

# ---------------------------------------------------------------------------------------------------------------
# planned modules (spec header "Code (planned)")
SESSION_MOD = 'bbs.mail_server.pop3_session'      # Pop3Session, state machine without sockets
SERVER_MOD = 'bbs.mail_server.pop3_server'        # Pop3Server, socket and session
MAILDROP_MOD = 'bbs.mail_server.maildrop'         # Maildrop, PN mailbox -> RFC 5322 text
AUTH_MOD = 'bbs.mail_server.mail_auth'            # mail password (PBKDF2, verify_password)
SECURITY_MOD = 'bbs.mail_server.mail_security'    # calls only the names of Security API 1 (6)
FACADE_MOD = 'bbs.bbs_ui_port_mailsrv'            # facade bbs.mailsrv_* (9, 6.9)
SKIP_TEXT = 'POP3 server not built (R57)'


def module_built(name: str) -> bool:
    """ importlib.util.find_spec(name) is not None - but safe: for a dotted name find_spec imports the parent
        package and RAISES ModuleNotFoundError while bbs.mail_server does not exist (checked on Py 3.13), which
        would turn every skip into an import error of the test module. """
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


SESSION_BUILT = module_built(SESSION_MOD) and module_built(MAILDROP_MOD)
SERVER_BUILT = SESSION_BUILT and module_built(SERVER_MOD)
SECURITY_BUILT = SESSION_BUILT and module_built(SECURITY_MOD)
FACADE_BUILT = SERVER_BUILT and module_built(FACADE_MOD)

# ---------------------------------------------------------------------------------------------------------------
# 1. spec constants
CRLF = b'\r\n'
GREETING = b'+OK PoPT POP3 ready'                                 # 3.1
LOGIN_FAILED = b'-ERR [AUTH] login failed'                        # 3.2.3
USE_STLS = b'-ERR [AUTH] use STLS first'                          # 3.1
IN_USE = b'-ERR [IN-USE] mailbox in use'                          # 3.6
LINE_TOO_LONG = b'-ERR [SYS/PERM] line too long'                  # 2.2
UNKNOWN_CMD = b'-ERR unknown command'                             # 3.4
NO_LONGER = b'-ERR [SYS/TEMP] message no longer available'        # 3.6
NOT_AVAILABLE = b'-ERR [SYS/TEMP] mailbox not available'          # 5
TOO_MANY = b'-ERR [SYS/TEMP] too many connections'                # 5
SHUTTING_DOWN = b'-ERR [SYS/TEMP] server shutting down'           # 5
REVOKED = b'-ERR [AUTH] access revoked'                           # 6.16
QUIT_DB_FAIL = b'-ERR [SYS/TEMP] not all mails could be removed'  # 3.5
SYS_TEMP = b'-ERR [SYS/TEMP]'                                     # 5 (prefix)
ATTACH_TOO_LARGE = '[attachment too large, read it in the BBS]'   # 5
MAILPW_HINT_KEY = 'box_mailpw_not_here'                           # 6.9
MAILPW_HINT_DE = 'Mail-Passwort nur über Konsole/GUI oder Telnet mit TLS, oder beim Sysop'

CAPA_ALWAYS = (b'UIDL', b'TOP', b'RESP-CODES', b'AUTH-RESP-CODE', b'PIPELINING', b'IMPLEMENTATION PoPT',
               b'EXPIRE NEVER', b'LOGIN-DELAY 0')                 # 3.1 (USER / STLS conditional)

MAX_LINE = 255              # bytes incl. CRLF (2.2)
LONG_LINES_END = 3          # three long lines in a row end the session (2.2)
ERRORS_END = 5              # 5 errors in a row (3.4)
LOGIN_ATTEMPTS = 3          # per session (3.2.5, 5)
PASS_DELAY = 1.0            # s, every PASS answer (3.2.3)
WRAP = 79                   # format=flowed (2.3)
MAX_MSGS = 500              # default max_msgs (3.3)
TOP_MAX_K = 10000           # 3.4
PIPELINE_AHEAD = 16         # 3.4
UIDL_MAX = 70               # longer BID -> M<MSGID> (3.3)
SUBJECT_MAX, ADDR_MAX, PATH_MAX = 200, 120, 998                   # 2.3
FILENAME_MAX = 100          # 2.3
MAILPW_MIN, MAILPW_MAX = 8, 64                                    # 6.9
SERVICE = 'pop3'
GROUP = 'mail'
PORT_ID = -1
MAIL_SERVICES = ('pop3', 'nntp', 'smtp')
LOGIN_FAIL_REASONS = ('password', 'no_access', 'no_password', 'unknown')    # 6.3
MIME_BY_EXT = {'.txt': 'text/plain', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
               '.gif': 'image/gif', '.pdf': 'application/pdf', '.zip': 'application/zip'}   # 2.3
OCTET = 'application/octet-stream'
HINT_CHECKS = ('mail_plain', 'mail_open', 'mail_key_mode', 'mail_no_rule')                  # 6.6

# item 38 (273 S2), 10.0.0.1 replaced by RFC 5737 addresses (project rule): (address, local?)
LOCAL_FORMS = (
    ('127.0.0.1', True),
    ('127.5.6.7', True),
    ('::1', True),
    ('::ffff:127.0.0.1', True),
    ('192.0.2.1', False),
    ('::ffff:192.0.2.1', False),
    ('198.51.100.20', False),
    ('2001:db8::1', False),
)

# test addresses / calls / ports
LOCAL_IP = '127.0.0.1'
FOREIGN_IP = '192.0.2.1'
FOREIGN_IP2 = '198.51.100.7'
USER = 'MD1XYZ'
USER2 = 'MD2ABC'
USER_PW = 'geheim-beispiel'
USER2_PW = 'zweites-passwort'
OWN_CALL = 'MD1BOX'
OWN_BBS = 'MD1BOX.#NRW.DEU.EU'
SENDER_BBS = 'MD2BBS.#NRW.DEU.EU'
# Test ports (KOORDINATION>TESTWACHE-70, BBS-135): no fixed ports - a parallel run in another slot of the same test
# machine held 10100 (bind_failed). Every server test takes a free port of its own from PORT_POOL (10093+n only,
# never port 0, never other ranges) with free_port() / start_server_free(); a port is handed out once per process.
PORT_POOL = tuple(range(10800, 10864))      # 10093+707 .. 10093+770, used by no other test
_ports_given = set()
_ports_lock = threading.Lock()


def port_free(port: int, ip: str = '127.0.0.1') -> bool:
    """ bind probe (without SO_REUSEADDR: a port in TIME_WAIT counts as taken too) """
    import socket
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((ip, int(port)))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def free_port(ip: str = '127.0.0.1') -> int:
    """ a free port of PORT_POOL not handed out before in this process; the start point is spread by the process
        id so parallel slots try different ports first; a taken port: the next one """
    n = len(PORT_POOL)
    start = (os.getpid() * 7) % n
    with _ports_lock:
        for _round in range(2):
            for i in range(n):
                port = PORT_POOL[(start + i) % n]
                if port not in _ports_given and port_free(port, ip):
                    _ports_given.add(port)
                    return port
            _ports_given.clear()        # all handed out once: the ones closed again may be taken again
    raise AssertionError(f'no free test port in {PORT_POOL[0]}-{PORT_POOL[-1]}')


def start_server_free(world, tries: int = 8, **cfg):
    """ make_server + start on a free port; bind_failed (another slot was faster between probe and bind): the
        next port. -> (server, port) """
    reason = ''
    for _ in range(tries):
        port = free_port()
        srv = make_server(world, port=port, **cfg)
        running, reason = srv.apply()
        if running:
            return srv, port
        if 'bind' not in str(reason):
            break
    raise AssertionError(f'POP3 server did not start: {reason}')


def pop3_cfg(**over) -> dict:
    """ cfg of section 9 with test values (port 10093+n). """
    cfg = {'on': True, 'bind': '127.0.0.1', 'port': PORT_POOL[0], 'tls_cert': '', 'tls_key': '',
           'allow_plain': False, 'dele_mode': 'trash', 'max_conn': 8, 'max_conn_ip': 3, 'max_msgs': 500,
           'max_size': 2 * 1024 * 1024, 'idle_auth': 60, 'idle_trans': 600}
    cfg.update(over)
    return cfg


# ---------------------------------------------------------------------------------------------------------------
# pure helpers (self-tested)
def dot_stuff(lines) -> bytes:
    """ multi-line body as sent (RFC 1939 3): every line CRLF, a leading '.' doubled, end '.' CRLF """
    out = []
    for line in lines:
        out.append((b'.' + line) if line.startswith(b'.') else line)
    return b''.join(x + CRLF for x in out) + b'.' + CRLF


def dot_unstuff(lines) -> list:
    """ received body lines (without the closing '.') -> original lines """
    return [line[1:] if line.startswith(b'..') else line for line in lines]


def octets(lines) -> int:
    """ RFC 1939 size: bytes of the message with CRLF line ends, before dot-stuffing """
    return sum(len(line) + 2 for line in lines)


def to_crlf(data: bytes) -> bytes:
    """ CR, LF, CRLF -> CRLF (the body rule of 2.3) """
    return re.sub(rb'\r\n|\r|\n', CRLF, data)


def split_lines(raw: bytes) -> list:
    """ wire bytes -> lines without CRLF; asserts nothing """
    if not raw:
        return []
    parts = raw.split(CRLF)
    if parts and parts[-1] == b'':
        parts.pop()
    return parts


def all_crlf(raw: bytes) -> bool:
    """ True if every line end in raw is CRLF (no bare CR, no bare LF) """
    return re.search(rb'\r(?!\n)|(?<!\r)\n', raw) is None


def take_multiline(lines):
    """ lines (from a reply) -> (first line, body lines unstuffed, rest after the '.') or raises ValueError """
    if not lines or not lines[0].startswith(b'+OK'):
        raise ValueError(f'no +OK multi-line answer: {lines[:2]!r}')
    try:
        end = lines.index(b'.', 1)
    except ValueError:
        raise ValueError('multi-line answer without the closing dot')
    return lines[0], dot_unstuff(lines[1:end]), lines[end + 1:]


def split_message(lines):
    """ message lines -> (headers [(name, value)] unfolded, body lines). Header end: first empty line. """
    headers, body, i = [], [], 0
    while i < len(lines) and lines[i] != b'':
        line = lines[i]
        if line[:1] in (b' ', b'\t') and headers:
            name, value = headers[-1]
            headers[-1] = (name, value + b' ' + line.strip())
        else:
            name, _sep, value = line.partition(b':')
            headers.append((name.decode('ascii', 'replace'), value.strip()))
        i += 1
    body = lines[i + 1:]
    return headers, body


def header_values(headers, name: str) -> list:
    return [v for n, v in headers if n.lower() == name.lower()]


def strip_ctl(text: str) -> str:
    """ the header value rule of 2.3 (M5): TAB -> space, every other char < 0x20 and 0x7F removed """
    text = text.replace('\t', ' ')
    return ''.join(c for c in text if not (ord(c) < 0x20 or ord(c) == 0x7F))


def unflow(lines, delsp=False) -> list:
    """ RFC 3676: a line ending in SP (not the signature '-- ') is joined with the next """
    out, cur = [], None
    for line in lines:
        soft = line.endswith(b' ') and line != b'-- '
        part = line[:-1] if (soft and delsp) else line
        cur = part if cur is None else cur + part
        if not soft:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def ref_is_local(ip: str) -> bool:
    """ ONLY to check the table LOCAL_FORMS against the stdlib - not a model of the server """
    addr = ipaddress.ip_address(ip)
    mapped = getattr(addr, 'ipv4_mapped', None)
    if mapped is not None:
        addr = mapped
    return addr.is_loopback


def expected_uidl(bid: str, msgid: int) -> str:
    """ 3.3: UIDL = BID; longer than 70 -> M<MSGID> """
    return bid if len(bid) <= UIDL_MAX else f'M{msgid}'


def expected_mime(filename: str) -> str:
    """ 2.3: type only from the fixed list by the extension """
    return MIME_BY_EXT.get(os.path.splitext(filename.lower())[1], OCTET)


def secrets_in(text: str, secrets) -> list:
    return [s for s in secrets if s and s in text]


# ---------------------------------------------------------------------------------------------------------------
# 2. fakes
class FakeClock:
    """ time source: clock() -> float; advance(s) """
    def __init__(self, start=1798189200.0):         # 2026-12-25 09:00 UTC
        self.now = float(start)

    def __call__(self):
        return self.now

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class _Timer:
    def __init__(self, due, fnc, args):
        self.due, self.fnc, self.args, self.cancelled = due, fnc, args, False

    def cancel(self):
        self.cancelled = True


class FakeTimer:
    """ the timer of the server loop: call_later(delay, fnc, *args) -> handle with cancel(); run by advance() """
    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.pending = []
        self.sleep_calls = 0

    def call_later(self, delay, fnc, *args):
        t = _Timer(self.clock() + float(delay), fnc, args)
        self.pending.append(t)
        return t

    def run_due(self) -> int:
        ran = 0
        while True:
            due = [t for t in self.pending if not t.cancelled and t.due <= self.clock() + 1e-9]
            if not due:
                break
            t = min(due, key=lambda x: x.due)
            self.pending.remove(t)
            t.fnc(*t.args)
            ran += 1
        self.pending = [t for t in self.pending if not t.cancelled]
        return ran

    def advance(self, seconds, step=0.05):
        """ advance the clock in small steps and run the timers that are due """
        left = float(seconds)
        while left > 1e-9:
            d = min(step, left)
            self.clock.advance(d)
            left -= d
            self.run_due()


class StubDown(RuntimeError):
    """ raised by a stub that is switched to fail (fail-closed tests, 6.12) """


class FakeSecurity:
    """ Security API 1 (core/security/api.py) with the real names and signatures; records every call.

        Call brake: the real core.security.login_guard.LoginGuard, keyed like the login guard of 6.13 point 4:
        pop3 / nntp / smtp count under the group 'mail' (report('pop3', ..., call=X) raises login_wait('mail', X)).
        A report under 'mail' itself is recorded (tests forbid it) and would count a second time, as the real
        engine would. Per address: IPLoginGuard per service. Protection list: never waits, never counted. """
    MAIL_GROUP_OF = {'pop3': 'mail', 'nntp': 'mail', 'smtp': 'mail'}

    def __init__(self, clock=None, active=True, free_call=None, free_ip=None):
        from core.security.login_guard import FREE, IP_FREE, IPLoginGuard, LoginGuard
        self.clock = clock or FakeClock()
        self.active = bool(active)
        self.calls = []                 # (name, args, kwargs)
        self.reports = []               # dict(service, ip, kind, port_id, **detail)
        self.audits = []                # dict(service, action, call, ip, **detail)
        self.counts = []
        self.notices = []
        self.services = {}              # (service, port_id) -> {'proto', 'local'}
        self.service_log = []           # ('register'|'unregister', service, port_id, local)
        self.checks = {}                # name -> fnc
        self.banned = set()
        self.protect = set()
        self.whitelists = {}            # service -> set of addresses (None/absent = off)
        self.rule_modes = {('login_fail', 'pop3'): 'ban'}
        self.raise_on = set()           # method names that raise StubDown
        self.check_data_result = None   # None: detect; True/False: fixed answer
        # the real guards and their real defaults; a test lowers .free when it wants a wait early
        self.logins = LoginGuard(free=FREE if free_call is None else free_call, clock=self.clock)
        self.ip_logins = IPLoginGuard(free=IP_FREE if free_ip is None else free_ip, clock=self.clock)
        self.fixed_wait = {}            # (service, call) -> s, beside the guard
        self.fixed_wait_ip = {}         # (service, ip) -> s

    # -- helpers for tests
    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if name in self.raise_on:
            raise StubDown(f'{name} down (test stub)')

    def names_called(self) -> list:
        return [c[0] for c in self.calls]

    def calls_of(self, name) -> list:
        return [c for c in self.calls if c[0] == name]

    def reports_of(self, kind=None, service=None) -> list:
        return [r for r in self.reports
                if (kind is None or r['kind'] == kind) and (service is None or r['service'] == service)]

    def ban(self, ip):
        self.banned.add(str(ip))

    def _norm(self, ip):
        ip = str(ip or '')
        if ip.lower().startswith('::ffff:') and '.' in ip:
            return ip[7:]
        return ip

    # -- service side
    def register_service(self, service, proto='', port_id=-1, local=None, state=''):
        # state: only the outgoing client's state (engine CLIENT_STATES, PRIO 107 MQTT); a listener has none
        self._rec('register_service', service, proto=proto, port_id=port_id, local=local, state=state)
        self.services[(str(service), int(port_id))] = {'proto': proto, 'local': tuple(local or ())}
        self.service_log.append(('register', service, int(port_id), tuple(local or ())))

    def unregister_service(self, service, port_id=-1):
        self._rec('unregister_service', service, port_id=port_id)
        self.services.pop((str(service), int(port_id)), None)
        self.service_log.append(('unregister', service, int(port_id), ()))

    def allow(self, service, ip) -> bool:
        self._rec('allow', service, ip)
        return self._norm(ip) not in self.banned and self.is_whitelisted(service, ip)

    def allow_tx(self, service, ip) -> bool:
        self._rec('allow_tx', service, ip)
        return self._norm(ip) not in self.banned

    def is_whitelisted(self, service, ip) -> bool:
        wl = self.whitelists.get(service)
        return wl is None or self._norm(ip) in wl

    def is_banned(self, ip) -> bool:
        return self._norm(ip) in self.banned

    def is_protected(self, ip) -> bool:
        return self._norm(ip) in self.protect

    def is_trusted_proxy(self, service, ip) -> bool:
        return False

    def accept(self, service, ip, port_id=-1, **detail) -> bool:
        self._rec('accept', service, ip, port_id=port_id, **detail)
        if self._norm(ip) in self.banned:
            return False
        self.report(service, ip, 'tcp_connect', port_id, **detail)
        if not self.is_whitelisted(service, ip):
            self.report(service, ip, 'not_whitelisted', port_id, **detail)
            return False
        return True

    PROBES = (re.compile(rb'^[A-Z]{3,7} \S+ HTTP/\d\.\d'), re.compile(rb'^\x16\x03[\x00-\x04]'),
              re.compile(rb'^SSH-\d\.\d'))

    def check_data(self, service, ip, data, expect='any', port_id=-1, **detail) -> bool:
        self._rec('check_data', service, ip, bytes(data or b''), expect=expect, port_id=port_id, **detail)
        if self.check_data_result is not None:
            return self.check_data_result
        if any(p.search(bytes(data or b'')) for p in self.PROBES):
            self.report(service, ip, 'protocol_probe', port_id, **dict(detail, probe='test'))
            return False        # rule protocol_probe in mode ban (default)
        return True

    def report(self, service, ip, kind, port_id=-1, **detail):
        self._rec('report', service, ip, kind, port_id=port_id, **detail)
        ent = dict(service=service, ip=ip, kind=kind, port_id=port_id)
        ent.update(detail)
        self.reports.append(ent)
        call = detail.get('call')
        group = self.MAIL_GROUP_OF.get(service, service)
        if kind == 'login_fail':
            if call:
                self.logins.fail(group, call)
            if ip and not self.is_protected(ip):
                self.ip_logins.fail(service, self._norm(ip))
        elif kind == 'login_ok':
            if call:
                self.logins.ok(group, call)
            if ip:
                self.ip_logins.ok(service, self._norm(ip))

    def count(self, service, ip, rx=0, tx=0, port_id=-1, packets=1):
        self._rec('count', service, ip, rx=rx, tx=tx, port_id=port_id, packets=packets)
        self.counts.append((service, ip, rx, tx))

    def audit(self, service, action, call='', ip='', **detail):
        self._rec('audit', service, action, call=call, ip=ip, **detail)
        ent = dict(service=service, action=action, call=call, ip=ip)
        ent.update(detail)
        self.audits.append(ent)

    def notice(self, area, kind, text='', text_key='', args=None, severity='warn', ref='', key='') -> int:
        self.notices.append(dict(area=area, kind=kind, text=text, text_key=text_key, severity=severity))
        return len(self.notices)

    def register_check(self, name, fnc):
        self.calls.append(('register_check', (name,), {}))
        self.checks[name] = fnc

    def register_lock_provider(self, *args, **kwargs):
        return None

    def unregister_lock_provider(self, *args, **kwargs):
        return None

    def login_wait(self, service, call) -> float:
        self._rec('login_wait', service, call)
        group = self.MAIL_GROUP_OF.get(service, service)
        return max(self.logins.wait(group, call), float(self.fixed_wait.get((group, str(call).upper()), 0.0)))

    def login_wait_ip(self, service, ip) -> float:
        self._rec('login_wait_ip', service, ip)
        if not ip or self.is_protected(ip):
            return 0.0
        return max(self.ip_logins.wait(service, self._norm(ip)),
                   float(self.fixed_wait_ip.get((service, self._norm(ip)), 0.0)))

    def is_active(self) -> bool:
        return self.active

    def state(self) -> dict:
        return {'level': 'ok' if self.active else 'off'}

    def snapshot(self) -> dict:
        return {}


class FakeUserDB:
    """ UserDB stand-in: get_entry(call, add_new=False) -> entry with mail_access, mail_pw, blocked (7, 6.9) """
    def __init__(self, iterations=None):
        self.db = {}
        self.calls = []
        self.fail = False
        self.iterations = iterations

    def add(self, call, password=None, access=True, blocked=False, iterations=None):
        ent = SimpleNamespace(call=call, mail_access=bool(access), blocked=bool(blocked),
                              mail_pw=hash_mail_pw(password, iterations or self.iterations) if password else '')
        self.db[call] = ent
        return ent

    def get_entry(self, call, add_new=True, with_ssid=False):
        self.calls.append((call, add_new))
        if self.fail:
            raise StubDown('UserDB down (test stub)')
        assert not add_new, 'the POP3 server must never create UserDB entries'
        return self.db.get(str(call).upper().split('-')[0])


def hash_mail_pw(password, iterations=None) -> str:
    """ 6.9: the format of telnet_auth.hash_password (same iterations and salt length unless a test lowers them) """
    from ax25.ax25_ports.telnet import telnet_auth
    if iterations:
        return telnet_auth.hash_password(password, iterations=iterations)
    return telnet_auth.hash_password(password)


class DBProxy:
    """ the real SQL_Database (in-memory SQLite) behind a switch: fail_all / fail_methods raise like a lost DB """
    def __init__(self, real):
        self._real = real
        self.fail_all = False
        self.fail_methods = set()

    def __getattr__(self, name):
        attr = getattr(self._real, name)
        if not callable(attr):
            return attr

        def call(*args, **kwargs):
            if self.fail_all or name in self.fail_methods:
                raise StubDown(f'DB down: {name}')
            return attr(*args, **kwargs)
        return call


def make_bbs_db():
    from tests.db_fixtures import make_memory_db
    return DBProxy(make_memory_db(with_data=False))


_PMS_COLS = ('MSGID', 'BID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'size', 'subject', 'header', 'msg',
             'path', 'time', 'rx_time', 'new', 'flag', 'typ')


def add_pn(db, bid, msg=b'Hallo\r', to_call=USER, from_call=USER2, subject=b'Test', typ='P', flag='IN', new=1,
           time_='2026-12-25 09:58:00', header=b'R:261225/0958 @:MD2BBS.#NRW.DEU.EU\r', from_bbs=SENDER_BBS,
           to_bbs=OWN_BBS, msgid=None, path='[]') -> int:
    """ one pms_in_msg row (columns of sql_db/sql_str.py); returns MSGID """
    conn = db._real.db.conn
    vals = [msgid, bid, from_call, from_bbs, to_call, to_bbs, len(msg), subject, header, msg, path, time_, time_,
            new, flag, typ]
    cur = conn.execute('INSERT INTO pms_in_msg (' + ', '.join(_PMS_COLS) + ') VALUES (' +
                       ','.join('?' * len(_PMS_COLS)) + ')', vals)
    conn.commit()
    return cur.lastrowid


def pn_row(db, bid) -> dict:
    conn = db._real.db.conn
    cur = conn.execute('SELECT ' + ', '.join(_PMS_COLS) + ' FROM pms_in_msg WHERE BID=?', (bid,))
    row = cur.fetchone()
    return dict(zip(_PMS_COLS, row)) if row else {}


def trash_log(db) -> list:
    """ pms_hold_log rows as dicts (bid, action, reason, by_call, via); [] while the table does not exist """
    conn = db._real.db.conn
    try:
        rows = conn.execute('SELECT bid, action, reason, by_call, via FROM pms_hold_log ORDER BY id').fetchall()
    except Exception:
        return []
    return [dict(zip(('bid', 'action', 'reason', 'by_call', 'via'), row)) for row in rows]


class LogCapture(logging.Handler):
    """ every record of every logger while active (root plus the PoPT loggers that do not propagate) """
    NAMES = ('', 'PoPT', 'BBS', 'Logbook', 'CmdLog', 'PRP-Admin')

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []
        self._seen = set()
        self._lock2 = threading.Lock()
        self._old = []

    def emit(self, record):
        with self._lock2:
            if id(record) in self._seen:
                return
            self._seen.add(id(record))
            self.records.append(record)

    def texts(self) -> list:
        out = []
        for r in self.records:
            try:
                msg = r.getMessage()
            except Exception:
                msg = str(r.msg)
            out.append(f'{r.levelname} {r.name} {msg} {r.args!r} {r.exc_text or ""}')
        return out

    def __enter__(self):
        for name in self.NAMES:
            lg = logging.getLogger(name)
            self._old.append((lg, lg.level, lg.disabled))
            lg.addHandler(self)
            if lg.level == logging.NOTSET or lg.level > logging.DEBUG:
                lg.setLevel(logging.DEBUG)
            lg.disabled = False
        return self

    def __exit__(self, *exc):
        for lg, level, disabled in self._old:
            lg.removeHandler(self)
            lg.setLevel(level)
            lg.disabled = disabled
        self._old = []
        return False


def make_tls_files(folder: str, key_mode=0o600):
    """ self-signed test certificate made at run time (never in the repo). (cert, key) or None if no tool. """
    cert, key = os.path.join(folder, 'pop3_test.crt'), os.path.join(folder, 'pop3_test.key')
    openssl = shutil.which('openssl')
    if openssl:
        try:
            subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert,
                            '-days', '1', '-subj', '/CN=localhost'], check=True, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return None
    else:
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            from cryptography.x509.oid import NameOID
            import datetime
        except ImportError:
            return None
        pk = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
        now = datetime.datetime.utcnow()
        crt = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(pk.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now)
               .not_valid_after(now + datetime.timedelta(days=1)).sign(pk, hashes.SHA256()))
        with open(key, 'wb') as fh:
            fh.write(pk.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                      serialization.NoEncryption()))
        with open(cert, 'wb') as fh:
            fh.write(crt.public_bytes(serialization.Encoding.PEM))
    os.chmod(key, key_mode)
    return cert, key


def tls_tool_available() -> bool:
    if shutil.which('openssl'):
        return True
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------------------------------------------
# world: everything one test needs
class World:
    """ fake clock + timer, FakeSecurity, FakeUserDB, real BBS DB in memory, cfg; sessions share one context """
    def __init__(self, with_security=True, sec_active=True, real_time=False, iterations=1000, **cfg):
        self.clock = FakeClock()
        self.timer = FakeTimer(self.clock)
        self.real_time = real_time
        self.sec = FakeSecurity(self.clock if not real_time else time.time, active=sec_active)
        self.with_security = with_security
        self.userdb = FakeUserDB(iterations=iterations)
        self.db = make_bbs_db()
        self.cfg = pop3_cfg(**cfg)
        self.own_call = OWN_CALL
        self.own_bbs = OWN_BBS
        self.handles = []
        self._ctx = None
        self.tmp = None

    def tmpdir(self) -> str:
        if self.tmp is None:
            self.tmp = tempfile.mkdtemp(prefix='popt_pop3_')
        return self.tmp

    def close(self):
        for h in list(self.handles):
            with contextlib.suppress(Exception):
                h.lost()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None

    def security(self):
        return self.sec if self.with_security else None

    def context(self):
        """ the shared server state of the sessions (maildrop locks, FailLock, connection counts) """
        if self._ctx is None:
            self._ctx = new_context(self)
        return self._ctx

    def session(self, ip=LOCAL_IP, port=50000, start=True):
        h = SessionHandle(self, ip, port)
        self.handles.append(h)
        if start:
            h.greeting = h.start()
        return h

    def advance(self, seconds):
        """ time passes: timers of the server loop run, every session gets its tick """
        left = float(seconds)
        step = 0.05 if left <= 5 else 0.5      # fine steps for the 1 s PASS delay, coarse for idle timeouts
        while left > 1e-9:
            d = min(step, left)
            self.clock.advance(d)
            left -= d
            self.timer.run_due()
            for h in list(self.handles):
                if not h.closed:
                    session_tick(h)
            self.timer.run_due()


class SessionHandle:
    """ one Pop3Session without a socket: what it sends lands in raw/out, close() sets closed """
    def __init__(self, world, ip, port):
        self.world, self.ip, self.port = world, ip, port
        self.raw = bytearray()          # everything ever sent
        self._pending = bytearray()     # not yet taken by the test
        self.closed = False
        self.tls_requests = 0
        self.tls_active = False
        self.greeting = []
        self.session = new_session(self)

    # callbacks the session uses (bound by the adapter)
    def _send(self, data):
        data = bytes(data)
        self.raw += data
        self._pending += data

    def _close(self, *args, **kwargs):
        self.closed = True

    def _start_tls(self, *args, **kwargs):
        self.tls_requests += 1

    # test side
    def take(self) -> list:
        data = bytes(self._pending)
        cut = data.rfind(CRLF)
        if cut < 0:
            return []
        self._pending = bytearray(data[cut + 2:])
        return split_lines(data[:cut + 2])

    def start(self) -> list:
        session_start(self)
        return self.take()

    def feed(self, data) -> list:
        if isinstance(data, str):
            data = data.encode('utf-8')
        if not self.closed:
            session_feed(self, data)
        return self.take()

    def cmd(self, line) -> list:
        if isinstance(line, str):
            line = line.encode('utf-8')
        return self.feed(line + CRLF)

    def tick(self, seconds) -> list:
        self.world.advance(seconds)
        return self.take()

    def lost(self):
        if not self.closed:
            session_lost(self)
            self.closed = True

    def tls_done(self) -> list:
        self.tls_active = True
        session_tls_ready(self)
        return self.take()

    @property
    def state(self) -> str:
        return session_state(self)


# login helpers (spec procedure, no model of the server)
def user_pass(h, call=USER, password=USER_PW) -> list:
    """ USER + PASS + the fixed 1 s delay -> the answer lines of PASS """
    h.cmd('USER ' + call)
    first = h.cmd('PASS ' + password)
    return first + h.tick(PASS_DELAY + 0.05)


def logged_in(world, ip=LOCAL_IP, call=USER, password=USER_PW):
    h = world.session(ip=ip)
    reply = user_pass(h, call, password)
    if not reply or not reply[-1].startswith(b'+OK'):
        raise AssertionError(f'login failed: {reply!r}')
    return h


def multi(h, line):
    """ a multi-line command -> (first line, unstuffed body lines) """
    first, body, _rest = take_multiline(h.cmd(line))
    return first, body


def retr(h, n):
    first, body = multi(h, f'RETR {n}')
    return first, body


# ===============================================================================================================
# 3. ADAPTER - bound by DEV-BBS to the code of R57 (KOORDINATION>BBS-128). Only this section is DEV-BBS's.
#    bbs.mail_server: pop3_conn.Pop3Conn (bytes, timers, limits) around pop3_session.Pop3Session (commands);
#    manager.make_context (what the sessions of one server share), manager.MailServers (start/stop/apply,
#    hints, mail password and access through UserDB/mail_access.py), the facade bbs/bbs_ui_port_mailsrv.py.
# ===============================================================================================================
CONN_MOD = 'bbs.mail_server.pop3_conn'
MANAGER_MOD = 'bbs.mail_server.manager'
_STATES = {'auth': 'AUTHORIZATION', 'trans': 'TRANSACTION', 'update': 'UPDATE', 'closed': 'CLOSED'}


def _mod(name):
    return importlib.import_module(name)


def _clock_of(world):
    return time.time if world.real_time else world.clock


def _mail_security(world):
    """ the binding of the server to the security system; world.security() is None without a security object """
    MailSecurity = _mod(SECURITY_MOD).MailSecurity
    return MailSecurity('pop3', clock=_clock_of(world), get_security=world.security)


def new_context(world):
    """ the shared state of the sessions of one server: maildrop locks (3.6), own FailLock (6.12, in the
        MailSecurity), TLS context, the open connections (revocation 6.16); the cfg dict is read live """
    make_context = _mod(MANAGER_MOD).make_context
    return make_context(world.cfg, world.db, lambda: world.userdb, _mail_security(world), world.own_call,
                        world.own_bbs, clock=_clock_of(world))


def new_session(h):
    """ one Pop3Conn without a socket: sends through h._send, closes through h._close, asks for the handshake
        through h._start_tls; the 1 s PASS delay is a timer of the world (call_later), never a sleep """
    Pop3Conn = _mod(CONN_MOD).Pop3Conn
    w = h.world
    return Pop3Conn(w.context(), h.ip, h.port, send=h._send, close=h._close, start_tls=h._start_tls,
                    call_later=w.timer.call_later, clock=w.clock)


def session_start(h):
    h.session.start()


def session_feed(h, data: bytes):
    h.session.feed(data)


def session_tick(h):
    h.session.tick(h.world.clock())


def session_lost(h):
    h.session.connection_lost()


def session_tls_ready(h):
    h.session.tls_ready()


def session_state(h) -> str:
    """ 'AUTHORIZATION' | 'TRANSACTION' | 'UPDATE' | 'CLOSED' (4) """
    if h.closed:
        return 'CLOSED'
    return _STATES.get(h.session.state, str(h.session.state).upper())


def tls_usable(world) -> bool:
    return bool(world.context().tls_usable())


def patch_verify(stack, wraps=None, side_effect=None):
    """ the verify_password the login really calls: mail_auth imports it by name (the session has none) """
    from unittest import mock
    auth = _mod(AUTH_MOD)
    real = getattr(auth, 'verify_password')
    m = mock.MagicMock(wraps=wraps or real, side_effect=side_effect)
    stack.enter_context(mock.patch.object(auth, 'verify_password', m))
    sess_mod = _mod(SESSION_MOD)
    if hasattr(sess_mod, 'verify_password'):
        stack.enter_context(mock.patch.object(sess_mod, 'verify_password', m))
    return m


def revoke(world, call, what='mail_access'):
    """ 6.16: the UserDB entry changes, then the revocation hook (UserDB.mail_access.on_revoked calls the
        manager, the manager its servers, a server its connections: here the context of the world) """
    ent = world.userdb.db[call]
    if what == 'mail_access':
        ent.mail_access = False
    elif what == 'mail_pw_change':
        ent.mail_pw = hash_mail_pw('ganz-neues-pw', 1000)
    else:
        ent.mail_pw = ''
    world.context().revoke(call)


class _WorldCfgStore:
    """ the config store of the manager: {'pop3': world.cfg} (the world's cfg is the POP3 part of section 9) """
    def __init__(self, world):
        self.world = world
        self.saves = 0

    def get_CFG_mail_srv(self):
        return {'pop3': dict(self.world.cfg)}

    def set_CFG_mail_srv(self, data):
        self.world.cfg.update(dict(data.get('pop3') or {}))

    def request_save(self):
        self.saves += 1


class _SysopUserDB:
    """ the sysop's way to the UserDB (UserDB/mail_access.py): FakeUserDB stands for the UserDB of an existing
        user - the facade sets only entries that exist (the manager looks first), the UserDB saves a revocation """
    def __init__(self, fake):
        self._fake = fake

    def get_entry(self, call, add_new=False, **_kw):
        return self._fake.get_entry(call, add_new=False)

    def save_data(self):
        return None


def _world_manager(world):
    """ the MailServers of the world (one per world): cfg from the world, its DB, UserDB and security """
    mgr = getattr(world, '_mail_manager', None)
    if mgr is None:
        MailServers = _mod(MANAGER_MOD).MailServers
        mgr = MailServers(cfg_store=_WorldCfgStore(world), get_user_db=lambda: world.userdb, db=world.db,
                          own=(world.own_call, world.own_bbs), get_security=world.security,
                          clock=_clock_of(world), revocations=False)
        world._mail_manager = mgr
    return mgr


@contextlib.contextmanager
def _sysop_way(world, mgr):
    """ the UserDB audits through core.security.get_security(): here the world's security """
    from unittest import mock
    old = mgr._get_user_db
    mgr._get_user_db = lambda: _SysopUserDB(world.userdb)
    try:
        with mock.patch('core.security.get_security', return_value=world.sec):
            yield
    finally:
        mgr._get_user_db = old


def setup_hints(world) -> list:
    """ 6.6: the hints of the check the manager registers as sec.register_check('mail_servers', fnc) """
    _world_manager(world)
    fnc = world.sec.checks.get('mail_servers')
    if fnc is None:
        raise AssertionError("no sec.register_check('mail_servers', fnc) (6.6)")
    return list(fnc() or [])


def _engine(world):
    """ the config of the security engine as the check reads it (SecurityAPI.engine: cfg['whitelist'], rules) """
    eng = getattr(world.sec, 'engine', None)
    if eng is None:
        eng = SimpleNamespace(cfg={'whitelist': {}}, rules={})
        world.sec.engine = eng
    return eng


class _Rule:
    def __init__(self, modes):
        self.modes = modes
        self.mode = 'ban'

    def at(self, service):
        return SimpleNamespace(mode=self.modes.get(service, self.mode))


def set_whitelist(world, service, addresses):
    """ switch the admin whitelist of a service on (6.4): the engine's cfg and FakeSecurity's own check """
    world.sec.whitelists[service] = set(addresses)
    _engine(world).cfg['whitelist'][service] = {'enabled': True, 'list': list(addresses)}


def set_rule_off(world, rule, service):
    """ mail_no_rule reads the rule mode of the engine (rules[rule].at(service).mode) """
    world.sec.rule_modes[(rule, service)] = 'off'
    rules = _engine(world).rules
    rules.setdefault(rule, _Rule({})).modes[service] = 'off'


# -- server with a real socket (integration 45-49, security 26/27): the manager of the world runs it
def make_server(world, **cfg):
    world.cfg.update(cfg)
    return _world_manager(world)


def server_start(srv):
    running, reason = srv.apply()
    if not running:
        raise AssertionError(f'POP3 server did not start: {reason}')


def server_stop(srv):
    """ on -> off: sessions get -ERR [SYS/TEMP], listener closed (9) """
    srv.stop()


def server_shutdown(srv):
    """ PoPT shutdown (the BBS closes the manager before the DB): -ERR [SYS/TEMP] server shutting down """
    srv.stop()


def server_apply(srv, **changes):
    """ config change at runtime (9): saved, then apply - port/bind: the old listener drains, a new one starts """
    srv.cfg_store.world.cfg.update(changes)
    srv.apply()


# -- facade / console (6.8, 6.9, 6.16)
def facade_call(world, cmd, **args):
    """ a facade command of bbs/bbs_ui_port_mailsrv.py as the local GUI runs it (checked arguments), with the
        world's manager; bbs.mailsrv_apply takes changes={...} here (the facade: cfg={'pop3': {...}}). Returns a
        dict: the result of mailsrv_apply, else {'ok': result == '', 'result': text key} """
    from core.ui_port import COMMANDS, QUERIES
    _mod(FACADE_MOD)
    mgr = _world_manager(world)
    core = SimpleNamespace(get_bbs=lambda: SimpleNamespace(mail_servers=lambda: mgr))
    if 'changes' in args:
        args = {'cfg': {'pop3': dict(args.pop('changes'))}}
    entry = COMMANDS.get(cmd) or QUERIES[cmd]
    checked = entry.check_args(dict(args))
    try:
        with _sysop_way(world, mgr):
            res = entry.fnc(core, **checked)
    finally:
        if cmd == 'bbs.mailsrv_apply':
            mgr.stop()                  # no BBS keeps the listener of the world
    return res if isinstance(res, dict) else {'ok': res == '', 'result': res}


_MAILPW_PORTS = {'radio': 'PORT', 'axip': 'AXIP', 'netrom': 'NETROM', 'telnet': 'TELNET', 'telnet_tls': 'TELNET',
                 'console': 'PORT'}


def run_mailpw(world, kind, inputs, logged_in_with_password=True, call=USER):
    """ 6.9, item 40: the BOX command MAILPW on a connection of kind 'radio' | 'axip' | 'netrom' | 'telnet' (no TLS)
        | 'telnet_tls' | 'console'; inputs = the lines typed after MAILPW. Returns what the user sees (German).
        The way comes from the connection (port kind, telnet_tls), never from what the user types. 'console':
        the BOX has no console connection (the sysop at the device uses the GUI and the facade), so the dialog
        runs with the way 'local' - the protected way of the local console (mail_auth.PROTECTED_KINDS). """
    from unittest import mock
    try:
        cli_fake = importlib.import_module('cli_fake')
    except ImportError:
        cli_fake = importlib.import_module('tests.cli_fake')
    c, _sent = cli_fake.make_cli('BOX', allowed=cli_fake.allowed_full('BOX') + ['MAILPW'], lang=0, call=call)
    mgr = _world_manager(world)
    c._bbs.mail_servers = lambda: mgr
    conn = c._connection
    conn.is_local_link = lambda: False
    conn.own_port.port_kind = _MAILPW_PORTS[kind]
    conn.telnet_tls = kind == 'telnet_tls'
    c._user_login_passed = bool(logged_in_with_password)
    c._parameter = []
    out = []
    with contextlib.ExitStack() as stack:
        stack.enter_context(_sysop_way(world, mgr))
        if kind == 'console':
            stack.enter_context(mock.patch.object(c, '_mailpw_kind', return_value='local'))
        out.append(c._cmd_box_mailpw())
        for line in inputs:
            if c._mailpw_pending is None:
                break
            out.append(c._mailpw_answer((line + '\r').encode('utf-8')))
    return ''.join(str(x or '') for x in out)


# ---------------------------------------------------------------------------------------------------------------
# base case of the session tests
import unittest  # noqa: E402


class WorldCase(unittest.TestCase):
    """ a World with MD1XYZ (mail access, password) and MD2ABC; mails(n) adds PN rows to MD1XYZ """
    world_kw = {}

    def setUp(self):
        self.w = World(**dict(self.world_kw))
        self.w.userdb.add(USER, USER_PW)
        self.w.userdb.add(USER2, USER2_PW)
        self.addCleanup(self.w.close)

    def mails(self, n, to_call=USER, start=4711, **kw) -> list:
        bids = []
        msg = kw.pop('msg', None)
        for i in range(n):
            bid = f'{start + i}_MD2BBS'
            add_pn(self.w.db, bid, msg=msg or f'Mail {i}\r'.encode(), to_call=to_call, **kw)
            bids.append(bid)
        return bids

    def login(self, ip=LOCAL_IP, call=USER, password=USER_PW):
        return logged_in(self.w, ip=ip, call=call, password=password)

    def assertNeverTransaction(self, h, reply):
        self.assertFalse(any(line.startswith(b'+OK') and b'message' in line for line in reply), reply)
        self.assertNotEqual(h.state, 'TRANSACTION')
