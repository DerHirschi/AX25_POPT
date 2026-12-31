"""
TESTWACHE-207 harness of the CLI state standard tests (tests/test_cli_states_*_tw.py). The server S is a real PoPT
instance as a subprocess (tests/tools/cli_states_agent.py, own data folder, AXIP on 127.0.0.1 only) with the
NODE station NODE_CALL and the BOX station BOX_CALL (BBS on, no forward, no automatic calls). The user - the person
at the other end - in three forms (Pair(form=...)):

  mock   the hard case (standard): the AX.25 mock-up tests/tools/ax25_mock_peer.py in the test process, full
         duplex, no TXD, no T2; S with TXD 0 and T2 0. The user types at once, also while S still sends.
  real   counter-check: a second PoPT instance U (stations without a CLI = a terminal) over a UDP relay without
         delay, both with TXD 0 and T2 0 (the smallest values of port_limits), in the test config only.
  delay  as real, the relay holds every datagram DELAY_S (both ways, order kept), TXD 50.

Ways: direct = the user connects BOX_CALL (or NODE_CALL); node = the user connects NODE_CALL and types 'C BOX_CALL'
(local link in the host). No fixed sleeps: every step waits for a text (regex) with a time limit T. Nothing of the
core is changed.
"""
import binascii
import heapq
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(SRC, 'tests', 'tools', 'cli_states_agent.py')
if os.path.join(SRC, 'tests', 'tools') not in sys.path:
    sys.path.insert(0, os.path.join(SRC, 'tests', 'tools'))     # ax25_mock_peer
NODE_CALL, BOX_CALL = 'MD2TND', 'MD2TBX'
# time limit of one wait (a match returns at once); slow hosts (ws2, Pi) only take longer, never fail earlier
T = float(os.environ.get('POPT_FUNK_T207_WAIT', '25') or 25)
# prompt of a station: NODE '<call> (HH:MM:SS)>' (cli_prompt default), BOX '(HH:MM:SS) <call>>'
PROMPT = {c: r'(?:%s \(\d\d:\d\d:\d\d\)>|\(\d\d:\d\d:\d\d\) %s>)' % (re.escape(c), re.escape(c))
          for c in (NODE_CALL, BOX_CALL)}
# the side stop prompts (cfg/string_tab*: op_prompt_0 / op_prompt_1), any language: '(A)=' ... '-->'
OP_PROMPT = r'\(A\)=[^\r]*\(O\)=[^\r]*-->'
OP_PROMPT_MAIL = r'\(A\)=[^\r]*\(R\)=[^\r]*-->'


def free_udp_ports(n: int) -> list:
    socks = []
    try:
        for _ in range(n):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(('127.0.0.1', 0))
            socks.append(s)
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


class Relay(threading.Thread):
    """ UDP relay on 127.0.0.1:port between the instances U and S (by the sender's port); delay in seconds """

    def __init__(self, port: int, u_udp: int, s_udp: int, delay: float = 0.0):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', port))
        self.u, self.s = ('127.0.0.1', u_udp), ('127.0.0.1', s_udp)
        self.delay = float(delay)
        self.stop_ev = threading.Event()
        self.frames = 0
        self._q = []
        self._n = 0

    def run(self):
        while not self.stop_ev.is_set():
            wait = 0.05
            if self._q:
                wait = max(0.0, min(wait, self._q[0][0] - time.monotonic()))
            r, _w, _x = select.select([self.sock], [], [], wait)
            if r:
                try:
                    data, src = self.sock.recvfrom(65535)
                except OSError:
                    continue
                dst = self.s if src[1] == self.u[1] else self.u if src[1] == self.s[1] else None
                if dst is None:
                    continue
                self.frames += 1
                self._n += 1
                heapq.heappush(self._q, (time.monotonic() + self.delay, self._n, data, dst))
            now = time.monotonic()
            while self._q and self._q[0][0] <= now:
                _t, _n, data, dst = heapq.heappop(self._q)
                try:
                    self.sock.sendto(data, dst)
                except OSError:
                    pass

    def close(self):
        self.stop_ev.set()
        self.join(5)
        self.sock.close()


