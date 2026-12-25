"""
Test helpers for the planned NNTP server of the PoPT BBS (spec doc/protokolle/bbs_nntp.md, R57 98d6915ae,
DEV-Testwache R58, KOORDINATION>TESTWACHE-77).

Written from the spec only (no DEV-BBS code existed). As tests/pop3_spec_fakes.py, three parts:

1. Spec constants and pure helpers (NNTP multi-line answers, overview lines, article split, the own small client
   of item 24). Self-tested in tests/test_proto_nntp_helpers.py, they run without the server.
2. Fakes: the ones of the POP3 harness with the real API names (FakeSecurity with the 'mail' brake group,
   FakeUserDB, FakeClock, FakeTimer, LogCapture, the real BBS DB on in-memory SQLite) plus bulletin rows.
3. THE ADAPTER (section "ADAPTER" below): the only place that knows constructor and method signatures the spec
   does not fix. TODO DEV-BBS: bind to the real code when it is built - only this section changes.

Everything not said in the NNTP spec holds as POP3 (spec header "Pattern"); so do these helpers.
Rules of the project: Python 3.8, calls MD<n>xxx only, ports 10093+n only, IPs 127.0.0.1 / RFC 5737, no data/.
"""
import contextlib
import importlib
import os
import re
import socket
import ssl
import tempfile
import threading
import time
import unittest

from tests import pop3_spec_fakes as P
from tests.pop3_spec_fakes import (  # noqa: F401  (re-exported for the NNTP tests)
    FOREIGN_IP, FOREIGN_IP2, LOCAL_IP, OWN_BBS, OWN_CALL, SENDER_BBS, USER, USER2, USER2_PW, USER_PW, CRLF,
    DBProxy, FakeClock, FakeSecurity, FakeTimer, FakeUserDB, LogCapture, StubDown, hash_mail_pw, make_bbs_db,
    make_tls_files, module_built, split_lines, split_message, header_values, all_crlf, secrets_in,
    tls_tool_available, port_free,
)

# ---------------------------------------------------------------------------------------------------------------
# planned modules (spec header "Code (planned)")
SESSION_MOD = 'bbs.mail_server.nntp_session'     # NntpSession, state machine without sockets
CONN_MOD = 'bbs.mail_server.nntp_conn'           # NntpConn, bytes / timers / limits (like pop3_conn)
NEWSFEED_MOD = 'bbs.mail_server.newsfeed'        # Newsfeed, rubrics -> groups, articles from pms_in_msg
MAILDROP_MOD = 'bbs.mail_server.maildrop'        # the renderer of POP3 (maildrop.render, 2.3)
SKIP_TEXT = 'NNTP server not built (R58)'

SESSION_BUILT = module_built(SESSION_MOD) and module_built(CONN_MOD) and module_built(NEWSFEED_MOD)
SERVER_BUILT = SESSION_BUILT        # the server thread is the one of POP3 (2.1); the adapter starts it

# ---------------------------------------------------------------------------------------------------------------
# 1. spec constants
SERVICE = 'nntp'
GROUP = 'mail'
GREETING = b'201'                   # 3.1: no posting
CODES = dict(
    capa=b'101', date=b'111', help=b'100', ready=b'201', quit=b'205', group=b'211', listgroup=b'211',
    list=b'215', article=b'220', head=b'221', body=b'222', stat=b'223', over=b'224', hdr=b'225', newgroups=b'231',
    pass_ok=b'281', user_ok=b'381', tls_go=b'382',
    temp=b'403', no_group=b'411', no_current_group=b'412', no_number=b'423', no_msgid=b'430', no_post=b'440',
    auth_required=b'480', auth_failed=b'481', out_of_sequence=b'482', encryption_required=b'483',
    unknown=b'500', syntax=b'501', unavailable=b'502', not_in_overview=b'503', too_many=b'400',
)
AUTH_FAILED_LINE = b'481 authentication failed'                     # 3.2: every refusal, same text
OVERVIEW_FMT = [b'Subject:', b'From:', b'Date:', b'Message-ID:', b'References:', b':bytes', b':lines',
                b'Xref:full']                                       # 3.6
