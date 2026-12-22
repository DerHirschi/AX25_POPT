"""
Telnet port robustness probe, black box over TCP only (DEV-Telnet for DEV-Testwache, KOORDINATION R39 (3)).

Runs against any running Telnet port: the in-process stack of tests/test_telnet_robust_probe.py or a real PoPT
instance in an end-to-end run. Only the standard library, no PoPT import.

    python3 tests/telnet_probe.py HOST PORT --call MD1XXX [--prompt '>'] [--only iac_storm,abort_login]

--call: a callsign with access mode 'call' on that port (no password needed, so the probe never handles a
secret). One run makes 2 failed password attempts from the probe's address (abort_login): with the port's own
FailLock (no security system) keep fail_lock_count above 2 per run in its window, or the address gets locked.
Unknown callsigns get a password prompt too; the probe uses MD9PRB for that (never a real call).
Every wait ends as soon as the answer is there; the upper bounds grow with the machine's load (1x to 6x of
60 s, or TELNET_PROBE_TIMEOUT seconds). Every probe opens its own connection(s); after each one a fresh
login must still reach the prompt and answer '?' (health). Exit 1 if a probe fails.
Example values only: MD<n>xxx, 127.0.0.1, port 10093.

Probes (what the server must survive, and what it must still do afterwards):
  iac_storm        every option DO/WILL/DONT/WONT 4 times before the call: replies stay bounded, login works
  iac_split        the call with IAC NOP and an IAC SB .. IAC SE inside, one byte per TCP segment: login works
  sb_endless       IAC SB + 200 KB without IAC SE, then IAC SE and the call: nothing leaks into the line
  iac_online       after login: IAC sequences and option storm in the data: session still answers
  long_line_login  100 KB without line end at 'Call:': closed or back at 'Call:', never hangs
  long_line_online after login: 64 KB in one line: the server stays healthy, the session ends or answers
  binary_login     4 KB random bytes (all 256 values) at 'Call:'
  binary_online    4 KB random bytes after login
  abort_login      close / reset at each step: right after connect, in the call, after the call, in the
                   password, while the password is checked
"""
import argparse
import os
import random
import socket
import struct
import sys
import time

IAC, DONT, DO, WONT, WILL, SB, SE, NOP = 255, 254, 253, 252, 251, 250, 240, 241
UNKNOWN_CALL = 'MD9PRB'
SEED = 4711
BASE_TIMEOUT = 60.0     # upper bound for one answer; every wait ends at the answer (event), so a high bound
                        # costs nothing while the server works - it only decides when a hang counts as one


def load_factor() -> float:
    """ 1 on an idle machine, more under load (slow Pi, parallel suite): the upper bounds grow with it. """
    try:
        per_cpu = os.getloadavg()[0] / max(1, os.cpu_count() or 1)
    except (OSError, AttributeError):
        return 2.0
    return min(6.0, max(1.0, 1.0 + 2.0 * per_cpu))


def default_timeout() -> float:
    env = os.environ.get('TELNET_PROBE_TIMEOUT', '')
    try:
        return float(env) if env else BASE_TIMEOUT * load_factor()
    except ValueError:
        return BASE_TIMEOUT * load_factor()


