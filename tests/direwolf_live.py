"""
A real Dire Wolf for integration tests (R41, shared with DEV-AX25). Not a test module itself.

No radio: audio in is stdin (nothing is fed unless a test does), audio out is the ALSA null device,
no PTT, no beacon, no digipeater, no IGate. KISS TCP on a free loopback port only (Dire Wolf takes
1024..49151), its default port 8001 is switched off. With pty=True Dire Wolf also makes a virtual
KISS TNC; take its path from DireWolfLive.pty (from the log line), never the fixed /tmp/kisstnc
symlink (parallel runs). Each instance has its own config in its own temp folder.

Use:  @unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)  and  dw = DireWolfLive(channels=2); addCleanup(dw.close)
"""
import os
import random
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time

HOST = '127.0.0.1'
DIREWOLF = shutil.which('direwolf')
HAS_DIREWOLF = DIREWOLF is not None
NO_DIREWOLF = 'needs Dire Wolf (direwolf in PATH); it is never installed by the tests'

# "KISS protocol set TXDELAY = 30 (*10mS units = 300 mS), chan 0"
KISS_SET = re.compile(r'KISS protocol set (\w+) = (\d+).*chan (\d+)')


def free_kiss_port() -> int:
    """ a free loopback port Dire Wolf accepts (1024..49151, not the ephemeral range) """
    for _ in range(200):
        port = random.randint(20000, 40000)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind((HOST, port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError('no free port for Dire Wolf')


def make_conf(kiss_port: int, channels: int = 1, extra: str = '') -> str:
    lines = ['# test Dire Wolf: no radio, no PTT, no beacon, no digipeater, no IGate',
             'ADEVICE stdin null', f'ACHANNELS {channels}']
    for ch in range(channels):
        lines += [f'CHANNEL {ch}', f'MYCALL MD{ch + 1}DW', 'MODEM 1200']
    lines += ['AGWPORT 0', 'KISSPORT 0', f'KISSPORT {kiss_port}']
    return '\n'.join(lines) + '\n' + extra


class DireWolfLive:
    def __init__(self, channels: int = 1, pty: bool = False, kiss_port: int = 0, extra_conf: str = '',
                 timeout: float = 15.0):
        self.kiss_port = kiss_port or free_kiss_port()
        self.dir = tempfile.mkdtemp(prefix='popt_dw_')
        with open(os.path.join(self.dir, 'dw.conf'), 'w') as f:
            f.write(make_conf(self.kiss_port, channels, extra_conf))
        self.lines = []
        self._lock = threading.Lock()
        args = [DIREWOLF, '-c', 'dw.conf', '-t', '0'] + (['-p'] if pty else [])
        self.proc = subprocess.Popen(args, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)
        self._th = threading.Thread(target=self._read, name='direwolf-live', daemon=True)
        self._th.start()
        self.pty = None
        ready = f'Ready to accept KISS TCP client application 0 on port {self.kiss_port}'
        ok = self.wait_for(ready, timeout)
        if ok and pty:
            ok = self.wait_for('Virtual KISS TNC is available on', timeout)
            self.pty = next(line.split(' on ', 1)[1].strip() for line in self.snapshot()
                            if 'Virtual KISS TNC is available on' in line)
        if not ok:
            self.close()
            raise RuntimeError(f'Dire Wolf did not start: {self.snapshot()[-10:]}')

    def _read(self):
        for raw in self.proc.stdout:
            with self._lock:
                self.lines.append(raw.decode('utf-8', 'replace').rstrip())

    def snapshot(self) -> list:
        with self._lock:
            return list(self.lines)

    def mark(self) -> int:
        """ position in the log; pass it as since= to look only at what came later """
        with self._lock:
            return len(self.lines)

    def count(self, text: str, since: int = 0) -> int:
        return sum(1 for line in self.snapshot()[since:] if text in line)

    def wait_for(self, text: str, timeout: float = 10.0, n: int = 1, since: int = 0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.count(text, since) >= n:
                return True
            if self.proc.poll() is not None:
                time.sleep(0.1)
                return self.count(text, since) >= n
            time.sleep(0.02)
        return False

    def kiss_sets(self, since: int = 0) -> list:
        """ [(name, value, channel), ...] of Dire Wolf's 'KISS protocol set' lines, value/channel as int """
        res = []
        for line in self.snapshot()[since:]:
            m = KISS_SET.search(line)
            if m:
                res.append((m.group(1), int(m.group(2)), int(m.group(3))))
        return res

    def wait_kiss_sets(self, n: int, since: int = 0, timeout: float = 10.0) -> list:
        """ waits for n parameter lines (the event, not a time), then returns all of them since 'since' """
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(self.kiss_sets(since)) < n:
            if self.proc.poll() is not None:
                break
            time.sleep(0.02)
        return self.kiss_sets(since)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        self._th.join(2)
        for stream in (self.proc.stdout, self.proc.stdin):
            try:
                stream.close()
            except OSError:
                pass        # already closed by the ended process: nothing left to free
        shutil.rmtree(self.dir, ignore_errors=True)
