"""
A real Dire Wolf for integration tests (R41, shared with DEV-AX25). Not a test module itself.

No radio: audio in is stdin (nothing is fed unless a test does), audio out is the ALSA null device,
no PTT, no beacon, no digipeater, no IGate. KISS TCP on a free loopback port only (Dire Wolf takes
1024..49151), its default port 8001 is switched off. With pty=True Dire Wolf also makes a virtual
KISS TNC; take its path from DireWolfLive.pty (from the log line), never the fixed /tmp/kisstnc
symlink (parallel runs). Each instance has its own config in its own temp folder.

Use:  @unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)  and  dw = DireWolfLive(channels=2); addCleanup(dw.close)
"""
import array
import os
import random
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time

try:
    import fcntl
except ImportError:     # Windows: no FIFOs either, DireWolfNet is skipped (HAS_AIR)
    fcntl = None

HOST = '127.0.0.1'
DIREWOLF = shutil.which('direwolf')
HAS_DIREWOLF = DIREWOLF is not None
NO_DIREWOLF = 'needs Dire Wolf (direwolf in PATH); it is never installed by the tests'

# 1.7: "KISS protocol set TXDELAY = 30 (*10mS units = 300 mS), chan 0"; newer versions say "port 0"
# (the KISS port nibble) instead of "chan 0"
KISS_SET = re.compile(r'KISS protocol set (\w+) = (\d+).*(?:chan|port) (\d+)')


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


def make_conf(kiss_port: int, channels: int = 1, extra: str = '', audio_out: str = 'null', calls=None) -> str:
    lines = ['# test Dire Wolf: no radio, no PTT, no beacon, no IGate',
             f'ADEVICE stdin {audio_out}', f'ACHANNELS {channels}']
    for ch in range(channels):
        call = calls[ch] if calls else f'MD{ch + 1}DW'
        lines += [f'CHANNEL {ch}', f'MYCALL {call}', 'MODEM 1200']
    lines += ['AGWPORT 0', 'KISSPORT 0', f'KISSPORT {kiss_port}']
    return '\n'.join(lines) + '\n' + extra


class DireWolfLive:
    def __init__(self, channels: int = 1, pty: bool = False, kiss_port: int = 0, extra_conf: str = '',
                 timeout: float = 15.0, audio_out: str = 'null', calls=None, env=None, workdir: str = '',
                 extra_args=()):
        self.kiss_port = kiss_port or free_kiss_port()
        self._own_dir = not workdir
        self.dir = workdir or tempfile.mkdtemp(prefix='popt_dw_')
        with open(os.path.join(self.dir, 'dw.conf'), 'w') as f:
            f.write(make_conf(self.kiss_port, channels, extra_conf, audio_out, calls))
        self.lines = []
        self.times = []         # time.monotonic() of each line (when it was read)
        self._lock = threading.Lock()
        args = [DIREWOLF, '-c', 'dw.conf', '-t', '0'] + (['-p'] if pty else []) + list(extra_args)
        self.proc = subprocess.Popen(args, cwd=self.dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=env)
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
                self.times.append(time.monotonic())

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
        if self._own_dir:
            shutil.rmtree(self.dir, ignore_errors=True)


ALSA_CONF = """# one test Dire Wolf's transmit audio: raw samples into a FIFO (ALSA file plugin), no sound card
pcm.poptair {{
    type file
    slave.pcm "null"
    file "{fifo}"
    format "raw"
}}
"""
SYSTEM_ALSA_CONF = '/usr/share/alsa/alsa.conf'
F_SETPIPE_SZ = getattr(fcntl, 'F_SETPIPE_SZ', 1031)      # Linux; the name exists from Python 3.10
BYTES_PER_S = 44100 * 2         # Dire Wolf default: 44100 samples/s, 16 bit, mono
HAS_AIR = HAS_DIREWOLF and fcntl is not None and os.path.exists(SYSTEM_ALSA_CONF) and hasattr(os, 'mkfifo')
NO_AIR = 'needs Dire Wolf, ALSA (alsa.conf) and FIFOs'


