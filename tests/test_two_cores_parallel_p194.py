"""
PRIO 194 (TESTWACHE-172): two PoPT cores without GUI run at the same time on one computer, each in its own data
directory (cwd) with its own Telnet port and System-Web port.

- both start and both answer: Telnet sends a greeting, the System-Web answers HTTP;
- neither opens a file of the other or a file outside its own data directory and the code (no shared file, no
  shared lock), and neither writes into the code folder;
- no socket between them, no multicast and no MQTT socket, no listener port held by both;
- a third core whose Telnet port is the first one's: the start shows a clear note on its console (stdout/stderr)
  that names the port - a note in the log file only is a finding. The first core goes on.

Linux only (/proc). Calls MD2AAA/MD2BBB/MD2CCC, ports 10093+n on 127.0.0.1. Run time per default ~20 s with the
cores up; POPT_FUNK_P194_SECONDS=600 holds them 10 min (soak).
"""
import glob
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOLD_S = float(os.environ.get('POPT_FUNK_P194_SECONDS', '20') or 20)
BASE = 10093 + 194 * 4 % 1000      # 10093 + n, apart from the other tests' ports


def _free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(('127.0.0.1', port))
            return True
        except OSError:
            return False


def _ports():
    for start in range(BASE, BASE + 400, 8):
        if all(_free(p) for p in range(start, start + 4)):
            return start
    raise unittest.SkipTest('no free test ports')


def _env():
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_NOGUI='1')
    env.pop('DISPLAY', None)
    env.pop('WAYLAND_DISPLAY', None)
    return env


