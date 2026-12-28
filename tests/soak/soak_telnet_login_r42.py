"""
R42 hunt: Telnet login under load - wrong passwords, aborts in every login phase, many connections at once.

Real TelnetPort with its real TelnetServer (auth worker, FailLock) and a port loop that drains the QSO data like
the GUI. WORKERS clients run random login actions, each on its own calls. Every QUIET_EVERY seconds they pause:
then no session, station, reserved call, link or queued password check may be left, and threads and open files
must be back at the first quiet point.

    suite.sh tests.soak.soak_telnet_login_r42                   (MINUTES below; suite.sh passes no environment)
    SOAK_LOGIN_MINUTES=1 python3 -m unittest tests.soak.soak_telnet_login_r42

Example values only: calls MD..., loopback, server port chosen by the OS.
"""
import gc
import os
import random
import socket
import threading
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet import telnet_auth
import tests.test_telnet_dauerbetrieb as dauer
from tests.test_telnet_port import Client

MINUTES = float(os.environ.get('SOAK_LOGIN_MINUTES', 10))
QUIET_EVERY = min(120.0, max(20.0, MINUTES * 60 / 4))
WORKERS = 24
PASSWORD = 'geheim1'
WRONG = 'falsch1'
PROMPT = b')>'
ACTIONS = ('good', 'wrong_then_good', 'wrong_max', 'abort_call', 'abort_password', 'abort_auth', 'half_close',
           'type_ahead', 'unknown_call', 'take_over', 'bad_call')


class LClient(Client):
    """ Keeps what came when the token does not come (for the problem line). """
    def read_until(self, token: bytes, timeout=3.0):
        keep = b''
        end = time.time() + timeout
        while token not in self.buf and time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                break
            except OSError:
                break
            if not chunk:
                break
            self.buf += chunk
        if token not in self.buf:
            keep, self.buf = self.buf, b''
            self.missed = keep
            return None
        head, self.buf = self.buf.split(token, 1)
        return head + token


def log(*parts):
    print(time.strftime('%H:%M:%S'), *parts, flush=True)


