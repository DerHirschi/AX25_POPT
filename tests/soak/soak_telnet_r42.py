"""
Telnet port soak (KOORDINATION>TELNET, R42, after the _port_thread find): the real port thread (port_tasker),
the real TelnetServer and security hook, many clients at once for about an hour - logins, CLI commands, BYE and
QUIT, connections that vanish (RST, FIN, during the login), the same call twice, floods without reading, PRP
frames and binary data over Telnet.

Not part of the normal run (tests/soak/: no package, discover never finds it; TESTWACHE-113). Start:
    suite.sh tests.soak.soak_telnet_r42                     (ws; SOAK_MINUTES default 62)
    SOAK_MINUTES=2 python3 -m unittest tests.soak.soak_telnet_r42  (short local check)

Every QUIET_EVERY seconds the clients pause; then the port must be empty (no session, virtual station, reserved
call, AX.25 connection, pending job) and threads and file descriptors must be back at the start values. During
the load: the port loop must never stand still (watchdog) and every command must get its answer (no hang).

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import gc
import os
import random
import shutil
import socket
import struct
import tempfile
import threading
import time
import tracemalloc
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetServer
from core.qso_store import QsoStore
from fnc.crc_fnc import crc16_ccitt
from prp.prp_const import PRP_FLAG, PRP_OPT_ESC_CLI, PRP_OPT_20, PRP_OPT_LOGIN_REQ
from prp.prp_dec_fnc import pack_6bit_int_and_bool
from tests.test_telnet_port import setup_popt_cfg, make_handler, NODE

MINUTES = float(os.environ.get('SOAK_MINUTES', 62))
QUIET_EVERY = min(600.0, max(30.0, MINUTES * 60 / 6))
WORKERS = 30
PORT_ID = 6
ANSWER_TIMEOUT = 30.0          # an answer later than this is a hang
FLOOD_TIMEOUT = 180.0          # after 10..40 commands at once: the answers of all before the last one
WATCHDOG_MAX = 10.0            # the port loop may not stand still longer
TRACE_LEAK_MB = 10.0      # TESTWACHE-121: the leak bound (tracemalloc, Python heap)
RSS_INFO_MB = 150.0       # RSS growth after warm-up: only a wide bound (allocator, tracemalloc's own memory)
TRACE = os.environ.get('SOAK_TRACE', '1') != '0'     # tracemalloc: growth by code line, warm-up -> end
TRACE_TOP = 25
LINE_SPECIAL = {0x00, 0x08, 0x0A, 0x0D, 0x7F, 0xFF}     # bytes the line editor/decoder does not pass through


def open_fds() -> int:
    try:
        return len(os.listdir('/proc/self/fd'))
    except OSError:
        return -1


def malloc_trim():
    """ TESTWACHE-121: glibc keeps freed memory in its arenas (36 threads here) - give it back to the system before
    an RSS reading, else the reading shows the allocator, not the program. Nothing elsewhere (macOS, musl) """
    try:
        import ctypes
        ctypes.CDLL('libc.so.6').malloc_trim(0)
    except (OSError, AttributeError):
        pass


def rss_mb() -> float:
    gc.collect()
    malloc_trim()
    try:
        with open('/proc/self/statm') as f:
            return int(f.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1e6
    except (OSError, ValueError, IndexError):
        return -1.0


def wait_until(cond, timeout) -> bool:
    end = time.time() + timeout
    while not cond() and time.time() < end:
        time.sleep(0.05)
    return bool(cond())


def prp_frame(opt_id: int, payload: bytes) -> bytes:
    body = bytearray(pack_6bit_int_and_bool(opt_id, flag1=True, flag2=False))
    body += len(payload).to_bytes(2, 'little') + payload
    return bytes(PRP_FLAG + body + crc16_ccitt(body))


def clean_prp_frames() -> list:
    """ Valid PRP frames that pass the Telnet line editor unchanged (no CR, LF, NUL, BS, DEL, IAC). The length
    field is two bytes little endian: below 256 bytes its high byte is NUL, which the line editor drops - so the
    payloads are padded to 257 bytes and more. """
    frames = []
    for opt, base in ((PRP_OPT_ESC_CLI, b'?'), (PRP_OPT_ESC_CLI, b'MH'), (PRP_OPT_20, b'PoPT-2.127.15'),
                      (PRP_OPT_LOGIN_REQ, b'MD1PRP')):        # not PRP_OPT_DISCO: it ends the link
        for pad in range(257 - len(base), 400):
            frame = prp_frame(opt, base + b' ' * pad)
            if not LINE_SPECIAL & set(frame):
                frames.append(frame)
                break
    return frames


def log(*parts):
    os.write(2, (time.strftime('%H:%M:%S ') + ' '.join(str(p) for p in parts) + '\n').encode('utf-8', 'replace'))


class Client:
    def __init__(self, addr):
        self.sock = socket.create_connection(addr, timeout=5)
        self.buf = b''

    def send(self, data):
        self.sock.sendall(data)

    def read_until(self, token: bytes, timeout=ANSWER_TIMEOUT):
        end = time.time() + timeout
        while token not in self.buf and time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                break
            except OSError:
                return None
            if not chunk:
                break
            self.buf += chunk
            if len(self.buf) > 1_000_000:
                self.buf = self.buf[-100_000:]
        if token not in self.buf:
            return None
        head, self.buf = self.buf.split(token, 1)
        return head + token

    def closed(self, timeout=ANSWER_TIMEOUT) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            self.sock.settimeout(0.5)
            try:
                if not self.sock.recv(65536):
                    return True
            except socket.timeout:
                continue
            except OSError:
                return True
        return False

    def rst(self):
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        except OSError:
            pass
        self.sock.close()

    def close(self):
        self.sock.close()


class TestTelnetSoak(unittest.TestCase):
    def setUp(self):
        # suite.sh loads tests/tk_main_thread_gc.py: the automatic GC is off and collects run only between tests.
        # One test of an hour then never frees the cycles of its sessions (RSS 0.1 -> 12+ GB, Testwache 24.12.).
        # No Tk here: switch it on for this test, tearDown restores the old state.
        self._gc_was_enabled = gc.isenabled()
        gc.enable()
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        self.calls = [f'MD1S{i:02d}' for i in range(WORKERS)]
        setup_popt_cfg(PORT_ID, telnet={'station': NODE, 'max_sessions': WORKERS * 2 + 10,
                                        'max_per_ip': WORKERS * 2 + 10, 'max_attempts': 10,
                                        'fail_lock_count': 1000})
        handler = make_handler()
        for call in self.calls:
            telnet_auth.set_access(handler.userDB.get_entry(call, add_new=True), 'call')
        self.dir = tempfile.mkdtemp(prefix='popt_tn_soak_')
        self.access = TelnetAccessLog(self.dir)

        def factory(port):
            return TelnetServer(port, access_log=self.access,
                                security=TelnetSecurity(port.port_id, port.telnet_cfg, get_security=lambda: None,
                                                        probe=fallback_probe))
        self.port = TelnetPort(PORT_ID, handler, server_factory=factory)
        self.port.set_block_incoming_conn(0)
        self.assertTrue(self.port.device_is_running)
        self.addr = self.port.server.local_addr
        self.core_stop = threading.Event()
        self.thread = threading.Thread(target=self.port.port_tasker, daemon=True, name='soak_port_tasker')
        self.thread.start()
        self.gui = threading.Thread(target=self._core_side, args=(handler,), daemon=True, name='soak_core_side')
        self.gui.start()
        self.prp = clean_prp_frames()
        self.lock = threading.Lock()
        self.stats = {}
        self.times = {}
        self.problems = []
        self.stop = threading.Event()
        self.pause = threading.Event()
        self.idle = [threading.Event() for _ in range(WORKERS)]

    def _core_side(self, handler):
        """ What the core (headless) or the GUI does in the real program: take the QSO data of every link
        (conn_cleanup waits for an empty buffer). The MagicMock handler records every call: cleared regularly,
        else the record itself grows by gigabytes in an hour. """
        store = QsoStore()
        last_reset = time.time()
        while not self.core_stop.is_set():
            for conn in list(self.port.connections.values()):
                store.drain_conn(conn)
            if time.time() - last_reset > 2:
                last_reset = time.time()
                handler.reset_mock()
            time.sleep(0.05)

    def tearDown(self):
        try:
            self.stop.set()
            self.core_stop.set()
            self.gui.join(5)
            self.port.close()
            self.thread.join(10)
            self.access.stop()
            shutil.rmtree(self.dir, ignore_errors=True)
        finally:
            if not self._gc_was_enabled:
                gc.disable()

    # -- bookkeeping --------------------------------------------------------------------------------------
    def count(self, key):
        with self.lock:
            self.stats[key] = self.stats.get(key, 0) + 1

    def note_time(self, key, secs):
        with self.lock:
            self.times[key] = max(self.times.get(key, 0.0), secs)

    def problem(self, text):
        with self.lock:
            if len(self.problems) < 200:
                self.problems.append(f'{time.strftime("%H:%M:%S")} {text}')
        log('PROBLEM', text)

    def port_empty(self) -> bool:
        p = self.port
        return (not p.server._sessions and p.session_count() == 0 and not p._reserved and not p.connections
                and not p._conn_tasks and not p._disco_requests)

    def state(self) -> str:
        p = self.port
        return (f'sessions {len(p.server._sessions)} stations {p.session_count()} reserved {len(p._reserved)} '
                f'conns {len(p.connections)} tasks {len(p._conn_tasks)} discos {len(p._disco_requests)} '
                f'threads {threading.active_count()} fds {open_fds()} rss {rss_mb():.1f} MB')

    # -- client actions ------------------------------------------------------------------------------------
    def login(self, call) -> Client:
        c = Client(self.addr)
        if c.read_until(b'Call: ') is None:
            c.rst()
            raise AssertionError('no login prompt')
        c.send(call.lower().encode() + b'\r\n')
        answer = c.read_until(b')>')
        if answer is None:
            rest = c.buf[-200:]
            c.rst()
            raise AssertionError(f'no node prompt for {call}: {rest!r}')
        return c

    def ask(self, c, cmd=b'?', token=b'ROUTES', what=''):
        c.send(cmd + b'\r\n')
        if c.read_until(token) is None:
            raise AssertionError(f'no answer to {cmd!r} {what}')

    def act_bye(self, call, rnd):
        c = self.login(call)
        self.ask(c)
        c.send(b'BYE\r\n')
        if not c.closed():
            self.problem(f'{call}: BYE did not close')
        c.close()

    def act_quit(self, call, rnd):
        c = self.login(call)
        self.ask(c, b'MH', b')>')
        c.send(rnd.choice((b'Q', b'QUIT', b'q')) + b'\r\n')
        if not c.closed():
            self.problem(f'{call}: QUIT did not close')
        c.close()

    def act_rst(self, call, rnd):
        c = self.login(call)
        c.send(b'?\r\n')
        time.sleep(rnd.random() * 0.2)
        c.rst()

    def act_fin(self, call, rnd):
        c = self.login(call)
        self.ask(c)
        c.close()

    def act_abort_login(self, call, rnd):
        c = Client(self.addr)
        if rnd.random() < 0.5:
            c.read_until(b'Call: ')
        if rnd.random() < 0.5:
            c.send(call[:3].lower().encode())        # half a call, then gone
        c.rst()

    def act_twice(self, call, rnd):
        c = self.login(call)
        try:
            other = Client(self.addr)
            other.read_until(b'Call: ')
            other.send(call.encode() + b'\r\n')
            if other.read_until(b'Already connected.') is None:
                self.problem(f'{call}: second login not refused: {other.buf[-120:]!r}')
            other.close()
            self.ask(c, what='after second login')
        finally:
            c.send(b'BYE\r\n')
            c.closed(5)
            c.close()

    def act_flood(self, call, rnd):
        c = self.login(call)
        c.send(b'?\r\n' * rnd.randint(10, 40))
        time.sleep(rnd.random())
        if rnd.random() < 0.5:
            c.rst()
            return
        start = time.time()
        c.send(b'ECHO soak-end\r\n')
        if c.read_until(b'soak-end', FLOOD_TIMEOUT) is None:
            raise AssertionError(f'no answer to ECHO after flood in {FLOOD_TIMEOUT} s')
        self.note_time('flood_answer', time.time() - start)
        c.send(b'BYE\r\n')
        c.closed()
        c.close()

    def act_long_line(self, call, rnd):
        c = self.login(call)
        c.send(bytes(rnd.choice(b'ABCDEFGHIJ') for _ in range(rnd.randint(500, 5000))) + b'\r\n')
        self.ask(c, what='after long line')
        c.send(b'BYE\r\n')
        c.closed()
        c.close()

    def act_prp(self, call, rnd):
        c = self.login(call)
        for _ in range(rnd.randint(1, 6)):
            c.send(rnd.choice(self.prp) + rnd.choice((b'', b'\r\n')))
        if rnd.random() < 0.5:                           # broken frame and binary noise
            frame = rnd.choice(self.prp)
            # cut after the 5 byte head: a cut head would take its length from the noise (up to 64 KB, by design)
            c.send(frame[:rnd.randint(6, len(frame) - 1)])
            # binary noise without 8D/8F: a random 8D 81 would be a new frame head with any length up to 64 KB
            noise = [b for b in range(0x80, 0xFF) if b not in (0x8D, 0x8F)]
            c.send(bytes(rnd.choice(noise) for _ in range(rnd.randint(1, 300))) + b'\r\n')
            # a cut frame takes the following bytes up to its length (by design); the PRP abort frame cannot
            # be sent over Telnet (NUL in its length field), so the client fills the frame up
            c.send(b'Z' * 600 + b'\r\n')
        if rnd.random() < 0.3:
            c.rst()
            return
        c.send(b'\r\n')
        self.ask(c, b'ECHO prp-end', b'prp-end', 'after PRP')
        c.send(b'BYE\r\n')
        c.closed()
        c.close()

    ACTIONS = (('bye', 4), ('quit', 4), ('rst', 3), ('fin', 2), ('abort_login', 2), ('twice', 1), ('flood', 2),
               ('long_line', 1), ('prp', 3))

    def worker(self, n):
        rnd = random.Random(4711 + n)
        call = self.calls[n]
        names = [name for name, w in self.ACTIONS for _ in range(w)]
        while not self.stop.is_set():
            if self.pause.is_set():
                self.idle[n].set()
                time.sleep(0.2)
                continue
            self.idle[n].clear()
            name = rnd.choice(names)
            try:
                getattr(self, 'act_' + name)(call, rnd)
                self.count(name)
            except AssertionError as ex:
                self.count('fail_' + name)
                self.problem(f'{call} {name}: {ex}')
            except OSError as ex:
                self.count('oserror_' + name)
                if self.stats.get('oserror_' + name, 0) <= 3:
                    log(f'{call} {name}: {ex!r}')
            # the port needs a moment to free the call after the end of the last connection
            wait_until(lambda: call not in self.port._reserved, 10)
            time.sleep(rnd.random() * 0.1)
        self.idle[n].set()

    # -- the soak --------------------------------------------------------------------------------------------
    def quiet_point(self, label, base_threads, base_fds):
        self.pause.set()
        if not wait_until(lambda: all(e.is_set() for e in self.idle), FLOOD_TIMEOUT + 60):
            self.problem(f'{label}: clients did not pause')
        if not wait_until(self.port_empty, 60):
            self.problem(f'{label}: port not empty: {self.state()}')
        if base_threads is None:
            time.sleep(1)
            self.base = threading.active_count(), open_fds()
            log(label, self.state())
            self.pause.clear()
            return rss_mb()
        wait_until(lambda: threading.active_count() <= base_threads and open_fds() <= base_fds, 15)
        threads, fds = threading.active_count(), open_fds()
        log(label, self.state())
        if threads > base_threads:
            self.problem(f'{label}: threads {threads} > {base_threads}: '
                         f'{sorted(t.name for t in threading.enumerate())}')
        if base_fds >= 0 and fds > base_fds:
            self.problem(f'{label}: fds {fds} > {base_fds}')
        self.pause.clear()
        return rss_mb()

    @staticmethod
    def snapshot():
        gc.collect()
        return tracemalloc.take_snapshot().filter_traces((tracemalloc.Filter(False, tracemalloc.__file__),
                                                         tracemalloc.Filter(False, __file__)))

    @staticmethod
    def report_growth(before, after):
        stats = after.compare_to(before, 'lineno')
        total = sum(st.size_diff for st in stats)
        log(f'tracemalloc growth from the first quiet point to the end: {total / 1e6:.2f} MB')
        for st in stats[:TRACE_TOP]:
            frame = st.traceback[0]
            log(f'  {st.size_diff / 1e3:+9.1f} kB {st.count_diff:+7d} blocks  {frame.filename}:{frame.lineno}')
        return total / 1e6

    def test_soak(self):
        workers = [threading.Thread(target=self.worker, args=(n,), daemon=True, name=f'soak_client_{n}')
                   for n in range(WORKERS)]
        for w in workers:
            w.start()
        time.sleep(2)
        rss = [self.quiet_point('warm-up', None, None)]
        base_threads, base_fds = self.base
        if TRACE:
            tracemalloc.start(1)
            self.addCleanup(tracemalloc.stop)
            snap0 = None
        log(f'soak {MINUTES} min, {WORKERS} clients, quiet point every {QUIET_EVERY:.0f} s, PRP frames {len(self.prp)}')
        end = time.time() + MINUTES * 60
        next_quiet = time.time() + QUIET_EVERY
        next_line = time.time() + 60
        watchdog_max = 0.0
        while time.time() < end:
            time.sleep(1)
            age = time.time() - getattr(self.port, '_loop_watchdog', time.time())
            watchdog_max = max(watchdog_max, age)
            if age > WATCHDOG_MAX:
                self.problem(f'port loop stands still for {age:.1f} s: {self.state()}')
            for name, th in (('port thread', self.thread), ('server thread', self.port.server._thread)):
                if not th.is_alive():
                    self.problem(f'{name} ended')
                    end = 0
            if time.time() >= next_line:
                next_line += 60
                with self.lock:
                    done = dict(self.stats)
                log('load', self.state(), done)
            if time.time() >= next_quiet:
                next_quiet = time.time() + QUIET_EVERY
                rss.append(self.quiet_point(f'quiet {len(rss)}', base_threads, base_fds))
                if TRACE and snap0 is None:
                    snap0 = self.snapshot()     # first quiet point after warm-up: caches filled
        self.stop.set()
        for w in workers:
            w.join(ANSWER_TIMEOUT * 3)
        self.assertFalse([w.name for w in workers if w.is_alive()], 'clients hang')
        rss.append(self.quiet_point('end', base_threads - WORKERS, base_fds))
        traced = self.report_growth(snap0, self.snapshot()) if TRACE and snap0 is not None else None
        log('stats', self.stats)
        log('longest times (s)', {k: round(v, 1) for k, v in self.times.items()})
        log(f'rss at the quiet points (MB): {[round(r, 1) for r in rss]}; watchdog max {watchdog_max:.2f} s')
        done = sum(v for k, v in self.stats.items() if not k.startswith(('fail_', 'oserror_')))
        self.assertGreater(done, WORKERS * MINUTES, 'too few actions: the load did not run')
        self.assertLess(watchdog_max, WATCHDOG_MAX)
        self.assertFalse(self.problems, '\n'.join(self.problems))
        # TESTWACHE-121: the leak bound is the Python heap (tracemalloc, first quiet point -> end); RSS (allocator
        # arenas, tracemalloc's own traces) is information with a wide bound - vps Py 3.8 grew 16-56 MB with a heap
        # of -2.7..+4.9 MB
        if traced is not None:
            self.assertLess(traced, TRACE_LEAK_MB, f'python heap grows by {traced:.1f} MB (tracemalloc lines above)')
        if len(rss) >= 4:
            self.assertLess(rss[-1] - rss[1], RSS_INFO_MB, f'rss grows: {rss}')


if __name__ == '__main__':
    unittest.main()