def _tool(cwd, *args):
    res = subprocess.run([sys.executable, os.path.join(REPO, 'PoPT.py'), *args], cwd=cwd, env=_env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
    return res.returncode, res.stdout.decode('utf-8', 'replace')


def _sockets(pid: int) -> list:
    """ [(proto, local (ip, port), remote (ip, port), state)] of the process """
    inodes = set()
    for fd in glob.glob(f'/proc/{pid}/fd/*'):
        try:
            link = os.readlink(fd)
        except OSError:
            continue
        m = re.match(r'socket:\[(\d+)\]', link)
        if m:
            inodes.add(m.group(1))
    out = []
    for proto in ('tcp', 'tcp6', 'udp', 'udp6'):
        try:
            with open(f'/proc/{pid}/net/{proto}') as fh:
                rows = fh.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            f = row.split()
            if len(f) > 9 and f[9] in inodes:
                out.append((proto, _addr(f[1]), _addr(f[2]), f[3]))
    return out


def _addr(text: str):
    ip, port = text.split(':')
    if len(ip) == 8:
        raw = bytes.fromhex(ip)[::-1]
        return socket.inet_ntop(socket.AF_INET, raw), int(port, 16)
    raw = b''.join(bytes.fromhex(ip[i:i + 8])[::-1] for i in range(0, 32, 8))
    return socket.inet_ntop(socket.AF_INET6, raw), int(port, 16)


def _files(pid: int) -> set:
    out = set()
    for fd in glob.glob(f'/proc/{pid}/fd/*'):
        try:
            link = os.readlink(fd)
        except OSError:
            continue
        if link.startswith('/'):
            out.add(link)
    return out


class Core:
    def __init__(self, root, name, call, telnet, web):
        self.cwd = os.path.join(root, name)
        os.makedirs(self.cwd)
        self.call, self.telnet, self.web = call, telnet, web
        self.proc = None
        self.log = os.path.join(root, name + '.out')

    def setup(self, test):
        rc, out = _tool(self.cwd, '--setup', '--call', self.call, '--name', 'Test', '--lang', 'EN', '--cli', 'NODE',
                        '--add-port', f'TELNET,127.0.0.1,{self.telnet}')
        test.assertEqual(0, rc, out[-3000:])
        if self.web:
            rc, out = _tool(self.cwd, '--web', 'sys', 'on', '--web-port', str(self.web), '--web-host', '127.0.0.1')
            test.assertEqual(0, rc, out[-3000:])

    def start(self):
        self.fh = open(self.log, 'wb')
        self.proc = subprocess.Popen([sys.executable, os.path.join(REPO, 'PoPT.py'), '--nogui', '--no-prompt',
                                      '--heartbeat', '0'], cwd=self.cwd, env=_env(), stdin=subprocess.DEVNULL,
                                     stdout=self.fh, stderr=subprocess.STDOUT)

    def output(self) -> str:
        with open(self.log, 'rb') as fh:
            return fh.read().decode('utf-8', 'replace')

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
        if self.proc:
            self.fh.close()


def _wait_port(core, port, timeout=150.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if core.proc.poll() is not None:
            return False
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=2):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def _greeting(port) -> bytes:
    with socket.create_connection(('127.0.0.1', port), timeout=10) as s:
        s.settimeout(10)
        data = b''
        end = time.monotonic() + 10
        while time.monotonic() < end and len(data) < 8:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
        return data


def _http(port):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
    try:
        conn.request('GET', '/')
        return conn.getresponse().status
    finally:
        conn.close()


def _code_snapshot() -> dict:
    out = {}
    for base, dirs, names in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git')]
        for name in names:
            path = os.path.join(base, name)
            try:
                out[path] = os.stat(path).st_mtime_ns
            except OSError:
                pass
    return out


@unittest.skipUnless(sys.platform.startswith('linux') and os.path.isdir('/proc/self/fd'), 'Linux /proc')
class TestTwoCoresParallel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix='p194_')
        p = _ports()
        cls.a = Core(cls.root, 'a', 'MD2AAA', p, p + 1)
        cls.b = Core(cls.root, 'b', 'MD2BBB', p + 2, p + 3)
        cls.cores = [cls.a, cls.b]
        cls.code_before = _code_snapshot()

    @classmethod
    def tearDownClass(cls):
        for core in cls.cores:
            core.stop()
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_two_cores_and_a_port_conflict(self):
        for core in self.cores:
            core.setup(self)
        for core in self.cores:
            core.start()
        for core in self.cores:
            self.assertTrue(_wait_port(core, core.telnet), f'{core.call} Telnet not up:\n{core.output()[-4000:]}')
            self.assertTrue(_wait_port(core, core.web, 60), f'{core.call} System-Web not up:\n{core.output()[-4000:]}')
        t_end = time.monotonic() + HOLD_S
        rounds = 0
        while True:
            rounds += 1
            for core in self.cores:
                with self.subTest(core=core.call, check='alive'):
                    self.assertIsNone(core.proc.poll(), core.output()[-4000:])
                with self.subTest(core=core.call, check='telnet'):
                    self.assertTrue(_greeting(core.telnet), 'no Telnet greeting')
                with self.subTest(core=core.call, check='web'):
                    self.assertLess(_http(core.web), 500)
            self._check_apart()
            if time.monotonic() >= t_end:
                break
            time.sleep(min(30.0, max(0.0, t_end - time.monotonic())))
        print(f'P194 rounds={rounds} hold={HOLD_S:.0f}s', file=sys.stderr)
        self._check_conflict()
        changed = sorted(p for p, m in _code_snapshot().items() if self.code_before.get(p) != m)
        self.assertEqual([], changed, 'a core wrote into the code folder')

    def _check_apart(self):
        socks = {c.call: _sockets(c.proc.pid) for c in self.cores}
        files = {c.call: _files(c.proc.pid) for c in self.cores}
        for core in self.cores:
            other = [c for c in self.cores if c is not core][0]
            mine = os.path.realpath(core.cwd) + os.sep
            outside = sorted(f for f in files[core.call]
                             if not f.startswith(mine) and not f.startswith(REPO + os.sep)
                             and f != os.path.realpath(core.log)             # its console output (the test's file)
                             and not f.startswith(('/dev/', '/proc/', '/sys/', '/usr/', '/lib', sys.prefix)))
            with self.subTest(core=core.call, check='files'):
                self.assertEqual([], outside, 'files outside its own data directory')
                theirs = os.path.realpath(other.cwd) + os.sep
                self.assertEqual([], sorted(f for f in files[core.call] if f.startswith(theirs)))
            listen_other = {s[1][1] for s in socks[other.call] if s[3] == '0A'}
            for proto, local, remote, state in socks[core.call]:
                with self.subTest(core=core.call, sock=(proto, local, remote, state)):
                    if remote[1]:
                        self.assertNotIn(remote[1], listen_other, 'a connection to the other core')
                    self.assertNotIn(remote[1], (1883, 8883), 'an MQTT connection')
                    ip = local[0]
                    self.assertFalse(proto.startswith('udp') and (ip.startswith(('224.', '239.', 'ff'))),
                                     'a multicast socket')
        listen = [{s[1][1] for s in socks[c.call] if s[3] == '0A' or s[0].startswith('udp')} for c in self.cores]
        self.assertEqual(set(), listen[0] & listen[1], f'a port held by both: {socks}')
        print('P194 sockets ' + '; '.join(f'{k}: ' + ','.join(sorted({f"{s[0]}:{s[1][1]}" for s in v
                                                                     if s[3] == "0A" or s[0].startswith("udp")}))
                                          for k, v in socks.items()), file=sys.stderr)

    def _check_conflict(self):
        c = Core(self.root, 'c', 'MD2CCC', self.a.telnet, 0)
        self.cores.append(c)
        rc, setup_out = _tool(c.cwd, '--setup', '--call', c.call, '--name', 'Test', '--lang', 'EN', '--cli', 'NODE',
                              '--add-port', f'TELNET,127.0.0.1,{c.telnet}')
        print('P194 conflict setup: ' + ' | '.join(l for l in setup_out.splitlines() if str(c.telnet) in l),
              file=sys.stderr)
        c.start()
        time.sleep(1)
        end = time.monotonic() + 90
        while time.monotonic() < end and c.proc.poll() is None:
            if re.search(rf'\b{c.telnet}\b', c.output()) and re.search(r'in use|belegt|Could not', c.output()):
                break
            time.sleep(1)
        time.sleep(3)
        out = c.output()
        c.stop()
        hits = [line for line in out.splitlines() if str(c.telnet) in line]
        print('P194 conflict start: ' + ' | '.join(hits)[:1500], file=sys.stderr)
        self.assertTrue(any(re.search(r'in use|belegt|already|Could not', line, re.I) for line in hits),
                        f'no clear note on the console for the port in use:\n{out[-4000:]}')
        self.assertIsNone(self.a.proc.poll(), 'the first core ended')
        self.assertTrue(_greeting(self.a.telnet), 'the first core lost its Telnet port')


if __name__ == '__main__':
    unittest.main()