class TestTelnetLoginSoak(dauer._Stack):
    def setUp(self):
        # suite.sh loads tests/tk_main_thread_gc.py: the automatic GC is off and collects run only between tests.
        # One long test then never frees the cycles of its sessions (as soak_telnet_r42: RSS to 12+ GB; vps, 8 GB
        # without swap, killed a run with rc 137). No Tk here: on for this test, the old state again afterwards.
        if not gc.isenabled():
            gc.enable()
            self.addCleanup(gc.disable)
        super().setUp()
        dauer.isolate_throttled_logs(self)
        db = self.port._popt_handler.userDB
        self.calls = [f'MD1L{i:02d}' for i in range(WORKERS)]
        for call in self.calls:
            entry = db.get_entry(call, add_new=True)
            telnet_auth.apply_password(entry, PASSWORD, iterations=telnet_auth.MIN_ITERATIONS)
            telnet_auth.set_access(entry, 'password')
        # the FailLock is tested elsewhere; here it would lock 127.0.0.1 after the first wrong passwords
        self.port.server.security.faillock.configure(10 ** 9, 600, 600)
        self.port.telnet_cfg['max_attempts'] = 3
        self.problems = []
        self.stats = {}
        self.lock = threading.Lock()
        self.pause = threading.Event()
        self.idle = [threading.Event() for _ in range(WORKERS)]
        self.stop_all = threading.Event()
        # the MagicMock handler records every call with its arguments (AX25Conn, NodeCLI ...): cleared every
        # 2 s as in soak_telnet_r42, else the record holds ~5000 dead links (RSS 1.1 GB with the GC on)
        self._reset_stop = threading.Event()
        self._resetter = threading.Thread(target=self._reset_loop, daemon=True, name='login_soak_reset')
        self._resetter.start()
        self.addCleanup(self._resetter.join, 5)
        self.addCleanup(self._reset_stop.set)

    # ------------------------------------------------------------------ helpers
    def problem(self, text):
        with self.lock:
            if len(self.problems) < 200:
                self.problems.append(f'{time.strftime("%H:%M:%S")} {text}')
        log('PROBLEM', text)

    def count(self, key):
        with self.lock:
            self.stats[key] = self.stats.get(key, 0) + 1

    def connect(self):
        c = LClient(self.addr)
        if c.read_until(b'Call: ', timeout=10) is None:
            c.close()
            return None
        return c

    def expect(self, c, token, what, timeout=15):
        if c.read_until(token, timeout=timeout) is None:
            self.problem(f'{what}: no {token!r}, got {getattr(c, "missed", b"")[-100:]!r}')
            return False
        return True

    def logout(self, c, what):
        c.buf = b''
        c.send(b'BYE\r\n')
        if not c.closed(15):
            self.problem(f'{what}: not closed after BYE')

    # ------------------------------------------------------------------ actions
    def act(self, kind, call):
        c = self.connect()
        if c is None:
            self.problem(f'{kind} {call}: no Call: prompt')
            return
        try:
            getattr(self, f'_a_{kind}')(c, call, f'{kind} {call}')
        finally:
            c.close()

    def _login(self, c, call, password, what) -> bool:
        c.send(call.encode() + b'\r\n')
        if not self.expect(c, b'Password: ', what):
            return False
        c.send(password.encode() + b'\r\n')
        return True

    def _a_good(self, c, call, what):
        if self._login(c, call, PASSWORD, what) and self.expect(c, PROMPT, what):
            self.logout(c, what)

    def _a_wrong_then_good(self, c, call, what):
        if self._login(c, call, WRONG, what) and self.expect(c, b'Login incorrect.', what) \
                and self.expect(c, b'Call: ', what) and self._login(c, call, PASSWORD, what) \
                and self.expect(c, PROMPT, what):
            self.logout(c, what)

    def _a_wrong_max(self, c, call, what):
        for n in range(3):
            if not self._login(c, call, WRONG, what):
                return
            # lines typed while the password is checked are dropped with a failed login: wait for the answer
            if n < 2 and not (self.expect(c, b'Login incorrect.', what) and self.expect(c, b'Call: ', what)):
                return
        if self.expect(c, b'Too many failed logins', what) and not c.closed(10):
            self.problem(f'{what}: open after max attempts')

    def _a_abort_call(self, c, call, what):
        c.send(call[:3].encode())

    def _a_abort_password(self, c, call, what):
        c.send(call.encode() + b'\r\n')
        self.expect(c, b'Password: ', what)
        c.send(b'gehe')

    def _a_abort_auth(self, c, call, what):
        self._login(c, call, random.choice((PASSWORD, WRONG)), what)

    def _a_half_close(self, c, call, what):
        # 'printf ... | nc' (decision A, R42): the lines sent before the EOF still run,
        # their output comes, then the server closes (at the latest after EOF_DRAIN_SEC + FLUSH_TIMEOUT)
        good = random.random() < 0.5
        if self._login(c, call, PASSWORD if good else WRONG, what):
            mark = b'piped-' + call.encode()
            c.send(b'ECHO ' + mark + b'\r\n')
            try:
                c.sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            if good:
                self.expect(c, mark, what)
            if not c.closed(20):
                self.problem(f'{what}: server kept a half closed login')

    def _a_type_ahead(self, c, call, what):
        # all in one packet: call, password and a first command
        c.send(call.encode() + b'\r\n' + PASSWORD.encode() + b'\r\nECHO ahead-' + call.encode() + b'\r\n')
        if self.expect(c, PROMPT, what) and self.expect(c, b'ahead-' + call.encode(), what):
            self.logout(c, what)

    def _a_unknown_call(self, c, call, what):
        other = 'MD9U' + call[-2:]
        if self._login(c, other, PASSWORD, what):
            self.expect(c, b'Login incorrect.', what)

    def _a_bad_call(self, c, call, what):
        c.send(b'NOCALL!\r\n')
        self.expect(c, b'Invalid callsign.', what)

    def _a_take_over(self, c, call, what):
        if not (self._login(c, call, PASSWORD, what) and self.expect(c, PROMPT, what)):
            return
        second = self.connect()
        if second is None:
            self.problem(f'{what}: no Call: prompt for the second login')
            return
        try:
            if self._login(second, call, PASSWORD, what + ' (2nd)') and self.expect(second, PROMPT, what + ' (2nd)'):
                if not c.closed(15):
                    self.problem(f'{what}: old session open after the takeover')
                self.logout(second, what + ' (2nd)')
        finally:
            second.close()

    # ------------------------------------------------------------------ run
    def worker(self, n):
        call = self.calls[n]
        rnd = random.Random(n)
        while not self.stop_all.is_set():
            if self.pause.is_set():
                self.idle[n].set()
                time.sleep(0.05)
                continue
            self.idle[n].clear()
            kind = rnd.choice(ACTIONS)
            try:
                self.act(kind, call)
            except Exception as ex:
                self.problem(f'{kind} {call}: {type(ex).__name__}: {ex}')
            self.count(kind)
        self.idle[n].set()

    def snapshot(self):
        srv = self.port.server
        return dict(sessions=len(srv._sessions), stations=self.port.session_count(),
                    reserved=len(self.port._reserved), conns=len(self.port.connections),
                    auth_q=srv._auth_q.qsize(), threads=threading.active_count(), fds=dauer.open_fds())

    def _reset_handler(self):
        """ a MagicMock records every call (memory): cleared, the values the port reads set again """
        handler = self.port._popt_handler
        db = handler.userDB
        handler.reset_mock()
        handler.userDB = db
        handler.is_running = True

    def _reset_loop(self):
        while not self._reset_stop.wait(2.0):
            self._reset_handler()

    def quiet_point(self, label, base):
        self.pause.set()
        for ev in self.idle:
            ev.wait(120)
        empty = dauer.wait_until(lambda: (lambda s: not (s['sessions'] or s['stations'] or s['reserved']
                                                          or s['conns'] or s['auth_q']))(self.snapshot()), 30)
        snap = self.snapshot()
        log(label, snap, dict(self.stats))
        if not empty:
            self.problem(f'{label}: not empty {snap}')
        if base is not None and (snap['threads'] > base['threads'] or snap['fds'] > base['fds'] + 2):
            self.problem(f'{label}: threads/fds above the first quiet point {snap} / {base}')
        self._reset_handler()
        self.pause.clear()
        return snap

    def test_login_soak(self):
        threads = [threading.Thread(target=self.worker, args=(n,), daemon=True, name=f'login_soak_{n}')
                   for n in range(WORKERS)]
        for t in threads:
            t.start()
        log(f'login soak {MINUTES} min, {WORKERS} clients, quiet point every {QUIET_EVERY:.0f} s')
        end = time.time() + MINUTES * 60
        base = None
        n = 0
        while time.time() < end:
            time.sleep(min(QUIET_EVERY, max(0.0, end - time.time())))
            n += 1
            snap = self.quiet_point(f'quiet {n}', base)
            base = base or snap
        self.stop_all.set()
        for t in threads:
            t.join(60)
        log('stats', dict(self.stats))
        self.assertFalse([t.name for t in threads if t.is_alive()], 'workers hang')
        self.assertFalse(self.problems, '\n'.join(self.problems))
        self.assertGreater(sum(self.stats.values()), WORKERS * MINUTES, 'too few actions')


if __name__ == '__main__':
    unittest.main()
