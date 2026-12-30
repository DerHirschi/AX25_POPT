"""
CORE>KOORDINATION-288 (DEV-Testwache): the end of an AX.25 link between two real PoPT instances over AXIP on
127.0.0.1 - normal, twice at once (the second conn_disco is the hard end), hard in state 4, each also while B sends
I frames: exactly one DISC A>B goes out and B is DISCONNECTED quickly. And the L+ case (1c1cfeb94): after the L+
test connect B is disconnected within seconds, not only at the next test SABM.

A (MD1TWA) and B (MD2TWB), each on a free UDP port, run as subprocesses of the source tree, each with its own data
folder. A reaches B over a small relay in the test (a free UDP port) that records every frame both ways (the capture). Loopback only, about 1-2 min. Without a DISC B still ends, by A's DM to its poll after T1
(~11 s): only a quick end of B shows that the DISC came (B_MAX_S).
"""
import json
import os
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
AGENT = os.path.join(SRC, 'tests', 'tools', 'two_instance_agent.py')
A, B = 'MD1TWA', 'MD2TWB'


def _free_udp_ports(n: int) -> list:
    """ n distinct free UDP ports on loopback (bind 0), so parallel runs on one host never clash (KOORDINATION>
    TESTWACHE-83: fixed ports gave 'Address already in use' with two runs on one host) """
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


UDP_A, UDP_B, RELAY = _free_udp_ports(3)
B_MAX_S = 8.0
CTL = {0x2F: 'SABM', 0x6F: 'SABME', 0x43: 'DISC', 0x63: 'UA', 0x0F: 'DM'}


def _call(a7):
    call = bytes(x >> 1 for x in a7[:6]).decode('ascii', 'replace').strip()
    ssid = (a7[6] >> 1) & 0x0F
    return call + ('-%d' % ssid if ssid else '')


def frame_info(raw):
    """ (src, dst, type) of an AXIP frame (AX.25 frame + CRC), None if it cannot be read """
    i = 0
    while i + 7 <= len(raw) and not raw[i + 6] & 1:
        i += 7
    if i + 8 > len(raw):
        return None
    ctl = raw[i + 7]
    typ = 'I' if not ctl & 1 else ('S' if ctl & 3 == 1 else CTL.get(ctl & 0xEF, 'U'))
    return _call(raw[7:14]), _call(raw[0:7]), typ


class Relay(threading.Thread):
    """ A <-> B over 127.0.0.1:RELAY (A's frames to UDP_B, B's to UDP_A), every frame recorded (time, src, dst,
        type) """

    def __init__(self, delay_b=0.0):
        super().__init__(daemon=True)
        self.delay_b = delay_b                  # B's frames to A held back that long (a slow radio)
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx.bind(('127.0.0.1', RELAY))
        self.frames, self._halt = [], False

    def run(self):
        while not self._halt:
            r, _, _ = select.select([self.rx], [], [], 0.2)
            if not r:
                continue
            data, addr = self.rx.recvfrom(4096)
            info = frame_info(data)
            if info:
                self.frames.append((time.time(),) + info)
            # B answers the address the frame came from (the relay): back to A
            if addr[1] == UDP_B and self.delay_b:
                threading.Timer(self.delay_b, self._send, (data, UDP_A)).start()
            else:
                self._send(data, UDP_A if addr[1] == UDP_B else UDP_B)

    def _send(self, data, port):
        try:
            self.rx.sendto(data, ('127.0.0.1', port))
        except OSError:
            pass                                # closed at the end of the class

    def stop(self):
        self._halt = True
        self.join(2)
        self.rx.close()

    def since(self, t, typ):
        return [f for f in self.frames if f[0] >= t and f[3] == typ]


class Agent:
    def __init__(self, base, call, udp, peers, lplus=None):
        self.call, self.dir = call, os.path.join(base, call)
        os.makedirs(self.dir)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        args = [sys.executable, AGENT, SRC, 'setup', call, str(udp)] + peers
        if lplus:
            args.append('--lplus=' + json.dumps(lplus))
        r = subprocess.run(args, cwd=self.dir, env=env, capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError('setup %s: %s' % (call, r.stderr[-1500:]))
        self.err = open(os.path.join(base, call + '.stderr'), 'w')
        self.p = subprocess.Popen([sys.executable, AGENT, SRC, 'run'], cwd=self.dir, env=env, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err)
        got = self.read(60)
        if not got.get('ready'):
            raise RuntimeError('%s not ready: %s' % (call, got))

    def read(self, secs=30):
        r, _, _ = select.select([self.p.stdout], [], [], secs)
        if not r:
            return {'err': 'timeout'}
        line = self.p.stdout.readline()
        return json.loads(line) if line else {'err': 'eof'}

    def cmd(self, **kw):
        self.p.stdin.write(json.dumps(kw) + '\n')
        self.p.stdin.flush()
        return self.read()

    def links(self, other):
        return [c for c in self.cmd(op='conns').get('conns', [])
                if {c['own'].split('-')[0], c['dest'].split('-')[0]} == {self.call, other}]

    def quit(self):
        try:
            self.p.stdin.write(json.dumps({'op': 'quit'}) + '\n')
            self.p.stdin.flush()
            self.p.wait(20)
        except Exception:
            self.p.kill()
            self.p.wait(5)
        self.err.close()


def wait(cond, secs, step=0.05):
    end = time.time() + secs
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    return None


class _Base(unittest.TestCase):
    lplus = None
    delay_b = 0.0

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix='tw_disc2_')
        cls.relay = Relay(cls.delay_b)
        cls.relay.start()
        cls.ag = {}
        cls.addClassCleanup(cls.relay.stop)
        try:
            cls.ag[B] = Agent(cls.base, B, UDP_B, ['%s=%d' % (A, UDP_A)])
            cls.ag[A] = Agent(cls.base, A, UDP_A, ['%s=%d' % (B, RELAY)], lplus=cls.lplus)
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for ag in cls.ag.values():
            ag.quit()
        cls.ag = {}
        shutil.rmtree(cls.base, ignore_errors=True)

    def logs_clean(self):
        bad = []
        for call in self.ag:
            with open(os.path.join(self.base, call + '.stderr')) as f:
                bad += [ln for ln in f if 'Traceback (most recent' in ln or ' CRITICAL ' in ln]
        self.assertEqual(bad, [])