BEFORE_LOGIN = ('CAPABILITIES', 'MODE READER', 'DATE', 'HELP')     # 3.1 (STARTTLS, AUTHINFO, QUIT beside)
AFTER_LOGIN_ONLY = ('LIST', 'LIST ACTIVE', 'LIST NEWSGROUPS', 'LIST OVERVIEW.FMT', 'GROUP bbs.amsat',
                    'LISTGROUP bbs.amsat', 'NEXT', 'LAST', 'ARTICLE 1', 'HEAD 1', 'BODY 1', 'STAT 1', 'OVER 1-',
                    'XOVER 1-', 'HDR Subject 1-', 'NEWGROUPS 20261201 000000', 'POST')
MAX_LINE = 512                      # bytes incl. CRLF (2.2)
LONG_LINES_END = 3
ERRORS_END = 5                      # 4 / POP3 3.4
LOGIN_ATTEMPTS = 3
PASS_DELAY = 1.0                    # s
AUTH_MAX_MIN = 300.0                # 3.2: max(5 min, idle_auth)
TLS_WAIT_MAX = 20.0                 # 5
REVOKE_RECHECK = 30.0               # 6.6
GROUPS_MAX = 500                    # 3.3
GROUP_CACHE_S = 60.0                # 3.3
MSGID_MAX = 250                     # 5
WILDMAT_MAX, WILDMAT_STARS, WILDMAT_ITEMS = 64, 8, 8   # 5
RUBRIC_RE = re.compile(r'^[A-Z0-9]{1,8}$')
PREFIX = 'bbs'
DIST = 'WW'

# Test ports: own part of the Testwache pool (POP3 has 10800-10863): 10093+771 .. 10093+802
PORT_POOL = tuple(range(10864, 10896))
_ports_given = set()
_ports_lock = threading.Lock()


def free_port(ip: str = '127.0.0.1') -> int:
    """ a free port of PORT_POOL, handed out once per process (start spread by the process id) """
    n = len(PORT_POOL)
    start = (os.getpid() * 5) % n
    with _ports_lock:
        for _round in range(2):
            for i in range(n):
                port = PORT_POOL[(start + i) % n]
                if port not in _ports_given and port_free(port, ip):
                    _ports_given.add(port)
                    return port
            _ports_given.clear()
    raise AssertionError(f'no free test port in {PORT_POOL[0]}-{PORT_POOL[-1]}')


def nntp_cfg(**over) -> dict:
    """ the nntp block of section 9 with test values """
    cfg = {'on': True, 'bind': '127.0.0.1', 'port': PORT_POOL[0], 'tls_cert': '', 'tls_key': '',
           'allow_plain': False, 'group_prefix': PREFIX, 'hide_rubrics': [],
           'max_conn': 8, 'max_conn_ip': 3, 'max_conn_call': 3, 'max_over': 1000,
           'max_size': 2 * 1024 * 1024, 'render_budget': 32 * 1024 * 1024,
           'idle_auth': 180, 'idle_trans': 600}
    cfg.update(over)
    return cfg


def group_name(rubric: str, prefix: str = PREFIX) -> str:
    return f'{prefix}.{rubric.lower()}'


def message_id(bid: str, own_call: str = OWN_CALL) -> str:
    """ 2.3: <BID@<own BBS call>.popt.invalid> """
    return f'<{bid}@{own_call}.popt.invalid>'


# ---------------------------------------------------------------------------------------------------------------
# pure helpers (self-tested)
def code(line: bytes) -> bytes:
    return bytes(line[:3])


def take_block(lines):
    """ lines of a multi-line answer -> (first line, body lines unstuffed, rest after the '.'); RFC 3977 3.1.1 """
    if not lines:
        raise ValueError('no answer')
    try:
        end = lines.index(b'.', 1)
    except ValueError:
        raise ValueError(f'multi-line answer without the closing dot: {lines[:2]!r}')
    body = [line[1:] if line.startswith(b'..') else line for line in lines[1:end]]
    return lines[0], body, lines[end + 1:]


def over_fields(line: bytes) -> list:
    """ one OVER line -> its TAB separated fields (number first) """
    return line.split(b'\t')


def active_groups(lines) -> dict:
    """ LIST ACTIVE body -> {group: (high, low, status)} """
    out = {}
    for line in lines:
        parts = line.split()
        if len(parts) == 4:
            out[parts[0].decode('ascii', 'replace')] = (int(parts[1]), int(parts[2]), parts[3])
    return out


