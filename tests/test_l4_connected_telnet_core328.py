"""
KOORDINATION>CORE-327/328/329 (live 2.127.101): 'C <node>' of a Telnet user at the node over a NET/ROM L4 circuit
(AXIP): '*** Connected to ALIAS:CALL' came only after the greeting and the prompt of the other node, in 7 of 7
connects; a user of a GUI channel never saw it (no node CLI, no 'C <node>' uplink). 2.127.101 lacked 54de05051
(the peer's bytes wait in l4_session.rx_to_link until on_netrom_connected wrote the line).

End to end, as on the live node: two headless instances, A (MD1NOD, NODE, AXIP + Telnet) and B (MD2NOD, NODE,
AXIP, INP link to A). A Telnet user with a password logs in at A and connects to B by its alias, ten times. Between
'Interlink setup' and '*** Connected to' only line ends may stand (the line at a line start, before B's first byte).

PRIO 220 (live 2.127.101, which lacked 5001496f7 / GCV-50): after a cancelled setup came '*** Reconnected' and a
second prompt. Here B is stopped (SIGSTOP) so the setup hangs, the user cancels with an empty line, then B runs on
and answers the old CONNECT REQUEST late: the user gets exactly one prompt of A and nothing of B or the circuit.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests.e2e_pi_node import MAIN, REPO, START_WAIT_S, STOP_WAIT_S, TelnetUser, _free_ports, _install

NODE_A, NODE_B, ALIAS_B = 'MD1NOD', 'MD2NOD', 'TNB'
USER, USER_PW = 'MD3LFA', 'Core328-Pw-a'
ROUNDS = 10
ROUTE_WAIT_S = 120          # NODES over the new INP link: until then 'C TNB' is not routed
PROMPT = r'%s \(\d\d:\d\d:\d\d\)>'
LINE_FIRST = re.compile(r'Interlink setup[^\n]*\n+\*\*\* Connected to %s:%s\n' % (ALIAS_B, NODE_B))
LATE_S = 20                 # after SIGCONT: B's late answers come in this time
PORT_LOW = 10093 + 540      # own block (the hunt modules use 10093+300 ff.)


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux test hosts (POSIX signals)')
class TestConnectedLineFirstOverL4(unittest.TestCase):
    maxDiff = None              # CORE-336: all parts of a red run in the report

    def setUp(self):
        self.env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', DISPLAY='')
        self.env.pop('POPT_NOGUI', None)
        self.axip_a, self.axip_b, self.telnet = _free_ports(3, low=PORT_LOW + 5 * (os.getpid() % 8))
        self.a, self.b = self.instance('a'), self.instance('b')

    def instance(self, name):
        tmp = tempfile.mkdtemp(prefix='popt_core328_%s_' % name)
        self.addCleanup(shutil.rmtree, tmp, True)
        _install(tmp)
        return tmp

    def tool(self, where, *argv, stdin=None):
        res = subprocess.run([sys.executable, '-c', MAIN] + list(argv), cwd=where, env=self.env, input=stdin,
                             stdin=None if stdin is not None else subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(res.returncode, 0, '%s\n%s\n%s' % (argv, res.stdout[-3000:], res.stderr[-3000:]))
        return res.stdout

    def setup_node(self, where, call, alias, axip, peer, peer_axip):
        self.tool(where, '--setup', '--call', call, '--name', 'Test', '--locator', 'JO40AA', '--qth', 'Test',
                  '--lang', 'EN', '--cli', 'NODE', '--add-port', 'AXIP,127.0.0.1,%d,AXIP' % axip)
        self.tool(where, '--node', 'on', '--node-alias', alias)
        self.tool(where, '--node-link', 'add', '%s,0,I,127.0.0.1,%d' % (peer, peer_axip))

    def start(self, where, name):
        log = open(os.path.join(where, 'run_%s.txt' % name), 'w+')
        self.addCleanup(log.close)
        proc = subprocess.Popen([sys.executable, '-c', MAIN, '--nogui'], cwd=where, env=self.env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc, log

    @staticmethod
    def stop(proc, log):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
            proc.wait(STOP_WAIT_S)
        log.seek(0)
        return log.read()

    def login(self, procs) -> TelnetUser:
        end = time.monotonic() + START_WAIT_S
        while True:
            for proc, _log in procs:
                self.assertIsNone(proc.poll(), 'PoPT ended by itself')
            try:
                user = TelnetUser(self.telnet)
                break
            except OSError:
                self.assertLess(time.monotonic(), end, 'Telnet port not open in time')
                time.sleep(0.5)
        self.addCleanup(user.close)
        user.read_until(r'Call:\s*$')
        user.send(USER)
        user.read_until(r'Password:\s*$')
        user.send(USER_PW)
        user.read_until(PROMPT % NODE_A)
        return user

    def session(self, user, procs, closed, where) -> TelnetUser:
        """ KOORDINATION>CORE-336: A's node CLI still answers on this telnet session - else (2.127.101: the bye at B
            ends the user's whole telnet session after 'Reconnected') note it and log in again, so the rounds and
            the cancelled setup still run and show their own picture """
        start = len(user.text)
        try:
            user.send('TI')
            user.read_until(PROMPT % NODE_A, 15, start)
            return user
        except (AssertionError, OSError) as ex:
            closed.append((where, str(ex).splitlines()[0][:80]))
        user.close()
        return self.login(procs)

    def connect_b(self, user) -> str:
        """ 'C TNB' until it goes over L4 (routing knows B); -> the text from 'Interlink setup' to B's prompt """
        end = time.monotonic() + ROUTE_WAIT_S
        while True:
            start = len(user.text)
            user.send('C ' + ALIAS_B)
            text = user.read_until(r'Interlink setup|# |Failure|Busy|Invalid|not', 30, start)
            if 'Interlink setup' in text:
                break
            self.assertLess(time.monotonic(), end, 'no L4 route to %s: %r' % (ALIAS_B, text[-400:]))
            time.sleep(3)
        try:
            text = user.read_until(PROMPT % NODE_B, 60, start)
        except AssertionError as ex:
            raise AssertionError('%s\n%s' % (ex, self.log_tails())) from None
        return text[text.index('Interlink setup'):]

    def log_tails(self, lines=40) -> str:
        """ KOORDINATION>CORE-339: the ends of both instances' logs, for a red run on a test host """
        out = []
        for name, where in (('A', self.a), ('B', self.b)):
            for root, _dirs, files in os.walk(where):
                for fname in sorted(files):
                    if not (fname.startswith('run_') or fname.endswith('.log')):
                        continue
                    try:
                        with open(os.path.join(root, fname), errors='replace') as f:
                            tail = f.read().splitlines()[-lines:]
                    except OSError:
                        continue
                    if tail:
                        out.append('--- %s %s\n%s' % (name, fname, '\n'.join(tail)))
        return '\n'.join(out)

    def cancelled_setup(self, user, proc_b):
        proc_b.send_signal(signal.SIGSTOP)
        try:
            start = len(user.text)
            user.send('C ' + ALIAS_B)
            user.read_until(r'Interlink setup', 30, start)
            time.sleep(2)
            cancel = len(user.text)
            user.send('')                   # empty line: the plain cancel of the setup (TNN)
            user.read_until(PROMPT % NODE_A, 30, cancel)
        finally:
            proc_b.send_signal(signal.SIGCONT)
        end = time.monotonic() + LATE_S     # B's late CONNECT ACK, its C-text, the circuit's end
        while time.monotonic() < end:
            user._read_some(1.0)
        after = user.text[cancel:]
        self.assertNotIn('Reconnected', after)
        self.assertNotIn('Connected to', after)
        self.assertNotIn(NODE_B, after)
        self.assertEqual(len(re.findall(PROMPT % NODE_A, after)), 1, after)
        start = len(user.text)              # the node CLI of A still answers
        user.send('TI')
        user.read_until(PROMPT % NODE_A, 30, start)

    def test_connected_line_before_the_peer_text(self):
        self.setup_node(self.a, NODE_A, 'TNA', self.axip_a, NODE_B, self.axip_b)
        self.tool(self.a, '--add-port', 'TELNET,127.0.0.1,%d' % self.telnet)
        self.tool(self.a, '--set-password', USER, '--for', 'telnet', '--password-stdin', stdin=USER_PW + '\n')
        self.setup_node(self.b, NODE_B, ALIAS_B, self.axip_b, NODE_A, self.axip_a)
        procs = [self.start(self.a, 'a'), self.start(self.b, 'b')]
        user = self.login(procs)
        late, closed = [], []
        for n in range(ROUNDS):
            user = self.session(user, procs, closed, 'round %d' % n)
            text = self.connect_b(user)
            if not LINE_FIRST.match(text):
                late.append((n, text[:400]))
            start = len(user.text)
            user.send('B')                  # bye at B: back at A's node
            user.read_until(PROMPT % NODE_A, 60, start)
        user = self.session(user, procs, closed, 'before the cancelled setup')
        try:
            self.cancelled_setup(user, procs[1][0])
            cancel = ''
        except AssertionError as ex:        # CORE-336: reported with the other parts, not in their place
            cancel = str(ex)[:600]
        user.close()
        logs = [self.stop(*p) for p in procs]
        found = dict(late=['%d of %d rounds' % (len(late), ROUNDS)] + late[:1] if late else [], closed=closed,
                     cancelled_setup=cancel)
        self.assertEqual(found, dict(late=[], closed=[], cancelled_setup=''),
                         'late: Connected line after the peer text; closed: telnet session gone after the bye at'
                         ' B; cancelled_setup: B\'s late answer reached the user after the cancel')
        for name, text in zip(('A', 'B'), logs):
            self.assertNotIn('Traceback', text, name)
            self.assertRegex(text, r'Logbook: PoPT_[0-9.]+ beendet', name)


if __name__ == '__main__':
    unittest.main()
