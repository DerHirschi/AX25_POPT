"""
Headless end to end (KOORDINATION, R42): a new station set up and run only with console tools, no GUI.

    --setup --cli NODE --add-port KISSTCP  ->  --extproc  ->  --web sys on  ->  --web gui on  ->  --set-password
    --for web  ->  --set-level  ->  start with --nogui  ->  System-Web answers, the remote GUI listener takes TCP
    ->  SIGTERM  ->  rc 0, nothing left over
(--web gui: gap audit R67, the remote GUI listener had no headless way; another host without TLS is refused.)

Variant: --extproc with --dw-autostart: PoPT starts the (fake) Dire Wolf and stops it again on SIGTERM.

Not part of the normal run (no test_ prefix; starts PoPT several times, about a minute). Start:
    suite.sh tests.e2e_headless
    python3 -m unittest tests.e2e_headless          (short local check, Linux only)

Each test has its own temp folder that looks like an installation (program files linked, an own empty data/).
Ports are free loopback ports chosen at the start. Example values only: calls MD..., loopback.
"""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = 'import sys, PoPT\nsys.exit(PoPT.main(sys.argv[1:]))\n'
START_WAIT_S = 90
STOP_WAIT_S = 60
# log lines on ERROR that this flow expects: the fake Dire Wolf never opens its KISS port
EXPECTED_ERRORS = ("instance 'dw-port0' is not running and has no autostart", "instance 'dw-port0' not ready")


def _install(tmp):
    for name in os.listdir(REPO):
        if name in ('data', 'tests') or name.startswith('.'):
            continue
        os.symlink(os.path.join(REPO, name), os.path.join(tmp, name))
    os.makedirs(os.path.join(tmp, 'data'))


def _free_port(low=10093, high=49151):
    """ a free loopback TCP port in Dire Wolf's range (1024-49151) """
    for port in range(low, high):
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no free port')


def _gone(pid) -> bool:
    try:
        with open(f'/proc/{pid}/status') as f:
            return any(line.startswith('State:') and 'Z' in line for line in f)
    except OSError:
        return True


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux test hosts (POSIX signals, /proc)')
class TestHeadlessEndToEnd(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_e2e_')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.tmp, ignore_errors=True))
        _install(self.tmp)
        self.kiss = _free_port()
        self.web = _free_port(self.kiss + 1)
        self.gui = _free_port(self.web + 1)
        self.pidfile = os.path.join(self.tmp, 'dw.pid')
        self.exe = os.path.join(self.tmp, 'direwolf-fake')
        with open(self.exe, 'w') as f:
            f.write(f'#!/bin/sh\necho $$ > {self.pidfile}\nexec sleep 600\n')
        os.chmod(self.exe, 0o755)
        self.env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', DISPLAY='')
        self.env.pop('POPT_NOGUI', None)

    def tool(self, *argv, stdin=None):
        res = subprocess.run([sys.executable, '-c', MAIN] + list(argv), cwd=self.tmp, env=self.env,
                             input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, f"{argv}\n{res.stdout[-3000:]}\n{res.stderr[-3000:]}")
        return res.stdout

    def setup_station(self, autostart=False):
        out = self.tool('--setup', '--call', 'MD1ABC', '--name', 'Test', '--locator', 'JO40AA', '--qth', 'Test',
                        '--lang', 'EN', '--cli', 'NODE', '--add-port', f'KISSTCP,127.0.0.1,{self.kiss},VHF')
        self.assertIn('Port 0 added', out)
        argv = ['--extproc', '0', '--dw-exe', self.exe, '--yes'] + (['--dw-autostart'] if autostart else [])
        self.assertIn("Dire Wolf 'dw-port0' added for port 0", self.tool(*argv))
        self.assertIn('System-Web on', self.tool('--web', 'sys', 'on', '--web-port', str(self.web)))
        res = subprocess.run([sys.executable, '-c', MAIN, '--web', 'gui', 'on', '--web-host', '0.0.0.0'],
                             cwd=self.tmp, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=120)
        # N199 / KOORDINATION>WEB-68 (user 29.12.): outside loopback without TLS is allowed with the clear text
        # warning (was rc 2); the station audits a login from a public source (gui_plain_public)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('warning: without TLS', res.stdout)
        self.assertIn(f'Remote GUI on: 127.0.0.1:{self.gui}',
                      self.tool('--web', 'gui', 'on', '--web-host', '127.0.0.1', '--web-port', str(self.gui)))
        self.assertIn('web password for MD1ABC set',
                      self.tool('--set-password', 'MD1ABC', '--for', 'web', '--role', 'admin', '--password-stdin',
                                stdin='E2e-Test-Passwort-1\n'))
        self.assertIn('Rights level of MD2ABC: admin', self.tool('--set-level', 'MD2ABC', 'admin'))

    def run_popt(self, until):
        """ start --nogui, wait for until(), SIGTERM; -> (rc, log text, seconds for the stop) """
        log = open(os.path.join(self.tmp, 'run.txt'), 'w+')
        self.addCleanup(log.close)
        proc = subprocess.Popen([sys.executable, '-c', MAIN, '--nogui'], cwd=self.tmp, env=self.env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        end = time.monotonic() + START_WAIT_S
        while not until():
            self.assertIsNone(proc.poll(), 'PoPT ended by itself')
            self.assertLess(time.monotonic(), end, 'PoPT not ready in time')
            time.sleep(0.5)
        t0 = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        rc = proc.wait(STOP_WAIT_S)
        log.seek(0)
        return rc, log.read(), time.monotonic() - t0

    def web_answers(self) -> bool:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{self.web}/', timeout=3) as res:
                return res.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def gui_listens(self) -> bool:
        try:
            with socket.create_connection(('127.0.0.1', self.gui), timeout=3):
                return True
        except OSError:
            return False

    def check_log(self, text):
        self.assertNotIn('Traceback', text)
        self.assertNotIn('CRITICAL', text)
        errors = [line for line in text.splitlines() if ' ERROR ' in line
                  and not any(expected in line for expected in EXPECTED_ERRORS)]
        self.assertEqual(errors, [])
        self.assertRegex(text, r'Logbook: PoPT_[0-9.]+ beendet')        # the clean end (logbook, any log level)

    def test_manual_dire_wolf(self):
        self.setup_station()
        rc, text, stop_s = self.run_popt(lambda: self.web_answers() and self.gui_listens())
        self.assertEqual(rc, 0, text[-3000:])
        self.assertLess(stop_s, 30)
        self.assertFalse(os.path.exists(self.pidfile))           # without autostart nothing started it
        self.check_log(text)

    def test_autostart_dire_wolf_ends_with_popt(self):
        self.setup_station(autostart=True)
        rc, text, _stop_s = self.run_popt(lambda: self.web_answers() and os.path.exists(self.pidfile))
        self.assertEqual(rc, 0, text[-3000:])
        with open(self.pidfile) as f:
            pid = int(f.read().strip())
        end = time.monotonic() + 10
        while not _gone(pid) and time.monotonic() < end:
            time.sleep(0.2)
        self.assertTrue(_gone(pid), 'Dire Wolf still running after PoPT stopped')
        self.check_log(text)


if __name__ == '__main__':
    unittest.main()