def capa_words(lines) -> set:
    """ CAPABILITIES body -> {'VERSION', 'READER', 'AUTHINFO USER', 'STARTTLS', ...}: the keyword, for AUTHINFO
    and LIST with their arguments as one item each ('AUTHINFO USER', 'LIST ACTIVE') """
    out = set()
    for line in lines:
        parts = line.decode('ascii', 'replace').split()
        if not parts:
            continue
        out.add(parts[0].upper())
        if parts[0].upper() in ('AUTHINFO', 'LIST', 'OVER'):
            out.update(f'{parts[0].upper()} {arg.upper()}' for arg in parts[1:])
    return out


# ---------------------------------------------------------------------------------------------------------------
# 2. bulletin rows (pms_in_msg, typ 'B', to_call = rubric, to_bbs = distributor)
def add_bulletin(db, bid, rubric='AMSAT', msg=b'Bulletin\r', subject=b'Test', flag='IN', dist=DIST, new=1,
                 from_call=USER2, typ='B', **kw) -> int:
    return P.add_pn(db, bid, msg=msg, to_call=rubric, from_call=from_call, subject=subject, typ=typ, flag=flag,
                    new=new, to_bbs=dist, **kw)


def set_flag(db, bid, flag):
    conn = db._real.db.conn
    conn.execute('UPDATE pms_in_msg SET flag=? WHERE BID=?', (flag, bid))
    conn.commit()


def all_rows(db) -> list:
    conn = db._real.db.conn
    return conn.execute('SELECT ' + ', '.join(P._PMS_COLS) + ' FROM pms_in_msg ORDER BY MSGID').fetchall()


# ---------------------------------------------------------------------------------------------------------------
# world and session handle (as POP3, bound to the NNTP adapter below)
class World(P.World):
    def __init__(self, **kw):
        cfg = kw.pop('cfg', {})
        super().__init__(**kw)
        self.cfg = nntp_cfg(**cfg)

    def tmpdir(self) -> str:
        if self.tmp is None:
            self.tmp = tempfile.mkdtemp(prefix='popt_nntp_')
        return self.tmp

    def context(self):
        if self._ctx is None:
            self._ctx = new_context(self)
        return self._ctx

    def restart(self):
        """ a new server context (PoPT restart), same DB """
        for h in list(self.handles):
            h.lost()
        self.handles = []
        self._ctx = None

    def session(self, ip=LOCAL_IP, port=50000, start=True):
        h = SessionHandle(self, ip, port)
        self.handles.append(h)
        if start:
            h.greeting = h.start()
        return h

    def advance(self, seconds):
        left = float(seconds)
        step = 0.05 if left <= 5 else 0.5
        while left > 1e-9:
            d = min(step, left)
            self.clock.advance(d)
            left -= d
            self.timer.run_due()
            for h in list(self.handles):
                if not h.closed:
                    session_tick(h)
            self.timer.run_due()


class SessionHandle(P.SessionHandle):
    """ one NntpConn without a socket """
    def __init__(self, world, ip, port):     # noqa: super().__init__ would build a Pop3Conn
        self.world, self.ip, self.port = world, ip, port
        self.raw = bytearray()
        self._pending = bytearray()
        self.closed = False
        self.tls_requests = 0
        self.tls_active = False
        self.greeting = []
        self.session = new_session(self)

    def start(self) -> list:
        session_start(self)
        return self.take()

    def feed(self, data) -> list:
        if isinstance(data, str):
            data = data.encode('utf-8')
        if not self.closed:
            session_feed(self, data)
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

    def block(self, line):
        """ a multi-line command -> (first line, body lines) """
        first, body, _rest = take_block(self.cmd(line))
        return first, body


def login(h, call=USER, password=USER_PW) -> list:
    """ AUTHINFO USER + PASS + the fixed 1 s delay -> the answer lines of PASS """
    h.cmd('AUTHINFO USER ' + call)
    first = h.cmd('AUTHINFO PASS ' + password)
    return first + h.tick(PASS_DELAY + 0.05)


def logged_in(world, ip=LOCAL_IP, call=USER, password=USER_PW):
    h = world.session(ip=ip)
    reply = login(h, call, password)
    if not reply or code(reply[-1]) != CODES['pass_ok']:
        raise AssertionError(f'login failed: {reply!r}')
    return h