class Agent:
    def __init__(self, name: str, base: str, setup: dict, patches: dict = None):
        self.name = name
        self.dir = os.path.join(base, name)
        os.makedirs(self.dir)
        self.log_path = os.path.join(base, name + '.log')
        log = open(self.log_path, 'a')
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        r = subprocess.run([sys.executable, AGENT, SRC, 'setup', json.dumps(setup)], cwd=self.dir, env=env,
                           stdout=log, stderr=subprocess.STDOUT, timeout=180)
        if r.returncode:
            raise RuntimeError('%s setup rc %s: %s' % (name, r.returncode, self.log()[-2000:]))
        self.proc = subprocess.Popen([sys.executable, AGENT, SRC, 'run', json.dumps(patches or {})], cwd=self.dir,
                                     env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                     text=True, bufsize=1)
        ready = self._read(120)
        if not ready.get('ready'):
            raise RuntimeError('%s not ready: %s %s' % (name, ready, self.log()[-2000:]))

    def _read(self, budget: float) -> dict:
        end = time.monotonic() + budget
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                return {'err': '%s ended rc %s' % (self.name, self.proc.returncode)}
            r, _w, _x = select.select([self.proc.stdout], [], [], 0.5)
            if r:
                line = self.proc.stdout.readline()
                if line.strip():
                    return json.loads(line)
        return {'err': 'no answer of %s' % self.name}

    def cmd(self, op: str, budget: float = None, **args) -> dict:
        self.proc.stdin.write(json.dumps(dict(args, op=op)) + '\n')
        self.proc.stdin.flush()
        return self._read(budget or (T + 60))

    def stop(self):
        if self.proc.poll() is None:
            try:
                self.proc.stdin.write('{"op": "quit"}\n')
                self.proc.stdin.flush()
                self.proc.wait(30)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait(10)

    def log(self) -> str:
        try:
            with open(self.log_path, errors='replace') as fh:
                return fh.read()
        except OSError:
            return ''


FORMS = ('mock', 'real', 'delay')
# port timings of S (and U) per form: mock-up and real = the smallest allowed values (TXD 0, T2 0, port_limits)
TIMINGS = {'mock': dict(txd=0, t2=0), 'real': dict(txd=0, t2=0), 'delay': dict(txd=50, t2=None)}
DELAY_S = 0.2


class _AgentLink:
    """ the user's link from the PoPT instance U (forms real / delay) """

    def __init__(self, pair, own, dest):
        self.pair = pair
        got = pair.u.cmd('connect', own=own, dest=dest, axip_udp=pair.relay_port)
        if 'uid' not in got:
            raise AssertionError('connect %s>%s: %s' % (own, dest, got))
        self.uid = got['uid']

    def send(self, data: bytes):
        got = self.pair.u.cmd('send', uid=self.uid, hex=binascii.hexlify(data).decode())
        assert got.get('ok'), got

    def wait(self, regex: str, since: int, t: float):
        got = self.pair.u.cmd('wait', uid=self.uid, re=regex, since=since, t=t)
        return bool(got.get('ok')), got.get('pos', since), got.get('text', repr(got))

    def text(self, since: int = 0) -> str:
        return self.pair.u.cmd('rx', uid=self.uid, since=since)['text']

    def l3(self):
        return self.pair.u.cmd('state', uid=self.uid).get('l3')

    def disc(self):
        self.pair.u.cmd('disc', uid=self.uid)


class _MockLink:
    """ the user's link from the AX.25 mock-up (form mock): full duplex, no TXD/T2 """

    def __init__(self, pair, own, dest):
        self.lk = pair.mock.link(own, dest, ('127.0.0.1', pair.s_udp))
        if not self.lk.connect(t=T):
            raise AssertionError('mock connect %s>%s: %s %s' % (own, dest, self.lk.state, self.lk.events))

    def send(self, data: bytes):
        self.lk.send(data)

    def wait(self, regex: str, since: int, t: float):
        m = self.lk.wait_for(regex.encode('latin-1'), since, t)
        data = self.lk.text(since).decode('latin-1')
        return m is not None, (m.end() if m else since), data

    def text(self, since: int = 0) -> str:
        return self.lk.text(since).decode('latin-1')

    def l3(self):
        return None if self.lk.state == 'closed' else self.lk.state

    def disc(self):
        self.lk.disc(t=T)


