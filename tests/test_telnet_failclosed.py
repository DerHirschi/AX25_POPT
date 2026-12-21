"""
Fail closed on internal errors (DEV-Cleanup BERICHT_AP10_LOGINPFADE T1/T2).

T1: the security system raises in accept/allow/allow_tx -> the IP is refused (like the web server, fail=False).
T2: the user DB raises -> the login is refused ('unknown'), a blocked call never becomes a guest.
Example values only: calls MD..., IPs RFC 5737.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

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


class TestOtherPathsB0318(unittest.TestCase):
    """ Review rule B-0318 on the remaining telnet login/lock paths: an error never lets someone in. """

    def setUp(self):
        log_helpers._THROTTLE.reset()

    def test_report_raises_own_faillock_locks(self):
        """ With the security system the own FailLock does not lock (its rules do) - unless the report raised. """
        h = TelnetSecurity(1, {'fail_lock_count': 2}, get_security=lambda: RaisingSecurity('report'),
                           probe=fallback_probe)
        self.assertTrue(h.external)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertFalse(h.login_fail(IP, 'MD1CAL', 'bad_pw'))
            self.assertTrue(h.login_fail(IP, 'MD1CAL', 'bad_pw'))
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(h.admit(IP), 'locked')

    def test_report_works_engine_locks_not_faillock(self):
        h = TelnetSecurity(1, {'fail_lock_count': 2}, get_security=lambda: RaisingSecurity(), probe=fallback_probe)
        for _ in range(5):
            self.assertFalse(h.login_fail(IP, 'MD1CAL', 'bad_pw'))
        self.assertEqual(h.admit(IP), '')

    def test_get_security_raises_own_faillock(self):
        def broken():
            raise RuntimeError('security broken')
        h = TelnetSecurity(1, {'fail_lock_count': 2}, get_security=broken, probe=fallback_probe)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertFalse(h.external)
            h.login_fail(IP, 'MD1CAL', 'bad_pw')
            self.assertTrue(h.login_fail(IP, 'MD1CAL', 'bad_pw'))
            self.assertEqual(h.admit(IP), 'locked')
        self.assertEqual(len(logs.records), 1)

    def test_probe_and_block_list_errors_logged(self):
        def bad_probe(data, expect):
            raise RuntimeError('probe broken')
        h = TelnetSecurity(1, {}, get_security=lambda: None, probe=bad_probe)
        with self.assertLogs('PoPT', level='WARNING') as logs, \
                patch('cfg.popt_config.POPT_CFG.get_block_list_by_id', side_effect=RuntimeError('cfg broken')):
            self.assertEqual(h.check_first(IP, b'MD1CAL'), '')
            self.assertEqual(h.call_block_state('MD1CAL'), 0)
        self.assertEqual(len(logs.records), 2)

    def test_own_calls_unreadable_refuses(self):
        from ax25.ax25_ports.telnet import own_calls
        with patch.object(own_calls, 'own_station_calls', side_effect=RuntimeError('cfg broken')), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertTrue(own_calls.own_call('MD4GST'))                # reserved = refused
            self.assertTrue(own_calls.guest_refused('MD4GST'))
        self.assertEqual(len(logs.records), 2)

    def test_rights_check_raises_no_guest(self):
        from ax25.ax25_ports.telnet import own_calls

        def broken(call):
            raise RuntimeError('rights broken')
        with patch.object(own_calls, 'own_station_calls', return_value=set()), \
                patch.object(own_calls, '_bbs_calls', return_value=set()), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertTrue(own_calls.guest_refused('MD4GST', broken))

    def test_unreadable_hash_refuses_with_log(self):
        from ax25.ax25_ports.telnet import telnet_auth
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertFalse(telnet_auth.verify_password('geheim1', 'pbkdf2_sha256$x$y$z'))
            self.assertFalse(telnet_auth.verify_password('geheim1', 'kaputt'))
        self.assertEqual(len(logs.records), 1)
        self.assertFalse(telnet_auth.verify_password('geheim1', None))       # no hash: no log line

    def test_authenticate_raises_refused(self):
        """ TelnetServer._auth_loop: an exception in authenticate -> refused, one ERROR line. """
        from ax25.ax25_ports.telnet.telnet_server import TelnetServer
        import queue
        srv = TelnetServer.__new__(TelnetServer)
        srv.port_id = 1
        srv._stop = SimpleNamespace(is_set=lambda: False)
        srv._auth_q, srv._result_q = queue.Queue(), queue.Queue()
        srv.auth = SimpleNamespace(authenticate=lambda call, pw: (_ for _ in ()).throw(RuntimeError('db')))
        for _ in range(3):
            srv._auth_q.put(('s', 'MD2SAW', 'geheim1'))
        srv._auth_q.put(None)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            srv._auth_loop()
        self.assertEqual([srv._result_q.get_nowait() for _ in range(3)], [('s', False, 'error')] * 3)
        self.assertEqual(len(logs.records), 1)


if __name__ == '__main__':
    unittest.main()
