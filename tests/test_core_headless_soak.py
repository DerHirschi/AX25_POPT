"""
E10b (B-0304): run without GUI under steady frame load.

Two forms (KOORDINATION>CORE-87, user 24.12.: no test module longer than 5 min in a block):
- short (default, part of the suite, about 2 min): SHORT_S seconds at SHORT_FPS frames per second - more
  than the 2000 frames of the GUI monitor buffer, so the buffer limits are hit as in the long run. RSS is
  sampled by the test from /proc/<pid>/status every RSS_EVERY_S seconds: from RSS_FROM_SHORT_S to the end it
  grows by less than max(10 MB, 15 %).
- long (release check, the Pi): POPT_SOAK_LONG=1, POPT_SOAK_S seconds (default 1800 = 30 min) at 2 frames
  per second, as before, e.g.  POPT_SOAK_LONG=1 pi_suite.sh pi2 tests.test_core_headless_soak
  The RSS baseline is minute 5 there.

What it does, in an empty temporary data directory (nothing on air, nothing into the network):
station MD1ABC with one AXIP port on 127.0.0.1 (free UDP port), PoPT --nogui --heartbeat 1, and the test
sends AX.25 UI frames to that port. Checks:
  * PoPT runs the whole time and stops on SIGTERM with exit code 0 within 60 s,
  * heartbeat lines (one per minute), RSS growth as above,
  * no 'buffer full' line (L4), no Traceback, at most a few WARNING/ERROR lines after the start
    (counted from the first heartbeat).
What the short form does not see: slow leaks below ~10 MB per 30 min and anything that needs more than two
minutes (minute timers, hourly cleanups) - that is the long form's job before a release.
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
LONG = os.environ.get('POPT_SOAK_LONG', '') == '1'
SHORT_S = 110                   # the regular run: module about 2 min (setup and stop included)
SHORT_FPS = 25                  # 2750 frames: past the 2000 of the GUI monitor buffer
SOAK_S = int(os.environ.get('POPT_SOAK_S', '1800') or 1800) if LONG else SHORT_S
FRAMES_PER_S = 2 if LONG else SHORT_FPS
RSS_FROM_S = 300                # long form: RSS baseline after the warm-up (heartbeat of minute 5)
RSS_FROM_SHORT_S = 40           # short form: baseline sample from /proc after the warm-up
RSS_EVERY_S = 5.0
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


def _rss_mb(pid):
    """ VmRSS of a process in MB from /proc (None when it is gone) """
    try:
        with open(f'/proc/{pid}/status', encoding='ascii', errors='replace') as f:
            for line in f:
                if line.startswith('VmRSS:'):
                    return int(line.split()[1]) / 1024.0
    except (OSError, ValueError, IndexError):
        return None
    return None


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
            self.rss_samples = []           # (seconds since start, MB) from /proc
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                t0 = time.monotonic()
                next_rss = t0
                while time.monotonic() - t0 < SOAK_S:
                    self.assertIsNone(proc.poll(), f'PoPT ended early (rc {proc.returncode})')
                    sock.sendto(ui_frame(f'soak {sent}'), ('127.0.0.1', port))
                    sent += 1
                    now = time.monotonic()
                    if now >= next_rss:
                        rss = _rss_mb(proc.pid)
                        if rss is not None:
                            self.rss_samples.append((now - t0, rss))
                        next_rss = now + RSS_EVERY_S
                    time.sleep(max(0.0, t0 + sent / FRAMES_PER_S - time.monotonic()))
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
        self.assertGreaterEqual(len(beats), max(1, minutes - 2))
        self.assertGreaterEqual(sent, SOAK_S * FRAMES_PER_S * 0.9, 'the test could not keep the frame rate')
        self.assertNotIn('Traceback', log)
        self.assertFalse([x for x in lines if 'buffer full' in x], 'GUI monitor buffer filled without GUI (L4)')
        self.assertLessEqual(len(warn), MAX_WARN)
        if LONG:
            if base is not None and len(rss) > RSS_FROM_S // 60 + 1:
                limit = max(10.0, base * 0.15)
                self.assertLess(rss[-1] - base, limit, f'RSS grew from {base} to {rss[-1]} MB')
            return
        samples = getattr(self, 'rss_samples', [])
        print('[soak] RSS MB from /proc: ' + ', '.join(f'{t:.0f}s {r:.1f}' for t, r in samples))
        after = [r for t, r in samples if t >= RSS_FROM_SHORT_S]
        self.assertGreaterEqual(len(after), 2, 'too few RSS samples after the warm-up')
        limit = max(10.0, after[0] * 0.15)
        self.assertLess(after[-1] - after[0], limit, f'RSS grew from {after[0]:.1f} to {after[-1]:.1f} MB')


class TestFrame(unittest.TestCase):
    """ the frame builder of the long run (always runs, cheap) """

    def test_ui_frame_passes_the_axip_crc_check(self):
        from ax25 import crc_x25
        frame = ui_frame('soak 1')
        data, crc = frame[:-2], frame[-2:]
        self.assertEqual(int.from_bytes(crc, 'little'), crc_x25(data))
        self.assertEqual(data[14:16], b'\x03\xf0')
        self.assertEqual(data[13] & 1, 1)               # end of the address field after the source

    def test_short_by_default(self):
        """ KOORDINATION>CORE-87: the regular run stays short; the 30 min only with POPT_SOAK_LONG=1 """
        if LONG:
            self.skipTest('long form requested')
        self.assertLessEqual(SOAK_S, 120)
        self.assertGreater(SOAK_S * FRAMES_PER_S, 2000)         # past the GUI monitor buffer, as the long run

    @unittest.skipIf(LONG, 'short form only')
    def test_counter_check_rss_growth_fails(self):
        """ the check of the short form fails on growth after the warm-up and passes when it stays """
        log = '2026 INFO Headless: running 1 min, RSS 80 MB\n'
        run = TestHeadlessSoak('test_long_run')
        run.rss_samples = [(5.0, 78.0), (RSS_FROM_SHORT_S, 78.5), (SHORT_S - 5, 79.5)]
        run.check(log, 0, 1.0, SOAK_S * FRAMES_PER_S)
        run.rss_samples = [(5.0, 78.0), (RSS_FROM_SHORT_S, 78.5), (SHORT_S - 5, 95.0)]
        with self.assertRaises(AssertionError):
            run.check(log, 0, 1.0, SOAK_S * FRAMES_PER_S)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux only (/proc)')
    def test_rss_from_proc(self):
        self.assertGreater(_rss_mb(os.getpid()), 1.0)
        self.assertIsNone(_rss_mb(2 ** 22 + 12345))


if __name__ == '__main__':
    unittest.main()
