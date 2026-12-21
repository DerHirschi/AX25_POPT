"""
E10b (B-0304): long run without GUI, a run for the Pi, NOT part of the suite.

Runs only when named on the command line, e.g. on the Pi through the test runner:
    pi_suite.sh pi2 tests.test_core_headless_soak
or locally:  python3 -m unittest tests.test_core_headless_soak
'discover' skips it. POPT_SOAK_S sets the duration (default 1800 s = 30 min).

What it does, in an empty temporary data directory (nothing on air, nothing into the network):
station MD1ABC with one AXIP port on 127.0.0.1 (free UDP port), PoPT --nogui --heartbeat 1, and
the test sends 2 AX.25 UI frames per second to that port (more than the 2000 frames of the GUI
monitor buffer in 30 min). Checks:
  * PoPT runs the whole time and stops on SIGTERM with exit code 0 within 60 s,
  * one heartbeat line per minute; RSS from minute 5 to the end grows by less than
    max(10 MB, 15 %),
  * no 'buffer full' line (L4), no Traceback, at most a few WARNING/ERROR lines after the start
    (counted from the first heartbeat).
Prints the RSS series and the counts (for the Pi report). Example values only: MD<n>xxx, 127.0.0.1.
"""
import glob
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
if REPO not in sys.path:
    sys.path.insert(0, REPO)

MODULE = 'test_core_headless_soak'
SOAK_S = int(os.environ.get('POPT_SOAK_S', '1800') or 1800)
FRAMES_PER_S = 2
RSS_FROM_S = 300                # RSS baseline after the warm-up
MAX_WARN = 5

BLOCKER = r'''
import sys
class _Block:
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('tkinter', '_tkinter', 'matplotlib', 'tkintermapview'):
            raise ImportError('blocked for test: ' + name)
        return None
sys.meta_path.insert(0, _Block())
'''
MAIN = BLOCKER + r'''
import PoPT
sys.exit(PoPT.main(sys.argv[1:]))
'''

_RSS = re.compile(r'Headless: running .*RSS ([0-9.]+) MB')


def _requested() -> bool:
    """ only when named on the command line (or POPT_SOAK_S is set), never in 'discover' """
    return 'POPT_SOAK_S' in os.environ or any(MODULE in arg for arg in sys.argv[1:])


def _env(level='ERROR'):
    env = dict(os.environ, PYTHONPATH=REPO, PYTHONDONTWRITEBYTECODE='1', POPT_LOG_LEVEL=level)
    env.pop('DISPLAY', None)
    env.pop('POPT_NOGUI', None)
    return env


def _free_udp_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]
    finally:
        sock.close()


def _addr(call: str, ssid: int, last: bool) -> bytes:
    call = call.upper().ljust(6)[:6]
    return bytes(ord(c) << 1 for c in call) + bytes([0x60 | (ssid << 1) | (1 if last else 0)])


def ui_frame(text: str) -> bytes:
    """ AX.25 UI frame MD2XYZ > CQ with CRC as AXIP sends it (crc_x25, low byte first) """
    from ax25 import crc_x25
    data = _addr('CQ', 0, False) + _addr('MD2XYZ', 0, True) + b'\x03\xf0' + text.encode('ascii')
    return data + crc_x25(data).to_bytes(2, 'little')


@unittest.skipUnless(_requested(), 'long run for the Pi: only when named (python -m unittest tests.%s)' % MODULE)
@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only (/proc)')
class TestHeadlessSoak(unittest.TestCase):

    def test_long_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            port = _free_udp_port()
            setup = subprocess.run([sys.executable, '-c', MAIN, '--nogui', '--setup', '--call', 'MD1ABC',
                                    '--lang', 'EN', '--add-port', f'AXIP,127.0.0.1,{port}'],
                                   cwd=tmp, env=_env(), capture_output=True, text=True, timeout=300)
            self.assertEqual(setup.returncode, 0, setup.stdout + setup.stderr)
            proc = subprocess.Popen([sys.executable, '-c', MAIN, '--nogui', '--heartbeat', '1'], cwd=tmp,
                                    env=_env('INFO'), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
            sent = 0
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                t0 = time.monotonic()
                while time.monotonic() - t0 < SOAK_S:
                    self.assertIsNone(proc.poll(), f'PoPT ended early (rc {proc.returncode})')
                    sock.sendto(ui_frame(f'soak {sent}'), ('127.0.0.1', port))
                    sent += 1
                    time.sleep(1.0 / FRAMES_PER_S)
                sock.close()
                proc.send_signal(signal.SIGTERM)
                t_stop = time.monotonic()
                rc = proc.wait(timeout=60)
                stop_s = time.monotonic() - t_stop
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=30)
            log = ''
            for path in sorted(glob.glob(os.path.join(tmp, 'data', 'logs', 'popt*.log*'))):
                with open(path, encoding='utf-8', errors='replace') as f:
                    log += f.read()
        self.check(log, rc, stop_s, sent)

    def check(self, log: str, rc, stop_s, sent):
        lines = log.splitlines()
        beats = [(n, float(m.group(1))) for n, m in enumerate(_RSS.search(x) for x in lines) if m]
        first = beats[0][0] if beats else len(lines)
        # after the first heartbeat: the start of a fresh data directory warns about missing files, GPIO ...
        warn = [x for x in lines[first:] if ' WARNING ' in x or ' ERROR ' in x or ' CRITICAL ' in x]
        rss = [r for _n, r in beats]
        minutes = SOAK_S // 60
        base = rss[min(len(rss) - 1, RSS_FROM_S // 60)] if rss else None
        print(f'\n[soak] {SOAK_S} s, {sent} frames sent, rc {rc}, stop {stop_s:.1f} s, '
              f'{len(beats)} heartbeats, {len(warn)} WARNING/ERROR lines after the start')
        print('[soak] RSS MB per minute: ' + ', '.join(f'{r:g}' for r in rss))
        for line in warn[:20]:
            print('[soak] ' + line[:200])
        self.assertEqual(rc, 0)
        self.assertLess(stop_s, 60)
        self.assertGreaterEqual(len(beats), minutes - 2)
        self.assertNotIn('Traceback', log)
        self.assertFalse([x for x in lines if 'buffer full' in x], 'GUI monitor buffer filled without GUI (L4)')
        self.assertLessEqual(len(warn), MAX_WARN)
        if base is not None and len(rss) > RSS_FROM_S // 60 + 1:
            limit = max(10.0, base * 0.15)
            self.assertLess(rss[-1] - base, limit, f'RSS grew from {base} to {rss[-1]} MB')


class TestFrame(unittest.TestCase):
    """ the frame builder of the long run (always runs, cheap) """

    def test_ui_frame_passes_the_axip_crc_check(self):
        from ax25 import crc_x25
        frame = ui_frame('soak 1')
        data, crc = frame[:-2], frame[-2:]
        self.assertEqual(int.from_bytes(crc, 'little'), crc_x25(data))
        self.assertEqual(data[14:16], b'\x03\xf0')
        self.assertEqual(data[13] & 1, 1)               # end of the address field after the source

    def test_not_in_discover(self):
        argv = sys.argv
        try:
            sys.argv = ['python3 -m unittest', 'discover', '-s', 'tests']
            env = os.environ.pop('POPT_SOAK_S', None)
            self.assertFalse(_requested())
            sys.argv = ['python3 -m unittest', 'tests.' + MODULE]
            self.assertTrue(_requested())
        finally:
            sys.argv = argv
            if env is not None:
                os.environ['POPT_SOAK_S'] = env


if __name__ == '__main__':
    unittest.main()
