"""
Telnet findings of the security hardening review R40 (SECURITY>TELNET-10).

MUSS-1: SecurityAPI.active is True even when the security system is switched off. The own FailLock asks
        sec.is_active(); off, missing or raising -> it locks (B-0318: never "no brake"). The login waits of the
        security system are asked in both states (SECURITY>TELNET-11).
MUSS-2: failed logins of all kinds go to the log book once per address and minute (bad_call, timeout come in
        internet speed); logins without password as well. Invalid calls count against the address wait.
SOLL-2: a FailLock lock also ends the open sessions of that address.
SOLL-3: IPv6 counts per /64.

Example values only: calls MD..., IPs RFC 5737 / RFC 3849 (the clients themselves are 127.0.0.1).
"""
import time
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe, ip_group
from tests.test_telnet_bruteforce import WaitSecurity, Clock
from tests.test_telnet_security_matrix import _MatrixCase, LOOP

IP = '192.0.2.41'
BAD_CALL = 'MD1Ä'.encode()


class OffSecurity(WaitSecurity):
    """ A security system that is there (active = True) but switched off. """

    def __init__(self, on=False, raises=False, **kwargs):
        super().__init__(**kwargs)
        self.on, self.raises = on, raises

    def is_active(self):
        if self.raises:
            raise RuntimeError('is_active broken')
        return self.on


class NoIsActive(WaitSecurity):
    """ An older security system without is_active(). """

    def __getattr__(self, name):
        if name == 'is_active':
            raise AttributeError(name)
        return super().__getattr__(name)


class TestBrakeHook(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def hook(self, sec, clock=None):
        return TelnetSecurity(1, dict(fail_lock_count=2), clock=clock or time.time, get_security=lambda: sec,
                              probe=fallback_probe)

    def locks_after_two(self, h) -> bool:
        h.login_fail(IP, 'MD2SAW', 'bad_pw')
        return h.login_fail(IP, 'MD2SAW', 'bad_pw')

    def test_switched_off_own_faillock_locks(self):
        sec = OffSecurity(on=False, call_wait=45.0, ip_wait=45.0)
        h = self.hook(sec)
        self.assertTrue(h.external)
        self.assertFalse(h.braking)
        self.assertEqual(h.login_wait(IP, 'MD2SAW'), 45.0)          # its login brake works when off (c076366a)
        self.assertTrue(self.locks_after_two(h))
        self.assertEqual(h.admit(IP), 'locked')

    def test_switched_on_no_double_lock(self):
        h = self.hook(OffSecurity(on=True))
        self.assertTrue(h.braking)
        self.assertFalse(self.locks_after_two(h))

    def test_is_active_raises_or_missing_own_faillock_locks(self):
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertTrue(self.locks_after_two(self.hook(OffSecurity(on=True, raises=True))))
        self.assertTrue(self.locks_after_two(self.hook(NoIsActive())))

    def test_ip_wait(self):
        self.assertEqual(self.hook(OffSecurity(on=True, ip_wait=30.0)).ip_wait(IP), 30.0)
        self.assertEqual(self.hook(OffSecurity(on=False, ip_wait=30.0)).ip_wait(IP), 30.0)
        self.assertEqual(self.hook(OffSecurity(on=True)).ip_wait(IP), 0.0)          # no login_wait_ip at all
        self.assertEqual(TelnetSecurity(1, {}, get_security=lambda: None).ip_wait(IP), 0.0)

    def test_ip_wait_raises_local_brake(self):
        clock = Clock()
        h = self.hook(OffSecurity(on=True, ip_wait=0.0, broken=('login_wait_ip',)), clock=clock)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(h.ip_wait(IP), 0.0)
        self.assertTrue(self.locks_after_two(h))

    def test_lock_ends_open_sessions(self):
        h = self.hook(OffSecurity(on=False))
        self.assertTrue(h.rx_allowed(IP))
        self.locks_after_two(h)
        self.assertFalse(h.rx_allowed(IP))
        self.assertTrue(h.rx_allowed('192.0.2.42'))

    def test_ipv6_per_64(self):
        self.assertEqual(ip_group('192.0.2.41'), '192.0.2.41')
        self.assertEqual(ip_group('2001:db8:1:2:aaaa::1'), '2001:db8:1:2::/64')
        self.assertEqual(ip_group('kein-ip:'), 'kein-ip:')
        h = self.hook(None)
        h.login_fail('2001:db8:1:2::a', 'MD2SAW', 'bad_pw')
        self.assertTrue(h.login_fail('2001:db8:1:2::b', 'MD2SAW', 'bad_pw'))
        self.assertEqual(h.admit('2001:db8:1:2:ffff::c'), 'locked')
        self.assertEqual(h.admit('2001:db8:1:3::a'), '')


class TestServer(_MatrixCase):
    def bad_calls(self, c, n) -> bool:
        """ n invalid calls; True if the server answered 'try again' (address wait). """
        for _ in range(n):
            if c.read_until(b'Call: ', timeout=5) is None:
                return b'try again' in c.buf
            if c.read_until(b'try again', timeout=0.2) is not None:
                return True                               # sending now would reset the socket, the text is lost
            c.buf = b''
            c.send(BAD_CALL + b'\r\n')
        return False

    def test_switched_off_engine_still_brakes(self):
        """ MUSS-1 with the real engine: security.enabled False - the own FailLock locks the address. """
        self.engine()
        cfg = dict(self.eng.cfg)
        cfg['enabled'] = False
        self.eng.apply_cfg(cfg)
        self.start(max_attempts=1)
        for _ in range(3):                                            # fail_lock_count of FakePort
            c = self.login_password('falsch1')
            self.assertTrue(c.closed(5))
        self.assertIn(LOOP, self.server.security.faillock.locked_ips())
        c = self.client()
        self.assertTrue(c.closed(5))
        self.assertNotIn(b'Call: ', c.buf)

    def test_bad_calls_count_against_address(self):
        """ MUSS-2 with the real engine: invalid calls end in the address wait, no endless tries over new
        connections (max_attempts ends only one connection). """
        self.engine()
        self.start(max_attempts=10, fail_lock_count=100)
        for conn in range(5):
            c = self.login_call(BAD_CALL.decode())
            waits = self.bad_calls(c, 12)
            self.assertTrue(c.closed(5))
            if waits:
                break
        self.assertTrue(waits)
        self.assertGreaterEqual(conn, 1)                              # IP_FREE failures are not braked

    def test_logbook_one_line_per_address(self):
        self.start(with_security=False, max_attempts=10, fail_lock_count=100)
        with self.assertLogs('Logbook', level='INFO') as logs:
            c = self.login_call(BAD_CALL.decode())
            self.bad_calls(c, 9)                                       # 10 in all: max_attempts closes
            self.assertTrue(c.closed(5))
            for _ in range(3):
                c = self.login_call('MD1CAL')                          # login without password
                self.assertTrue(self.wait(lambda: self.port.sessions, 5))
                c.close()
                self.port.sessions.clear()
                self.port._reserved.clear()
        lines = [r.getMessage() for r in logs.records]
        self.assertEqual(len([m for m in lines if 'login failed' in m]), 1, lines)
        self.assertEqual(len([m for m in lines if 'logged in' in m]), 1, lines)
        self.assertNotIn('127.0.0.1', ' '.join(m for m in lines if 'logged in' in m))   # masked
        self.assertTrue(self.wait(lambda: len([e for e in self.log.recent(0)
                                               if (e.get('d') or {}).get('reason') == 'bad_call']) == 10))


if __name__ == '__main__':
    unittest.main()