class DireWolfNet:
    """ Several Dire Wolf instances on one simulated radio channel ("air"), no sound card, no radio:
        each instance writes its transmit audio through the ALSA file plugin into a FIFO; a mixer thread
        gives every instance a continuous audio input (stdin) in real time (44100 samples/s, 20 ms steps):
        the sum of what the others send, silence when nobody sends (Dire Wolf needs the running input
        for its carrier detect, else it waits for a free channel forever). Two that send at once garble
        each other, like on a real channel.
        calls: one MYCALL per instance (MD<n>xxx); digi: indexes of instances that digipeat (path 'via
        <their call>' or WIDE1-1): DIGIPEAT for UI (APRS) frames, CDIGIPEAT for connected mode frames
        (SABM, I, RR ...; DIGIPEAT alone repeats no connected mode frame).
        net.dw[i].kiss_port is the KISS TCP port of instance i.
        The mixer reads the transmit FIFOs itself, only as fast as it plays them (the small full FIFO holds
        Dire Wolf's audio write back, so its own idea of the end of sending is real, like a sound card). A
        step that is not complete yet is waited for (TOPUP_S), never filled with silence: a gap inside a
        transmission breaks its frame (seen under load with a separate reader thread, B lost a frame).
        A slow host stretches the air time instead (stats: steps late, top-up waits). """
    STEP = BYTES_PER_S // 50            # 20 ms of audio
    TOPUP_S = 0.04                      # wait for the rest of a started step (the end of a transmission: once)

    def __init__(self, calls=('MD1DW', 'MD9DW'), digi=(), extra_conf: str = '', extra_args=()):
        self.dir = tempfile.mkdtemp(prefix='popt_dwnet_')
        self.dw = []
        self._tx = []                   # per instance: bytes it sent and the others did not hear yet
        self._fds = []                  # per instance: read end of its transmit FIFO (mixer thread only)
        self.stats = dict(steps=0, late=0, topup=0, short=0)    # short: a step played with less than STEP
        self._threads = []
        self._closing = threading.Event()
        try:
            for i, call in enumerate(calls):
                work = os.path.join(self.dir, f'dw{i}')
                os.mkdir(work)
                fifo = os.path.join(work, 'tx.raw')
                os.mkfifo(fifo)
                with open(os.path.join(work, 'asound.conf'), 'w') as f:
                    f.write(ALSA_CONF.format(fifo=fifo))
                env = dict(os.environ, ALSA_CONFIG_PATH=SYSTEM_ALSA_CONF + ':' + os.path.join(work, 'asound.conf'))
                self._tx.append(bytearray())
                # Dire Wolf opens its audio out (the FIFO) at start: the reader must be there first. Non-blocking,
                # so the open does not wait for the writer and an empty FIFO does not block the mixer
                fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
                self._fds.append(fd)
                try:
                    fcntl.fcntl(fd, F_SETPIPE_SZ, 4096)     # small pipe: little audio in flight
                except OSError:
                    pass        # not Linux or not allowed: a larger pipe, sending ends up to ~0.7 s early
                extra = extra_conf + ('DIGIPEAT 0 0 ^WIDE[12]-[12]$ ^NOALIAS$\nCDIGIPEAT 0 0\n'
                                      if i in digi else '')
                self.dw.append(DireWolfLive(audio_out='poptair', calls=[call], env=env, workdir=work,
                                            extra_conf=extra, extra_args=extra_args))
            self._start(self._mix, (), 'dw-air-mix')
        except Exception:
            self.close()
            raise

    def _start(self, target, args, name):
        th = threading.Thread(target=target, args=args, name=name, daemon=True)
        th.start()
        self._threads.append(th)

    def _fill(self, src: int):
        """ the transmit FIFO of src into its buffer, up to one step (non-blocking) """
        buf = self._tx[src]
        while len(buf) < self.STEP:
            try:
                data = os.read(self._fds[src], self.STEP - len(buf))
            except BlockingIOError:
                return                              # nothing more just now
            except OSError:
                return                              # closing
            if not data:
                return                              # no writer (not opened yet, or Dire Wolf ended)
            buf += data

    def _mix(self):
        silence = bytes(self.STEP)
        nxt = time.monotonic()
        while not self._closing.is_set():
            for src in range(len(self._tx)):
                self._fill(src)
            started = [src for src, buf in enumerate(self._tx) if 0 < len(buf) < self.STEP]
            if started:
                self.stats['topup'] += 1
                end = time.monotonic() + self.TOPUP_S
                while started and time.monotonic() < end and not self._closing.is_set():
                    time.sleep(0.002)
                    for src in started:
                        self._fill(src)
                    started = [src for src in started if len(self._tx[src]) < self.STEP]
                self.stats['short'] += len(started)     # the end of a transmission (or a very slow host)
            parts = []
            for buf in self._tx:
                n = min(len(buf), self.STEP) & ~1
                parts.append(bytes(buf[:n]))
                del buf[:n]
            for i, dw in enumerate(self.dw):
                heard = [p for j, p in enumerate(parts) if j != i and p]
                out = silence if not heard else self._sum(heard)
                try:
                    dw.proc.stdin.write(out)
                    dw.proc.stdin.flush()
                except (OSError, ValueError):
                    continue                       # that instance is ending: the others go on
            self.stats['steps'] += 1
            nxt += self.STEP / BYTES_PER_S
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            else:
                self.stats['late'] += 1
                nxt = time.monotonic()             # fell behind (slow host): no catching up in a burst

    def _sum(self, parts: list) -> bytes:
        if len(parts) == 1:                         # one sender (the usual case): as it is, padded to a step
            return parts[0] + bytes(self.STEP - len(parts[0]))
        acc = array.array('h', bytes(self.STEP))
        for part in parts:
            samples = array.array('h', part)
            for k, v in enumerate(samples):
                acc[k] = max(-32768, min(32767, acc[k] + v))
        return acc.tobytes()

    def close(self):
        self._closing.set()
        for dw in self.dw:
            dw.close()
        for th in self._threads:
            th.join(2)
        for fd in self._fds:
            try:
                os.close(fd)
            except OSError:
                pass        # already closed
        shutil.rmtree(self.dir, ignore_errors=True)
