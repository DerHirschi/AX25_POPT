import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
HAERTE R40 MUSS-1 (DEV-Security): SYS/Baycom guessing over Telnet had no brake (5 misses per connection, a
reconnect reset it). Now: from the 5th compared miss of a base call on, answers are not compared for a
while (30 s, doubling, at most 1 h), over all connections and SSIDs, always (also with the security
system off). Silent: the station still gets its challenge, nothing is shown, logged or reported for a
single miss (user decision 2026-12-19). The > 20 series line stays. A Telnet guest (call only claimed)
gets no SYS; reports carry the Telnet IP. Invented calls, IPs from 192.0.2.0/24.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_main import BaycomLoginServer as mod
from cli.cli_main import login_pw as lp
from log_assert import assert_no_logs

PW = 'k3x9qwz7'
IP = '192.0.2.17'


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class SysBrakeBase(unittest.TestCase):
    def setUp(self):
        mod._FAIL_SERIES.clear()
        self.addCleanup(mod._FAIL_SERIES.clear)
        self.clock = Clock()
        p = patch.object(mod, '_clock', self.clock)
        p.start()
        self.addCleanup(p.stop)
        self.reports = []
        p = patch.object(mod, 'report_conn', lambda conn, service, kind, **d: self.reports.append((kind, '', d)))
        p.start()
        self.addCleanup(p.stop)
        self.sec = MagicMock()
        self.sec.report.side_effect = lambda service, ip, kind, **d: self.reports.append((kind, ip, d))
        p = patch.object(mod, 'get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)

    def server(self, call='MD2XYZ-1', conn=None, unproven=False):
        srv = mod.BaycomLoginServer.__new__(mod.BaycomLoginServer)
        srv._password, srv._own_state_id, srv._fails, srv._attempt_count = PW, 50, 0, 0
        srv._is_auth, srv._connection, srv._my_call_str, srv._to_call_str = False, conn, 'MD1NOD', call
        srv._text_input, srv._positions = '', None
        srv._cliMain = SimpleNamespace(state_index=1, skip_prompt=False, change_cli_state=lambda i: None,
                                       call_unproven=lambda: unproven,
                                       rights_manager=SimpleNamespace(get_auth_password=lambda c: PW))
        return srv

    @staticmethod
    def answer(srv, right: bool):
        out = srv.cmd_baycomSrv_login()
        assert 'Enter password chars>' in out, out
        srv._text_input = ('xx' + lp.baycom_expected(PW, srv._positions) + 'yy') if right else 'wrong'
        srv._check_response()
        return srv.is_auth

    def misses(self, n, call='MD2XYZ-1'):
        for _ in range(n):
            srv = self.server(call)                 # a new connection each time: no per-connection limit
            self.assertFalse(self.answer(srv, False))


class TestBrake(SysBrakeBase):
    def test_four_misses_then_right_answer_gets_in(self):
        """ fake answers before the real one (Baycom practice) keep working """
        self.misses(4)
        self.assertTrue(self.answer(self.server(), True))
        self.assertEqual([k for k, _i, _d in self.reports], ['login_ok'])

    def test_after_five_misses_even_the_right_answer_waits(self):
        self.misses(5)
        srv = self.server()
        with assert_no_logs(self, 'PoPT', level='INFO'):
            self.assertFalse(self.answer(srv, True))            # silent: challenge as always, no match
        self.assertEqual(self.reports, [])
        self.clock.t += mod.SYS_BRAKE_BASE_S + 1
        self.assertTrue(self.answer(self.server(), True))

    def test_reconnect_and_ssid_do_not_reset(self):
        self.misses(3, 'MD2XYZ-1')
        self.misses(2, 'MD2XYZ-7')
        self.assertFalse(self.answer(self.server('MD2XYZ'), True))
        self.assertTrue(mod._braked('md2xyz-3'))
        self.assertFalse(mod._braked('MD3ABC'))                 # per call

    def test_wait_doubles_per_compared_miss_and_is_capped(self):
        self.misses(5)
        key = mod._base_call('MD2XYZ-1')
        self.assertEqual(mod._FAIL_SERIES[key][2] - self.clock.t, 30.0)
        self.clock.t += 31
        self.misses(1)
        self.assertEqual(mod._FAIL_SERIES[key][2] - self.clock.t, 60.0)
        for _ in range(20):
            self.clock.t += 4000
            self.misses(1)
        self.assertEqual(mod._FAIL_SERIES[key][2] - self.clock.t, mod.SYS_BRAKE_MAX_S)

    def test_very_long_series_does_not_overflow(self):
        """ SECURITY>CLI-11 NIT: 30 * 2 ** 1030 does not fit a float """
        mod._FAIL_SERIES['MD2XYZ'] = [5000, 5000, 0.0]
        self.misses(1)
        self.assertEqual(mod._FAIL_SERIES['MD2XYZ'][2] - self.clock.t, mod.SYS_BRAKE_MAX_S)

    def test_answers_in_the_brake_do_not_raise_it(self):
        """ only compared misses raise the wait: a flood in the brake cannot lock the sysop out for long """
        self.misses(5)
        until = mod._FAIL_SERIES['MD2XYZ'][2]
        self.misses(10)
        self.assertEqual(mod._FAIL_SERIES['MD2XYZ'][2], until)
        self.assertEqual(mod._FAIL_SERIES['MD2XYZ'][1], 5)

    def test_series_line_after_20_still_comes_once(self):
        """ user decision 2026-12-19: more than 20 in a row -> one WARNING and one series report """
        self.misses(20)
        self.assertEqual(self.reports, [])
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.misses(5)
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn('wrong', logs.output[0])
        self.assertEqual([(k, d.get('count')) for k, _i, d in self.reports], [('login_fail_series', 21)])

    def test_brake_without_security_system(self):
        """ B-0318: the brake is our own, the security system (off, missing) does not switch it off """
        self.sec.is_active.return_value = False
        self.misses(5)
        self.assertFalse(self.answer(self.server(), True))

    def test_login_ok_ends_the_brake_history(self):
        self.misses(4)
        self.assertTrue(self.answer(self.server(), True))
        self.misses(4)
        self.assertTrue(self.answer(self.server(), True))


class TestTelnet(SysBrakeBase):
    @staticmethod
    def telnet_conn(sessions):
        port = SimpleNamespace(port_kind='TELNET', get_telnet_sessions=lambda: sessions)
        return SimpleNamespace(own_port=port, to_call_str='MD2XYZ-1', port_id=4)

    def test_guest_gets_no_sys(self):
        srv = self.server(unproven=True)
        self.assertIn('not allowed', srv.cmd_baycomSrv_login())
        self.assertIsNone(srv._positions)

    def test_unproven_check_failing_refuses(self):
        srv = self.server()
        srv._cliMain.call_unproven = MagicMock(side_effect=RuntimeError('x'))
        self.assertIn('not allowed', srv.cmd_baycomSrv_login())

    def test_reports_carry_the_telnet_ip(self):
        conn = self.telnet_conn([{'call': 'MD2XYZ-1', 'ip': IP}, {'call': 'MD3ABC', 'ip': '192.0.2.99'}])
        self.assertTrue(self.answer(self.server(conn=conn), True))
        self.assertEqual(self.reports, [('login_ok', IP, {'port_id': 4, 'call': 'MD2XYZ-1'})])

    def test_two_sessions_same_call_no_ip(self):
        conn = self.telnet_conn([{'call': 'MD2XYZ-1', 'ip': IP}, {'call': 'MD2XYZ-1', 'ip': '192.0.2.99'}])
        self.assertEqual(mod.telnet_ip(conn), '')
        self.assertEqual(mod.telnet_ip(SimpleNamespace(own_port=SimpleNamespace(port_kind='AXIP'))), '')


class TestInputCap(SysBrakeBase):
    def test_answer_without_line_end_is_bounded(self):
        srv = self.server()
        srv.cmd_baycomSrv_login()
        srv._cliMain.raw_input = b'x' * 200
        srv._get_encoding = lambda: ('UTF-8', 'ignore')
        for _ in range(20):
            self.assertEqual(srv.cli_state_baycom_auth_response(), '')
        self.assertEqual(len(srv._text_input), mod.TEXT_INPUT_MAX)


if __name__ == '__main__':
    unittest.main()