class WorldCase(unittest.TestCase):
    """ a World with MD1XYZ (mail access, password) and MD2ABC; bulletins(...) adds B rows """
    world_kw = {}

    def setUp(self):
        self.w = World(**dict(self.world_kw))
        self.w.userdb.add(USER, USER_PW)
        self.w.userdb.add(USER2, USER2_PW)
        self.addCleanup(self.w.close)

    def bulletins(self, n, rubric='AMSAT', start=4711, **kw) -> list:
        """ n bulletins -> [(bid, msgid)] """
        out = []
        msg = kw.pop('msg', None)
        for i in range(n):
            bid = f'{start + i}_MD2BBS'
            out.append((bid, add_bulletin(self.w.db, bid, rubric=rubric, msg=msg or f'Text {i}\r'.encode(), **kw)))
        return out

    def login(self, ip=LOCAL_IP, call=USER, password=USER_PW):
        return logged_in(self.w, ip=ip, call=call, password=password)

    def scanner_reports(self) -> list:
        return [(r['kind'], r.get('reason')) for r in self.w.sec.reports_of(service=SERVICE)
                if r['kind'] in ('decode_error', 'tcp_connect') and r.get('reason')]


class _TlsCase(WorldCase):
    def setUp(self):
        super().setUp()
        if not tls_tool_available():
            self.skipTest('no openssl / cryptography for a test certificate')
        files = make_tls_files(self.w.tmpdir())
        if files is None:
            self.skipTest('test certificate could not be made')
        self.w.cfg['tls_cert'], self.w.cfg['tls_key'] = files


