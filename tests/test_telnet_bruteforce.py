"""
Brute force brake of the telnet login (SECURITY>TELNET-5 T-a, KOORDINATION: TNN node -> PoPT).

Before the password check the auth worker asks the security system how long this call (and IP) has to wait
(sec.login_wait / login_wait_ip). wait > 0: no password check, a short answer, the connection closes; the
attempt is logged but NOT reported again (a stranger must not extend the wait of the real station). Calls
without password (call access, guest) never wait. A raising wait check (B-0318): the own FailLock locks.

Example values only: calls MD..., IPs RFC 5737 (the clients themselves are 127.0.0.1).
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe, LOCAL_BRAKE_SEC
from tests.test_telnet_security_matrix import _MatrixCase, LOOP

IP = '192.0.2.40'


class WaitSecurity:
    """ Security API stub: fixed waits, records the calls; raises where asked. """
    active = True

    def __init__(self, call_wait=0.0, ip_wait=None, broken=()):
        self.call_wait, self.ip_wait, self.broken = call_wait, ip_wait, set(broken)
        self.calls = []

    def _maybe_raise(self, name):
        self.calls.append(name)
        if name in self.broken:
            raise RuntimeError(f'{name} broken')

    def login_wait(self, service, call):
        self._maybe_raise('login_wait')
        return self.call_wait

    def __getattr__(self, name):
        if name == 'login_wait_ip':
            if self.ip_wait is None:
                raise AttributeError(name)          # an older security system without the IP wait

            def login_wait_ip(service, ip):
                self._maybe_raise('login_wait_ip')
                return self.ip_wait
            return login_wait_ip
        if name.startswith('__'):
            raise AttributeError(name)
        if name == 'call_state':
            return lambda *args, **kwargs: 0            # call not on the block list

        def method(*args, **kwargs):
            self.calls.append(name)
            return True
        return method


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestLoginWaitHook(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def hook(self, sec, clock=None, **cfg):
        return TelnetSecurity(1, dict(fail_lock_count=2, **cfg), clock=clock or time.time,
                              get_security=lambda: sec, probe=fallback_probe)

    def test_no_security_system_no_wait(self):
        self.assertEqual(TelnetSecurity(1, {}, get_security=lambda: None).login_wait(IP, 'MD2SAW'), 0.0)

    def test_call_wait_and_ip_wait_larger_wins(self):
        self.assertEqual(self.hook(WaitSecurity(30.0)).login_wait(IP, 'MD2SAW-7'), 30.0)
        self.assertEqual(self.hook(WaitSecurity(30.0, 50.0)).login_wait(IP, 'MD2SAW'), 50.0)
        self.assertEqual(self.hook(WaitSecurity(0.0, 0.0)).login_wait(IP, 'MD2SAW'), 0.0)

    def test_wait_check_raises_own_faillock_locks(self):
        """ B-0318: never "no brake" - after a broken wait check the own FailLock locks, also beside the engine. """
        clock = Clock()
        for broken in (('login_wait',), ('login_wait_ip',)):
            h = self.hook(WaitSecurity(0.0, 0.0, broken=broken), clock=clock)
            self.assertTrue(h.external)
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertEqual(h.login_wait(IP, 'MD2SAW'), 0.0)
            h.login_fail(IP, 'MD2SAW', 'bad_pw')
            self.assertTrue(h.login_fail(IP, 'MD2SAW', 'bad_pw'), broken)
            self.assertEqual(h.admit(IP), 'locked')
            log_helpers._THROTTLE.reset()

    def test_local_brake_ends(self):
        clock = Clock()
        h = self.hook(WaitSecurity(broken=('login_wait',)), clock=clock)
        with self.assertLogs('PoPT', level='WARNING'):
            h.login_wait(IP, 'MD2SAW')
        clock.now += LOCAL_BRAKE_SEC + 1
        for _ in range(5):                              # the engine brakes again, the own FailLock stays out
            self.assertFalse(h.login_fail(IP, 'MD2SAW', 'bad_pw'))

    def test_bad_value_counts_as_error(self):
        h = self.hook(WaitSecurity('viel'))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(h.login_wait(IP, 'MD2SAW'), 0.0)
        self.assertTrue(h._local_brake())


class TestServerWait(_MatrixCase):
    def start_with(self, sec, **cfg):
        self.sec = sec
        self.start(**cfg)

    def test_waiting_call_is_refused_without_password_check(self):
        sec = WaitSecurity(call_wait=45.0)
        self.start_with(sec)
        with mock.patch('ax25.ax25_ports.telnet.telnet_auth.verify_password') as verify:
            c = self.login_password('geheim1')                 # even the right password: not checked now
            self.assertIsNotNone(c.read_until(b'try again in 45 s.', timeout=5))
            self.assertTrue(c.closed())
        verify.assert_not_called()
        self.assertTrue(self.wait(lambda: any((e.get('d') or {}).get('reason') == 'wait'
                                              for e in self.log.recent(0))))
        self.assertNotIn('report', sec.calls)                  # no login_fail report: the wait is not extended

    def test_logbook_line_throttled_access_log_complete(self):
        """ SECURITY NIT-1: one log book line per IP while it waits, every attempt in the access log. """
        self.start_with(WaitSecurity(call_wait=45.0))
        with self.assertLogs('Logbook', level='WARNING') as logs:
            for _ in range(5):
                c = self.login_password('falsch1')
                self.assertTrue(c.closed(5))
        self.assertEqual(len([r for r in logs.records if '(wait)' in r.getMessage()]), 1)
        self.assertTrue(self.wait(lambda: len([e for e in self.log.recent(0)
                                               if (e.get('d') or {}).get('reason') == 'wait']) == 5))

    def test_long_wait_shown_without_number(self):
        self.start_with(WaitSecurity(call_wait=600.0))
        c = self.login_password('falsch1')
        self.assertIsNotNone(c.read_until(b'try again later.', timeout=5))
        self.assertTrue(c.closed())

    def test_call_access_never_waits(self):
        sec = WaitSecurity(call_wait=45.0, ip_wait=45.0)
        self.start_with(sec)
        c = self.login_call('MD1CAL')
        self.assertTrue(self.wait(lambda: self.port.sessions, 5))
        self.assertNotIn('login_wait', sec.calls)
        c.close()

    def test_no_wait_normal_login(self):
        self.start_with(WaitSecurity(0.0, 0.0))
        self.login_password('geheim1')
        self.assertTrue(self.wait(lambda: self.port.sessions, 5))


class TestRealEngineAcrossConnections(_MatrixCase):
    """ Gegenprobe with the real engine: login_fail stays 'warn' (N47), yet a brute force over new
    connections ends in the LoginGuard wait after FREE failures. """

    def test_reconnecting_attacker_has_to_wait(self):
        self.engine()
        self.start(max_attempts=1)                             # one try per connection: reconnect each time
        tries = 0
        for tries in range(1, 12):
            c = self.login_password('falsch1')
            self.assertTrue(c.closed(5))
            self.eng.pump()
            if b'try again' in c.buf:
                break
        self.assertIn(b'try again', c.buf)
        self.assertGreater(tries, 5)                           # FREE failures are not braked
        self.assertFalse(self.eng.bans.is_banned(LOOP))       # a wait, no ban (N47 'warn')


if __name__ == '__main__':
    unittest.main()
