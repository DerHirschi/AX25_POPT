"""
Pi node end to end (KOORDINATION 22.12., after the gaps K1/K3): a NET/ROM node set up only with console tools,
then run headless next to a second throw-away instance it links to over AXIP (loopback).

    A (the Pi node, MD1NOD):  --setup --cli NODE --add-port AXIP  ->  --add-port TELNET  ->  --node on
                              ->  --node-link add MD2NOD (INP over AXIP)  ->  --set-password MD2XYZ --for telnet
    B (the neighbour, MD2NOD): --setup --cli NODE --add-port AXIP  ->  --node on  ->  --node-link add MD1NOD
    both --nogui  ->  Telnet login on A as MD2XYZ  ->  NODES shows B, ROUTES the link connected, L lists it
    ->  restart of A (SIGTERM, start; B keeps running)  ->  the same again by itself  ->  SIGTERM, rc 0

Not part of the normal run (no test_ prefix; starts PoPT twice for up to a few minutes). Start:
    suite.sh tests.e2e_pi_node          pi_suite.sh pi1 tests.e2e_pi_node
Each instance has its own temp folder that looks like an installation (program files linked, an own empty
data/); everything is removed afterwards. Loopback only, ports from 10093. Example values only: calls MD...
"""
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = 'import sys, PoPT\nsys.exit(PoPT.main(sys.argv[1:]))\n'
START_WAIT_S = 90
NODES_WAIT_S = 240          # link up, L3RTT measurement, first broadcast
STOP_WAIT_S = 60
POLL_S = 10
USER, USER_PW = 'MD2XYZ', 'E2e-Telnet-Pw-1'
IAC = 255


def _install(tmp):
    for name in os.listdir(REPO):
        if name in ('data', 'tests') or name.startswith('.'):
            continue
        os.symlink(os.path.join(REPO, name), os.path.join(tmp, name))
    os.makedirs(os.path.join(tmp, 'data'))


def _free(port, kind) -> bool:
    with socket.socket(socket.AF_INET, kind) as sock:
        try:
            sock.bind(('127.0.0.1', port))
        except OSError:
            return False
        return True


def _free_ports(count, low=10093):
    """ count loopback ports free for TCP and UDP """
    ports, port = [], low
    while len(ports) < count:
        if _free(port, socket.SOCK_STREAM) and _free(port, socket.SOCK_DGRAM):
            ports.append(port)
        port += 1
    return ports


def _strip_telnet(data: bytes) -> str:
    """ text without telnet commands (IAC x y / IAC IAC) """
    out, i = bytearray(), 0
    while i < len(data):
        if data[i] == IAC and i + 1 < len(data):
            i += 2 if data[i + 1] == IAC or data[i + 1] < 251 else 3
            continue
        out.append(data[i])
        i += 1
    return out.decode('latin-1').replace('\r', '\n')