class Session:
    """ one link of the user: type lines, wait for texts (pos = what the test has read) """

    def __init__(self, pair, own: str, dest: str):
        self.pair, self.own, self.dest = pair, own, dest
        self.link = (_MockLink if pair.form == 'mock' else _AgentLink)(pair, own, dest)
        self.pos = 0
        self.prompt_call = dest

    def send(self, data, eol: bytes = b'\r'):
        """ one line (or raw bytes with eol=b'') in one send - the mock-up puts it into one frame """
        if isinstance(data, str):
            data = data.encode('utf-8')
        self.link.send(data + eol)

    def expect(self, regex: str, t: float = None, msg: str = '') -> str:
        """ waits for regex after pos; returns the text from pos to the match end (pos moves there) """
        ok, pos, text = self.link.wait(regex, self.pos, t or T)
        if not ok:
            raise AssertionError('%s [%s]: no %r within %ss after: %r' % (
                msg or self.own, self.pair.form, regex, t or T, text[-1500:]))
        part = text[:pos - self.pos]
        self.pos = pos
        return part

    @property
    def prompt(self) -> str:
        return PROMPT[self.prompt_call]

    def cmd(self, line, until: str = None, t: float = None) -> str:
        """ a command line and its answer up to the next prompt (or the given regex) """
        self.send(line)
        return self.expect(until or self.prompt, t)

    def rest(self) -> str:
        return self.link.text(self.pos)

    def all_text(self) -> str:
        return self.link.text(0)

    def l3(self):
        return self.link.l3()

    def disc(self, wait: bool = True):
        """ the user ends the link (DISC); wait: until it is gone at the user's side too (a new link of the same
        call would get another SSID otherwise) """
        self.link.disc()
        if wait:
            self.wait_gone()

    def wait_gone(self, t: float = None) -> bool:
        end = time.monotonic() + (t or T)
        while time.monotonic() < end:
            if self.l3() is None:
                return True
            time.sleep(0.05)
        return False


class Pair:
    """ S + the user side (U instance and relay, or the mock-up); users: {CALL: {"op": n, "new": bool, "attrs": {}}}
        (the user calls S knows); u_udb: {CALL: {attrs}} user DB entries of U (real / delay only), e.g. NODE_CALL
        with sys_pw for the login of U at S """

    def __init__(self, users: dict, form: str = 'mock', s_patches: dict = None, tag: str = 't207',
                 s_axip: dict = None, s_cfg: dict = None, u_udb: dict = None):
        assert form in FORMS, form
        self.form = form
        self.base = tempfile.mkdtemp(prefix=tag + '_')
        u_udp, self.s_udp, self.relay_port = free_udp_ports(3)
        self.users = dict(users)
        self.u = self.s = self.relay = self.mock = None
        tim = TIMINGS[form]
        try:
            if form == 'mock':
                from ax25_mock_peer import MockStack
                self.mock = MockStack()
                peer_udp = self.mock.port
            else:
                self.relay = Relay(self.relay_port, u_udp, self.s_udp, DELAY_S if form == 'delay' else 0.0)
                self.relay.start()
                peer_udp = self.relay_port
                self.u = Agent('u', self.base, dict(role='user', udp=u_udp, peer_udp=peer_udp, calls=list(users),
                                                    peers=[NODE_CALL, BOX_CALL], udb=u_udb or {}, **tim))
            self.s = Agent('s', self.base, dict(role='srv', udp=self.s_udp, peer_udp=peer_udp, node=NODE_CALL,
                                                box=BOX_CALL, users=users, axip=s_axip or {},
                                                **dict(tim, **(s_cfg or {}))), s_patches)
        except Exception:
            self.close()
            raise

    def open(self, own: str, dest: str) -> Session:
        """ link up (after the UA), nothing read yet: the user may type before the C text came """
        sess = Session(self, own, dest)
        if self.form != 'mock':
            end = time.monotonic() + T
            while sess.l3() != 5 and time.monotonic() < end:
                time.sleep(0.02)
        return sess

    def hook(self, fn: str, **args):
        """ fn(core, **args) in S ('module:function' of tests/), its JSON result """
        got = self.s.cmd('hook', fn=fn, args=args)
        if 'result' not in got:
            raise AssertionError('hook %s: %s' % (fn, got))
        return got['result']

    def mails(self, to: str, n: int = 1, lines: int = 3, **kw) -> list:
        """ n mails at the box of S to the call (or board, typ='B'); their BIDs """
        got = self.s.cmd('mails', to=to, n=n, lines=lines, **kw)
        if not got.get('bids') or any(str(b).startswith('ERR') for b in got['bids']):
            raise AssertionError('mails: %s' % got)
        return got['bids']

    def connect(self, own: str, dest: str, ctext_end: str = None) -> Session:
        """ link up; waits for the first prompt of dest (C text read), sess.ctext """
        sess = Session(self, own, dest)
        sess.ctext = sess.expect(ctext_end or PROMPT[dest], t=T + 20)
        return sess

    def via_node(self, own: str, dest: str = BOX_CALL, ctext_end: str = None) -> Session:
        """ node way: user > NODE_CALL, there 'C dest' (local link in the host); waits for dest's first prompt """
        sess = self.connect(own, NODE_CALL)
        sess.send('C ' + dest)
        sess.prompt_call = dest
        sess.ctext = sess.expect(ctext_end or PROMPT[dest], t=T + 20)
        return sess

    def srv_clis(self, own: str = None, dest: str = None) -> list:
        out = self.s.cmd('clis').get('clis', [])
        return [c for c in out if (own is None or c['own'] == own) and (dest is None or c['dest'] == dest)]

    def srv_gone(self, user: str, t: float = None) -> bool:
        """ no connection of user left at S (also no half open one, no local link) """
        end = time.monotonic() + (t or T)
        while time.monotonic() < end:
            if not [c for c in self.srv_clis() if user in (c['dest'], c['own'])]:
                return True
            time.sleep(0.1)
        return False

    def srv_state(self, user: str, own: str = None):
        """ CLI state of user's session at S (own = the station called), None if there is none """
        cl = [c for c in self.srv_clis(own=own) if c['dest'] == user]
        return cl[0]['st'] if cl else None

    def wait_srv_state(self, user: str, want, own: str = None, t: float = None):
        end = time.monotonic() + (t or T)
        st = None
        while time.monotonic() < end:
            st = self.srv_state(user, own)
            if st == want:
                return st
            time.sleep(0.05)
        return st

    def sql(self, q: str) -> list:
        got = self.s.cmd('sql', q=q)
        if 'rows' not in got:
            raise AssertionError('sql: %s' % got)
        return got['rows']

    def logs(self) -> str:
        return '\n'.join('== %s\n%s' % (a.name, a.log()[-6000:]) for a in (self.u, self.s) if a)

    def close(self):
        for a in (self.u, self.s):
            if a is not None:
                try:
                    a.stop()
                except Exception:
                    pass
        for x in (self.relay, self.mock):
            if x is not None:
                x.close()
        if not os.environ.get('POPT_FUNK_T207_KEEP'):
            shutil.rmtree(self.base, ignore_errors=True)