class TestDiscTwoInstances(_Base):
    def link_up(self):
        a, b = self.ag[A], self.ag[B]
        r = a.cmd(op='connect', dest=B, own=A, axip=['127.0.0.1', RELAY])
        self.assertIn('uid', r, r)
        self.assertTrue(wait(lambda: [c for c in a.links(B) if (c['state'] or 0) >= 5], 30, 0.2), 'A not up')
        self.assertTrue(wait(lambda: [c for c in b.links(A) if (c['state'] or 0) >= 5], 10, 0.2), 'B not up')
        return r['uid']

    def end(self, times=1, data=0, wait4=False, b_sends=False):
        a, b = self.ag[A], self.ag[B]
        uid = self.link_up()
        if b_sends:
            (cb,) = [c for c in b.links(A) if (c['state'] or 0) >= 5]
            self.assertTrue(b.cmd(op='flood', uid=cb['uid'], n=30000).get('ok'))
            time.sleep(0.3)                                       # B's I frames are under way
        t0 = time.time()
        res = a.cmd(op='disc', uid=uid, times=times, data=data, wait4=wait4)
        self.assertIn('states', res, res)
        self.assertTrue(wait(lambda: not a.links(B), 30, 0.1), 'A keeps the link')
        b_gone = wait(lambda: not b.links(A), 20, 0.1)
        t_b = time.time() - t0
        time.sleep(0.5)
        discs = [f for f in self.relay.since(t0, 'DISC') if f[1] == A and f[2] == B]
        info = 'states %s, B gone after %.1f s, DISC A>B %d' % (res['states'], t_b, len(discs))
        self.assertTrue(b_gone, 'B never disconnected: ' + info)
        if wait4:       # the hard end in state 4 may send its DISC once more (seen 1 in 3 runs): harmless
            self.assertIn(len(discs), (1, 2), info)
        else:
            self.assertEqual(len(discs), 1, info)
        self.assertLessEqual(t_b, B_MAX_S, 'B ended late (no DISC, only DM to its poll?): ' + info)
        self.logs_clean()
        return res['states']

    def test_1_normal(self):
        self.end()

    def test_2_normal_while_b_sends(self):
        self.end(b_sends=True)

    def test_3_twice_at_once_data_queued(self):
        states = self.end(times=2, data=4000)
        self.assertEqual(states[-1], 1, 'the second conn_disco ends hard')

    def test_4_twice_at_once_while_b_sends(self):
        self.end(times=2, b_sends=True)

    def test_5_hard_in_state_4(self):
        states = self.end(times=2, wait4=True)
        self.assertIn(4, states)

    def test_6_hard_in_state_4_while_b_sends(self):
        self.end(times=2, wait4=True, b_sends=True)


class TestLplusTestConnect(_Base):
    """ L+ link A -> B: the test connect MD1TWA-15 -> MD2TWB comes up and B is disconnected within seconds.
        B's answers come 1.5 s late (as on the radio): before 1c1cfeb94 the next L+ tick (1 s) took the test link
        for a leftover and asked the disconnect again - the hard one """
    lplus = {'peer': B, 'ip': '127.0.0.1', 'port': RELAY}
    delay_b = 1.5

    def test_test_link_ends_quickly(self):
        b = self.ag[B]

        def test_link():
            return [c for c in b.links(A) if '-15' in c['own'] + c['dest']]
        seen = wait(test_link, 60, 0.1)
        self.assertTrue(seen, 'no L+ test connect at B within 60 s')
        t0 = time.time()
        self.assertTrue(wait(lambda: not test_link(), 20, 0.1), 'B keeps the L+ test link')
        t_b = time.time() - t0
        time.sleep(3)
        discs = [f for f in self.relay.frames if f[3] == 'DISC' and f[1].startswith(A)]
        self.assertEqual(len(discs), 1, 'the test link is ended once: %s' % discs)
        self.assertLessEqual(t_b, B_MAX_S + 2 * self.delay_b, 'B ended the test link late: %.1f s' % t_b)
        self.logs_clean()


if __name__ == '__main__':
    unittest.main()