class TelnetUser:
    def __init__(self, port):
        self.sock = socket.create_connection(('127.0.0.1', port), timeout=10)
        self.text = ''

    def _read_some(self, wait_s) -> bool:
        """ read what is there within wait_s; False when the server closed """
        self.sock.settimeout(max(0.1, wait_s))
        try:
            data = self.sock.recv(4096)
        except socket.timeout:
            return True
        if not data:
            return False
        self.text += _strip_telnet(data)
        return True

    def read_until(self, pattern, wait_s=20, start=0) -> str:
        end = time.monotonic() + wait_s
        while not re.search(pattern, self.text[start:]):
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f'telnet: {pattern!r} not seen, got:\n{self.text[start:][-2000:]}')
            if not self._read_some(min(left, 1.0)):
                raise AssertionError(f'telnet: closed while waiting for {pattern!r}:\n{self.text[start:][-2000:]}')
        return self.text[start:]

    def send(self, line):
        self.sock.sendall(line.encode('latin-1') + b'\r\n')

    def command(self, line, pattern, wait_s=20) -> str:
        """ send a command; -> the text after it once pattern is in it (and 1 s without more output) """
        start = len(self.text)
        self.send(line)
        self.read_until(pattern, wait_s, start)
        size = -1
        while size != len(self.text):           # let the rest of the answer arrive
            size = len(self.text)
            self._read_some(1.0)
        return self.text[start:]

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux test hosts (POSIX signals)')
class TestPiNodeEndToEnd(unittest.TestCase):

    def setUp(self):
        self.env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', DISPLAY='')
        self.env.pop('POPT_NOGUI', None)
        self.axip_a, self.axip_b, self.telnet = _free_ports(3)
        self.a, self.b = self.instance('a'), self.instance('b')

    def instance(self, name):
        tmp = tempfile.mkdtemp(prefix=f'popt_pinode_{name}_')
        self.addCleanup(lambda: __import__('shutil').rmtree(tmp, ignore_errors=True))
        _install(tmp)
        return tmp

    def tool(self, where, *argv, stdin=None):
        res = subprocess.run([sys.executable, '-c', MAIN] + list(argv), cwd=where, env=self.env,
                             input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, f"{argv}\n{res.stdout[-3000:]}\n{res.stderr[-3000:]}")
        return res.stdout

    def setup_node(self, where, call, alias, axip, peer, peer_axip):
        out = self.tool(where, '--setup', '--call', call, '--name', 'Test', '--locator', 'JO40AA', '--qth', 'Test',
                        '--lang', 'EN', '--cli', 'NODE', '--add-port', f'AXIP,127.0.0.1,{axip},AXIP')
        self.assertIn('Port 0 added', out)
        self.assertIn('NET/ROM node on', self.tool(where, '--node', 'on', '--node-alias', alias))
        out = self.tool(where, '--node-link', 'add', f'{peer},0,I,127.0.0.1,{peer_axip}')
        self.assertIn(f'Link {peer} on port 0 (I) added', out)

    def start(self, where, name):
        log = open(os.path.join(where, f'run_{name}.txt'), 'w+')
        self.addCleanup(log.close)
        proc = subprocess.Popen([sys.executable, '-c', MAIN, '--nogui'], cwd=where, env=self.env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        return proc, log

    def stop(self, proc, log):
        proc.send_signal(signal.SIGTERM)
        rc = proc.wait(STOP_WAIT_S)
        log.seek(0)
        return rc, log.read()

    def wait_telnet(self, procs):
        end = time.monotonic() + START_WAIT_S
        while True:
            for proc, _log in procs:
                self.assertIsNone(proc.poll(), 'PoPT ended by itself')
            try:
                return TelnetUser(self.telnet)
            except OSError:
                self.assertLess(time.monotonic(), end, 'Telnet port not open in time')
                time.sleep(0.5)

    def check_log(self, text, name):
        self.assertNotIn('Traceback', text, name)
        self.assertNotIn('CRITICAL', text, name)
        errors = [line for line in text.splitlines() if ' ERROR ' in line]
        self.assertEqual(errors, [], name)
        self.assertRegex(text, r'Logbook: PoPT_[0-9.]+ beendet')

    def login(self, procs) -> TelnetUser:
        user = self.wait_telnet(procs)
        self.addCleanup(user.close)
        user.read_until(r'Call:\s*$')
        user.send(USER)
        user.read_until(r'Password:\s*$')
        user.send(USER_PW)
        user.read_until(r'(?i)MD1NOD|PIA')           # logged in: the node answers
        return user

    def node_check(self, user, phase):
        """ NODES shows B, ROUTES shows the link to B connected ('conn.'), L lists it; -> seconds it took """
        t0 = time.monotonic()
        end = t0 + NODES_WAIT_S
        while True:
            nodes = user.command('N', r'\S')
            routes = user.command('R', r'\S')
            if 'MD2NOD' in nodes and re.search(r'MD2NOD.*conn\.', routes):
                break
            self.assertLess(time.monotonic(), end, f'{phase}: after {NODES_WAIT_S} s\n{nodes}\n{routes}')
            time.sleep(POLL_S)
        took = time.monotonic() - t0
        links = user.command('L', r'MD2NOD')
        # for the report: what the user saw (no secrets: the password is not echoed)
        print(f'\n=== {phase}: NODES and link after {took:.0f} s ===\n{nodes.strip()}\n{routes.strip()}'
              f'\n{links.strip()}', file=sys.stderr)
        return took

    def test_pi_node_and_restart(self):
        self.setup_node(self.a, 'MD1NOD', 'PIA', self.axip_a, 'MD2NOD', self.axip_b)
        out = self.tool(self.a, '--add-port', f'TELNET,127.0.0.1,{self.telnet}')
        self.assertIn('Port 1 added', out)
        self.assertIn('--for telnet', out)
        self.tool(self.a, '--set-password', USER, '--for', 'telnet', '--password-stdin', stdin=USER_PW + '\n')
        self.setup_node(self.b, 'MD2NOD', 'PIB', self.axip_b, 'MD1NOD', self.axip_a)

        node_a, node_b = self.start(self.a, 'a'), self.start(self.b, 'b')
        results = {}
        try:
            user = self.login([node_a, node_b])
            self.node_check(user, 'first start')
            user.close()
            # restart of the Pi node (like systemctl restart): SIGTERM, start again; B keeps running
            results['A first run'] = self.stop(*node_a)
            node_a = self.start(self.a, 'a2')
            user = self.login([node_a, node_b])
            self.node_check(user, 'after the restart of A')
            user.close()
        finally:
            for name, proc in (('A second run', node_a), ('B', node_b)):
                if name not in results and proc[0].poll() is None:
                    results[name] = self.stop(*proc)
        self.assertEqual(set(results), {'A first run', 'A second run', 'B'})
        for name, (rc, text) in results.items():
            self.assertEqual(rc, 0, f'{name}: {text[-3000:]}')
            self.check_log(text, name)

if __name__ == '__main__':
    unittest.main()