class PairCase(unittest.TestCase):
    """ base of the modules: one pair per class. Set USERS (the user calls S knows, one per test is best), FORM
    ('mock' | 'real' | 'delay'), optional S_PATCHES ({"module.attr": value} in S before its core starts) and
    S_AXIP ({CALL: udp} more stations at S), S_CFG (more keys of the S setup: bbs, ft, files, hook - see
    tests/tools/cli_states_agent.py), U_UDB ({CALL: {attrs}} user DB entries of the user's PoPT, real / delay
    only - the mock-up form is skipped then). A class with FORM None is the template: it is skipped; make the
    three variants with form_classes(). The logs of both instances go to stderr on a failure. """
    USERS = {}
    FORM = None
    S_PATCHES = None
    S_AXIP = None
    S_CFG = None
    U_UDB = None
    pair = None

    @classmethod
    def setUpClass(cls):
        if not cls.FORM or not cls.USERS:
            raise unittest.SkipTest('template class')
        if cls.U_UDB and cls.FORM == 'mock':
            raise unittest.SkipTest('U_UDB needs the PoPT terminal (real / delay)')
        cls.pair = Pair(cls.USERS, cls.FORM, cls.S_PATCHES, s_axip=cls.S_AXIP, s_cfg=cls.S_CFG, u_udb=cls.U_UDB)

    @classmethod
    def tearDownClass(cls):
        if cls.pair is not None:
            cls.pair.close()
            cls.pair = None

    def run(self, result=None):
        n_fail = len(result.failures) + len(result.errors) if result else 0
        out = super().run(result)
        if result is not None and len(result.failures) + len(result.errors) > n_fail and self.pair is not None:
            sys.stderr.write('\n--- %s: instance logs ---\n%s\n' % (self.id(), self.pair.logs()))
        return out


def form_classes(template, forms=FORMS) -> dict:
    """ {name: class} - one subclass of template per form (Template_mock, ...); in the module:
        globals().update(form_classes(_Template)) """
    name = template.__name__.lstrip('_')
    return {'%s_%s' % (name, f): type('%s_%s' % (name, f), (template,), {'FORM': f,
                                                                        '__module__': template.__module__})
            for f in forms}
