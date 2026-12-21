"""
Fail closed on internal errors (DEV-Cleanup BERICHT_AP10_LOGINPFADE T1/T2).

T1: the security system raises in accept/allow/allow_tx -> the IP is refused (like the web server, fail=False).
T2: the user DB raises -> the login is refused ('unknown'), a blocked call never becomes a guest.
Example values only: calls MD..., IPs RFC 5737.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import log_helpers
from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
from ax25.ax25_ports.telnet.telnet_server import TelnetAuthenticator

IP = '192.0.2.30'


class RaisingSecurity:
    active = True

    def __init__(self, *broken):
        self.broken = set(broken)
        self.calls = []

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)

        def method(*args, **kwargs):
            self.calls.append(name)
            if name in self.broken:
                raise RuntimeError(f'{name} broken')
            return True
        return method


class OldApiSecurity(RaisingSecurity):
    """ Security API before 'accept' (admit falls back to allow + report). """

    def __getattr__(self, name):
        if name == 'accept':
            raise AttributeError(name)
        return super().__getattr__(name)


def hook(sec):
    return TelnetSecurity(1, {}, get_security=lambda: sec, probe=fallback_probe)


class TestSecurityFailsClosed(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()       # the log lines below are throttled per key

    def test_accept_raises_refuses(self):
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(hook(RaisingSecurity('accept')).admit(IP), 'banned')

    def test_allow_raises_refuses_old_api(self):
        sec = OldApiSecurity('allow')
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(hook(sec).admit(IP), 'banned')
        self.assertNotIn('report', sec.calls)                # no tcp_connect for a refused IP

    def test_rx_and_tx_raise_refuse(self):
        h = hook(RaisingSecurity('allow', 'allow_tx'))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(h.rx_allowed(IP))
            self.assertFalse(h.allow_tx(IP))

    def test_log_is_throttled_per_packet(self):
        """ SECURITY>TELNET-2 SOLL-1: rx/tx are checked per packet; a broken check logs once, not per packet. """
        h = hook(RaisingSecurity('allow', 'allow_tx'))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(50):
                self.assertFalse(h.rx_allowed(IP))
                self.assertFalse(h.allow_tx(IP))
        self.assertEqual(len(logs.records), 2)                # one line per check (allow, allow_tx)

    def test_check_data_and_call_state_stay_open_with_log(self):
        """ DEV-Security decision (a)/(b): documented open, logged. """
        h = hook(RaisingSecurity('check_data', 'call_state'))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(h.check_first(IP, b'MD1CAL\r\n'), '')
            self.assertEqual(h.call_block_state('MD1CAL'), 0)
        self.assertEqual(len(logs.records), 2)

    def test_working_security_still_admits(self):
        h = hook(RaisingSecurity())
        self.assertEqual(h.admit(IP), '')
        self.assertTrue(h.rx_allowed(IP))
        self.assertTrue(h.allow_tx(IP))

    def test_no_security_system_admits(self):
        h = TelnetSecurity(1, {}, get_security=lambda: None, probe=fallback_probe)
        self.assertEqual(h.admit(IP), '')
        self.assertTrue(h.rx_allowed(IP))
        self.assertTrue(h.allow_tx(IP))

    def test_report_error_does_not_refuse(self):
        """ Only the checks fail closed; a broken report must not end a session. """
        h = hook(RaisingSecurity('report'))
        with self.assertLogs('PoPT', level='WARNING'):
            h.login_ok(IP, 'MD1CAL')
        self.assertTrue(h.rx_allowed(IP))


class RaisingUserDB:
    def get_entry(self, call, add_new=True):
        raise RuntimeError('user db broken')


class TestUserDbFailsClosed(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def auth(self, user_db, guest=True):
        port = SimpleNamespace(telnet_cfg={'guest_login': guest}, node_station=lambda: 'MD1NOD')
        return TelnetAuthenticator(port, user_db, call_block_state=lambda call: 0,
                                   sysop_rights=lambda call: False)

    def test_blocked_call_is_no_guest_when_db_raises(self):
        a = self.auth(RaisingUserDB(), guest=True)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(a.mode_of('MD2BLK'), 'unknown')
            self.assertTrue(a.needs_password('MD2BLK'))
            self.assertEqual(a.authenticate('MD2BLK', 'egal1'), (False, 'unknown'))
        self.assertEqual(len(logs.records), 1)                # throttled

    def test_guest_still_works_with_db(self):
        db = SimpleNamespace(get_entry=lambda call, add_new=True: None)
        self.assertEqual(self.auth(db, guest=True).mode_of('MD4GST'), 'guest')
        blocked = SimpleNamespace(get_entry=lambda call, add_new=True: SimpleNamespace(blocked=True))
        self.assertEqual(self.auth(blocked, guest=True).mode_of('MD2BLK'), 'blocked')

    def test_no_user_db_unchanged(self):
        self.assertEqual(self.auth(None, guest=True).mode_of('MD4GST'), 'guest')


if __name__ == '__main__':
    unittest.main()
