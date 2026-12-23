"""
T8 (R42 rights hunt, SECURITY>TELNET-20): only a checked password clears the login brakes.
Before: every login - also call access and guest, without any password - called security.login_ok. That emptied
the own FailLock of the IP and told the security system 'login_ok' (its counters per call and IP reset too):
4 wrong passwords, one guest login, 4 more wrong passwords and never a lock.
Now login_ok only for mode 'password'; call and guest logins stay in the access log with their mode.
Example values only (calls MD..., loopback clients).
"""
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe, ip_group
from ax25.ax25_ports.telnet.telnet_server import TelnetServer
from tests import test_telnet_port as tp

LOCK_COUNT = 5


class _Case(unittest.TestCase):
    # the harness of TestTelnetServer without its tests
    setUp = tp.TestTelnetServer.setUp
    start = tp.TestTelnetServer.start
    client = tp.TestTelnetServer.client
    tearDown = tp.TestTelnetServer.tearDown
    kinds = tp.TestTelnetServer.kinds
    wait = tp.TestTelnetServer.wait

    def wrong(self, n):
        c = self.client()
        for _ in range(n):
            self.assertIsNotNone(c.read_until(b'Call: '))
            c.buf = b''
            c.send(b'MD2SAW\r\n')
            self.assertIsNotNone(c.read_until(b'Password: '))
            c.send(b'falsch\r\n')
            self.assertIsNotNone(c.read_until(b'Login incorrect.', timeout=5))
        c.close()

    def login(self, call: bytes, password: bytes = b''):
        c = self.client()
        self.assertIsNotNone(c.read_until(b'Call: '))
        c.send(call + b'\r\n')
        if password:
            self.assertIsNotNone(c.read_until(b'Password: '))
            c.send(password + b'\r\n')
        self.assertIsNotNone(c.read_until(b'MD1NOD> ', timeout=5), call)
        c.close()

    def locked(self) -> bool:
        return ip_group('127.0.0.1') in self.server.security.faillock.locked_ips()


class TestOwnFailLock(_Case):
    def setUp(self):
        tp.TestTelnetServer.setUp(self)
        self.start(guest_login=True, max_attempts=20, fail_lock_count=LOCK_COUNT)

    def test_call_and_guest_login_do_not_clear_the_brake(self):
        self.wrong(LOCK_COUNT - 1)
        self.login(b'MD9XYZ')                    # guest
        self.login(b'MD1CAL')                    # call access
        self.assertFalse(self.locked())
        self.wrong(1)
        self.assertTrue(self.wait(self.locked), 'the 5th failed password locks the IP')

    def test_password_login_still_clears(self):
        self.wrong(LOCK_COUNT - 1)
        self.login(b'MD2SAW', b'geheim1')
        self.wrong(LOCK_COUNT - 1)
        self.assertFalse(self.locked())


class TestSecuritySystemReport(_Case):
    def start(self, **cfg):
        sec = self.sec = MagicMock(active=True)
        sec.accept.return_value = sec.check_data.return_value = True
        sec.allow.return_value = sec.allow_tx.return_value = True
        sec.is_active.return_value = True
        sec.call_match.return_value = (0, '')
        sec.login_wait.return_value = sec.login_wait_ip.return_value = 0.0
        self.port = tp.FakePort(**cfg)
        self.server = TelnetServer(self.port, user_db=tp.FakeUserDB(), access_log=self.log,
                                   security=TelnetSecurity(9, self.port.telnet_cfg, get_security=lambda: sec,
                                                           probe=fallback_probe))
        self.server.start()

    def reports(self, kind):
        return [c for c in self.sec.report.call_args_list if len(c.args) > 2 and c.args[2] == kind]

    def test_only_the_password_login_is_reported(self):
        self.start(guest_login=True, max_attempts=20, fail_lock_count=50)
        self.login(b'MD9XYZ')
        self.login(b'MD1CAL')
        self.assertEqual(self.reports('login_ok'), [])
        self.assertIn('login_ok:guest', self.kinds())
        self.assertIn('login_ok:call', self.kinds())
        self.login(b'MD2SAW', b'geheim1')
        self.assertTrue(self.wait(lambda: len(self.reports('login_ok')) == 1))
        self.assertEqual(self.reports('login_ok')[0].kwargs.get('call'), 'MD2SAW')


if __name__ == '__main__':
    unittest.main()