# ---------------------------------------------------------------------------------------------------------------
# the own small client of item 24 (nntplib is gone in Python 3.13)
class Client:
    def __init__(self, port, host='127.0.0.1', timeout=10.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buf = b''
        self.greeting = self.line()

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.close()

    def _fill(self):
        data = self.sock.recv(65536)
        if not data:
            raise ConnectionError('closed by the server')
        self.buf += data

    def line(self) -> bytes:
        while b'\r\n' not in self.buf:
            self._fill()
        line, self.buf = self.buf.split(b'\r\n', 1)
        return line

    def send(self, text):
        self.sock.sendall((text if isinstance(text, bytes) else text.encode()) + b'\r\n')

    def cmd(self, text) -> bytes:
        self.send(text)
        return self.line()

    def block(self, text):
        first = self.cmd(text)
        body = []
        if code(first) in (b'100', b'101', b'211', b'215', b'220', b'221', b'222', b'224', b'225', b'230', b'231') \
                and (code(first) != b'211' or text.upper().startswith('LISTGROUP')):
            while True:
                line = self.line()
                if line == b'.':
                    break
                body.append(line[1:] if line.startswith(b'..') else line)
        return first, body

    def login(self, call=USER, password=USER_PW) -> bytes:
        self.cmd('AUTHINFO USER ' + call)
        return self.cmd('AUTHINFO PASS ' + password)

    def starttls(self, ctx=None) -> bytes:
        first = self.cmd('STARTTLS')
        if code(first) == CODES['tls_go']:
            ctx = ctx or ssl._create_unverified_context()   # noqa: S323 - self-signed test certificate
            self.sock = ctx.wrap_socket(self.sock, server_hostname='localhost')
        return first


# ===============================================================================================================
# 3. ADAPTER - bound to the real code by DEV-BBS (KOORDINATION>BBS-143). Only this section is DEV-BBS's.
#    nntp_conn.NntpConn (bytes, timers, limits) around nntp_session.NntpSession, manager.make_nntp_context (the
#    news feed with the shared group cache, sessions per call), the server thread of POP3 (nntp_server.NntpServer,
#    started by manager.MailServers.apply(server='nntp'), block 'nntp' of bbs_mail_servers).
# ===============================================================================================================
MANAGER_MOD = 'bbs.mail_server.manager'
SECURITY_MOD = 'bbs.mail_server.mail_security'
_STATES = {'auth': 'NOT AUTHENTICATED', 'reader': 'AUTHENTICATED', 'closed': 'CLOSED'}


def _mod(name):
    return importlib.import_module(name)


def _clock_of(world):
    return time.time if world.real_time else world.clock


def _mail_security(world):
    return _mod(SECURITY_MOD).MailSecurity(SERVICE, clock=_clock_of(world), get_security=world.security)


def new_context(world):
    """ the shared state of the sessions of one NNTP server; the cfg dict (block 'nntp') is read live """
    make = _mod(MANAGER_MOD).make_nntp_context
    return make(world.cfg, world.db, lambda: world.userdb, _mail_security(world), world.own_call, world.own_bbs,
                clock=_clock_of(world))


def new_session(h):
    NntpConn = _mod(CONN_MOD).NntpConn
    w = h.world
    return NntpConn(w.context(), h.ip, h.port, send=h._send, close=h._close, start_tls=h._start_tls,
                    call_later=w.timer.call_later, clock=w.clock)


def session_start(h):
    """ the server's accept step first (6.2: admit before the greeting, pop3_server._accept), then the greeting """
    if not h.world.context().sec.admit(h.ip):
        h.session.connection_lost()
        h.closed = True
        return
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
    """ 'NOT AUTHENTICATED' | 'AUTHENTICATED' | 'CLOSED' (4) """
    if h.closed:
        return 'CLOSED'
    return _STATES.get(h.session.state, str(h.session.state).upper())


def conn_module():
    return _mod(CONN_MOD)


def patch_render(stack):
    """ the renderer the newsfeed really calls (maildrop.render, 2.3); a MagicMock wrapping it """
    from unittest import mock
    real = _mod(MAILDROP_MOD).render
    m = mock.MagicMock(wraps=real)
    stack.enter_context(mock.patch.object(_mod(MAILDROP_MOD), 'render', m))
    feed = _mod(NEWSFEED_MOD)
    if hasattr(feed, 'render'):
        stack.enter_context(mock.patch.object(feed, 'render', m))
    return m


def patch_attachment_read(stack):
    """ the reading of stored attachment files (7plus): a MagicMock that must stay uncalled in the overview """
    from unittest import mock
    m = mock.MagicMock(return_value=[])
    feed = _mod(NEWSFEED_MOD)
    for name in ('read_attachments', 'load_attachments', 'attachments_of'):
        if hasattr(feed, name):
            stack.enter_context(mock.patch.object(feed, name, m))
    return m


def break_newsfeed(stack):
    """ every article lookup of the newsfeed raises (item 18: only this session ends) """
    from unittest import mock
    Newsfeed = _mod(NEWSFEED_MOD).Newsfeed
    stack.enter_context(mock.patch.object(Newsfeed, 'article', side_effect=RuntimeError('newsfeed test stub')))


def revoke(world, call, what='mail_access'):
    """ 6.6: the UserDB entry changes, then the revocation hook reaches the NNTP context """
    ent = world.userdb.db[call]
    if what == 'mail_access':
        ent.mail_access = False
    else:
        ent.mail_pw = ''
    world.context().revoke(call)


class _NntpServerHandle:
    """ the NNTP part of a MailServers: apply() -> (running, reason) of the NNTP server """
    def __init__(self, mgr):
        self.mgr = mgr

    def apply(self):
        return self.mgr.apply(server='nntp')

    def stop(self):
        self.mgr.stop()

    def shutdown(self):
        self.mgr.stop()

    def __getattr__(self, name):
        return getattr(self.mgr, name)


def make_server(world, port):
    """ the NNTP listener of the world on 127.0.0.1:port (the POP3 server thread, 2.1) -> object with
        apply() -> (running, reason), stop(), shutdown() """
    world.cfg['port'] = int(port)
    mgr = getattr(world, '_nntp_manager', None)
    if mgr is None:
        MailServers = _mod(MANAGER_MOD).MailServers
        store = _NntpCfgStore(world)
        mgr = MailServers(cfg_store=store, get_user_db=lambda: world.userdb, db=world.db,
                          own=(world.own_call, world.own_bbs), get_security=world.security,
                          clock=_clock_of(world), revocations=False)
        world._nntp_manager = mgr
    return _NntpServerHandle(mgr)


class _NntpCfgStore:
    def __init__(self, world):
        self.world = world

    def get_CFG_mail_srv(self):
        return {'pop3': P.pop3_cfg(on=False), 'nntp': dict(self.world.cfg)}

    def set_CFG_mail_srv(self, data):
        self.world.cfg.update(dict(data.get('nntp') or {}))

    def request_save(self):
        return None


def start_server_free(world, tries: int = 8):
    reason = ''
    for _ in range(tries):
        port = free_port()
        srv = make_server(world, port)
        running, reason = srv.apply()
        if running:
            return srv, port
        if 'bind' not in str(reason):
            break
    raise AssertionError(f'NNTP server did not start: {reason}')


def server_stop(srv):
    srv.stop()