class Conn:
    def __init__(self, addr, timeout=5.0):
        self.sock = socket.create_connection(addr, timeout=timeout)
        self.buf = b''
        self.received = 0

    def send(self, data: bytes):
        self.sock.sendall(data)

    def read_until(self, token: bytes, timeout=5.0):
        end = time.time() + timeout
        while token not in self.buf and time.time() < end:
            self.sock.settimeout(max(0.05, end - time.time()))
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                break
            except OSError:
                break
            if not chunk:
                break
            self.received += len(chunk)
            self.buf += chunk
        if token not in self.buf:
            return None
        data, self.buf = self.buf.split(token, 1)
        return data + token

    def drain(self, quiet=0.5, limit=30.0) -> bool:
        """ Read until the server is quiet; True if it closed the connection. """
        end = time.time() + limit
        while time.time() < end:
            self.sock.settimeout(quiet)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                return False
            except OSError:
                return True
            if not chunk:
                return True
            self.received += len(chunk)
            self.buf = (self.buf + chunk)[-65536:]
        return False

    def reset(self):
        """ Close with RST (no FIN), like a client that vanishes. """
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
        except OSError:
            pass
        self.close()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Probe:
    def __init__(self, addr, call: str, prompt: bytes = b'>', timeout: float = None):
        self.addr, self.call, self.prompt = addr, call.upper(), prompt
        self._fixed_timeout = float(timeout) if timeout else 0.0
        self.rnd = random.Random(SEED)

    @property
    def timeout(self) -> float:
        """ Read at every wait: the load of a slow machine rises while a suite runs. """
        return self._fixed_timeout or default_timeout()

    # ------------------------------------------------------------ helpers
    def _call_prompt(self) -> Conn:
        c = Conn(self.addr, self.timeout)
        if c.read_until(b'Call: ', self.timeout) is None:
            c.close()
            raise AssertionError("no 'Call: ' prompt")
        return c

    def login(self, c: Conn = None, call_bytes: bytes = None) -> Conn:
        c = c or self._call_prompt()
        c.send((call_bytes if call_bytes is not None else self.call.lower().encode()) + b'\r\n')
        if c.read_until(self.prompt, self.timeout) is None:
            tail = c.buf[-80:]
            c.close()
            raise AssertionError(f'login did not reach the prompt within {self.timeout:.0f} s, last bytes {tail!r}')
        c.drain(0.3, 3)
        return c

    def health(self, busy_wait: float = None):
        """ A fresh login reaches the prompt and answers '?'. The call of a just closed session stays busy
        ('Already connected.') while its virtual station says goodbye to the node (L2 DISC, some seconds). """
        end = time.time() + (busy_wait or 2 * self.timeout)
        while True:
            c = self._call_prompt()
            c.send(self.call.lower().encode() + b'\r\n')
            if c.read_until(self.prompt, self.timeout) is not None:
                c.drain(0.3, 3)
                break
            busy = b'Already connected' in c.buf
            tail = c.buf[-80:]
            c.close()
            if not busy or time.time() >= end:
                raise AssertionError(f'health: login did not reach the prompt within {self.timeout:.0f} s'
                                     f"{' (call still busy)' if busy else ''}, last bytes {tail!r}")
            time.sleep(0.5)
        try:
            c.send(b'?\r\n')
            if c.read_until(self.prompt, self.timeout) is None:
                raise AssertionError(f"health: no answer to '?' within {self.timeout:.0f} s, "
                                     f"last bytes {c.buf[-80:]!r}")
        finally:
            c.close()

    def garbage(self, size: int) -> bytes:
        return bytes(self.rnd.randrange(256) for _ in range(size))

    @staticmethod
    def storm() -> bytes:
        out = bytearray()
        for _ in range(4):
            for cmd in (DO, WILL, DONT, WONT):
                for opt in range(256):
                    out += bytes((IAC, cmd, opt))
        return bytes(out)

    # ------------------------------------------------------------ probes
    def iac_storm(self):
        c = self._call_prompt()
        try:
            data = self.storm()
            c.send(data)
            c.drain(0.5, self.timeout)
            # each option change is answered at most once (RFC 854 loop rule): 256 options x 2 directions,
            # 3 bytes each, plus some slack; never an echo of the whole storm
            if c.received > 256 * 2 * 3 * 2 + 4096:
                raise AssertionError(f'reply to the option storm too big: {c.received} bytes')
            self.login(c)
        finally:
            c.close()

    def iac_split(self):
        c = self._call_prompt()
        try:
            data = bytearray()
            for i, ch in enumerate(self.call.lower().encode()):
                data += bytes((ch, IAC, NOP))
                if i == 2:
                    data += bytes((IAC, SB, 24, 0)) + b'xterm' + bytes((IAC, SE))
            for byte in bytes(data):
                c.send(bytes((byte,)))
                time.sleep(0.002)
            self.login(c, call_bytes=b'')
        finally:
            c.close()

    def sb_endless(self):
        c = self._call_prompt()
        try:
            c.send(bytes((IAC, SB, 24)))
            junk = bytes(b for b in self.garbage(220 * 1024) if b != IAC)[:200 * 1024]
            for i in range(0, len(junk), 8192):
                c.send(junk[i:i + 8192])
            c.send(bytes((IAC, SE)))
            self.login(c)
        finally:
            c.close()

    def iac_online(self):
        c = self.login()
        try:
            c.send(bytes((IAC, NOP, IAC, DO, 1, IAC, WILL, 31, IAC, SB, 31, 0, 80, 0, 24, IAC, SE)) + self.storm())
            c.drain(0.5, self.timeout)
            c.send(b'?\r\n')
            if c.read_until(self.prompt, self.timeout) is None:
                raise AssertionError('session does not answer after IAC in the data')
        finally:
            c.close()

    def long_line_login(self):
        c = self._call_prompt()
        try:
            t0 = time.time()
            c.send(b'A' * (100 * 1024))
            c.send(b'\r\n')
            limit = 2 * self.timeout
            closed = c.drain(1.0, limit)
            if not closed and b'Call: ' not in c.buf:
                raise AssertionError("neither closed nor back at 'Call: '")
            if time.time() - t0 > limit:
                raise AssertionError(f'server needed more than {limit:.0f} s')
        finally:
            c.close()

    def long_line_online(self):
        c = self.login()
        try:
            c.send(b'B' * (64 * 1024) + b'\r\n')
            c.drain(1.0, 3 * self.timeout)
        finally:
            c.close()

    def binary_login(self):
        c = self._call_prompt()
        try:
            c.send(self.garbage(4096))
            c.drain(1.0, self.timeout)
        finally:
            c.close()

    def binary_online(self):
        c = self.login()
        try:
            c.send(self.garbage(4096))
            c.drain(1.0, self.timeout)
        finally:
            c.close()

    def abort_login(self):
        steps = (
            lambda c: None,                                                 # right after connect
            lambda c: c.send(self.call.lower().encode()[:3]),               # in the call
            lambda c: c.send(UNKNOWN_CALL.lower().encode() + b'\r\n'),      # after the call
            lambda c: (c.send(UNKNOWN_CALL.encode() + b'\r\n'), c.read_until(b'Password: ', self.timeout),
                       c.send(b'abc')),                                     # in the password
            lambda c: (c.send(UNKNOWN_CALL.encode() + b'\r\n'), c.read_until(b'Password: ', self.timeout),
                       c.send(b'wrong-pw\r\n')),                           # while it is checked
        )
        for step in steps:
            for hard in (False, True):
                c = Conn(self.addr, self.timeout)
                c.read_until(b'Call: ', self.timeout)
                step(c)
                c.reset() if hard else c.close()
        # wait for the event, not for a time: the password checks of the aborted logins run one after the other
        # in the auth worker (a hash costs seconds on a small Pi); the login of the probe's call goes through the
        # same queue, so it is answered only when they are all done. No extra failed attempt for the IP.
        c = self._call_prompt()
        try:
            c.send(self.call.lower().encode() + b'\r\n')
            if c.read_until(self.prompt, 6 * self.timeout) is None:
                raise AssertionError(f'abort_login: auth worker not done within {6 * self.timeout:.0f} s, '
                                     f'last bytes {c.buf[-80:]!r}')
        finally:
            c.close()

    PROBES = ('iac_storm', 'iac_split', 'sb_endless', 'iac_online', 'long_line_login', 'long_line_online',
              'binary_login', 'binary_online', 'abort_login')

    def run(self, only=None) -> list:
        """ [(name, ok, detail)]; every probe is followed by the health check. """
        results = []
        for name in only or self.PROBES:
            t0 = time.time()
            try:
                getattr(self, name)()
                self.health()
                results.append((name, True, f'{time.time() - t0:.1f} s'))
            except Exception as ex:
                results.append((name, False, f'{type(ex).__name__}: {ex}'))
        return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Telnet port robustness probe (black box)')
    ap.add_argument('host')
    ap.add_argument('port', type=int)
    ap.add_argument('--call', required=True, help="callsign with access mode 'call' on that port")
    ap.add_argument('--prompt', default='>', help='end of the node prompt after login')
    ap.add_argument('--only', default='', help='comma separated probe names')
    ap.add_argument('--timeout', type=float, default=0.0, help='upper bound for one answer (default: by load)')
    args = ap.parse_args(argv)
    probe = Probe((args.host, args.port), args.call, args.prompt.encode(), timeout=args.timeout or None)
    results = probe.run([n for n in args.only.split(',') if n] or None)
    for name, ok, detail in results:
        print(f"{'OK  ' if ok else 'FAIL'} {name:<17} {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == '__main__':
    sys.exit(main())
