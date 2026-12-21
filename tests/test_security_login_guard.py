"""
Review L25: PRP login over radio had no rate limit (the IP rules need an IP). The login guard gives a
rising wait per (service, call), fed by the login_fail/login_ok reports. Calls MD<n>xxx, IPs RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

from core.security import report_conn, install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from core.security.login_guard import LoginGuard
from tests.test_security_core import Clock, make_engine

CALL = 'MD2PRP'


class TestGuard(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.guard = LoginGuard(clock=self.clock)

    def test_rising_wait(self):
        waits = []
        for _ in range(9):
            self.guard.fail('prp', CALL)
            waits.append(self.guard.wait('prp', CALL))
        self.assertEqual(waits, [0, 0, 0, 0, 30, 60, 120, 240, 480])
        for _ in range(5):
            self.guard.fail('prp', CALL)
        self.assertEqual(self.guard.wait('prp', CALL), 900)                 # at most 15 min
        self.assertEqual(self.guard.wait('telnet', CALL), 0)                # per service
        self.assertEqual(self.guard.wait('prp', 'md2prp'), 900)            # case of the call

    def test_wait_runs_out_and_forget(self):
        for _ in range(6):
            self.guard.fail('prp', CALL)
        self.clock.add(61)
        self.assertEqual(self.guard.wait('prp', CALL), 0)
        self.guard.fail('prp', CALL)                                        # still counted: 7th -> 120 s
        self.assertEqual(self.guard.wait('prp', CALL), 120)
        self.clock.add(3601)
        self.guard.fail('prp', CALL)
        self.assertEqual(self.guard.wait('prp', CALL), 0)                   # forgotten, 1st failure again

    def test_ok_unlock_and_view(self):
        for _ in range(6):
            self.guard.fail('prp', CALL)
        self.assertEqual(self.guard.waiting(), [{'service': 'prp', 'call': CALL, 'fails': 6, 'left': 60.0}])
        self.assertTrue(self.guard.unlock('prp', CALL))
        self.assertFalse(self.guard.unlock('prp', CALL))
        self.assertEqual(self.guard.wait('prp', CALL), 0)
        self.assertEqual(self.guard.fail('prp', ''), 0)                     # no call: nothing to slow down

    def test_many_calls_do_not_free_a_victim(self):
        guard = LoginGuard(max_entries=3, clock=self.clock)
        for _ in range(6):
            guard.fail('prp', CALL)
        for num in range(10):
            guard.fail('prp', f'MD3X{num}')
        self.assertGreater(guard.wait('prp', CALL), 0)
        self.assertLessEqual(len(guard), 3)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        install(self.api)

    def tearDown(self):
        uninstall()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_radio_login_without_ip_is_slowed_down(self):
        conn = SimpleNamespace(to_call_str=CALL, port_id=1, axip_add=('', 0), via_calls=[])   # radio: no IP
        for _ in range(4):
            report_conn(conn, 'prp', 'login_fail')
        self.assertEqual(self.api.login_wait('prp', CALL), 0)               # 4 failures are free
        report_conn(conn, 'prp', 'login_fail')
        self.assertEqual(self.api.login_wait('prp', CALL), 30)              # at once, before the worker ran
        report_conn(conn, 'prp', 'login_ok')
        self.assertEqual(self.api.login_wait('prp', CALL), 0)
        self.eng.pump()
        self.assertFalse(self.eng.bans.list())                              # no IP, no ban

    def test_unlock_by_sysop_is_audited_and_shown(self):
        for _ in range(7):
            self.api.report('prp', '', 'login_fail', call=CALL)
        self.eng.publish_snapshot()
        self.assertEqual(self.api.snapshot()['login_waits'][0]['call'], CALL)
        self.assertTrue(self.api.admin.login_unlock('prp', CALL))
        self.assertEqual(self.api.login_wait('prp', CALL), 0)
        self.assertEqual(self.eng._audit[-1]['action'], 'login_unlock')

    def test_off_and_null(self):
        for _ in range(7):
            self.api.report('prp', '', 'login_fail', call=CALL)
        self.eng.apply_cfg(dict(self.eng.cfg, enabled=False))
        self.assertEqual(self.api.login_wait('prp', CALL), 0)
        self.assertEqual(NullSecurity().login_wait('prp', CALL), 0.0)


    def test_internal_error_raises_instead_of_no_wait(self):
        # AP-10 A2: 0.0 on an error would switch the brake off unseen; the caller falls back instead
        with mock.patch.object(self.eng.logins, 'wait', side_effect=RuntimeError('boom')):
            with self.assertLogs('PoPT', level='ERROR'):
                with self.assertRaises(RuntimeError):
                    self.api.login_wait('prp', CALL)
        self.assertEqual(self.api.login_wait('prp', CALL), 0)              # works again afterwards

    def test_prp_falls_back_to_its_own_counter(self):
        from prp import prp_auth_handler as pah
        with mock.patch.object(self.eng.logins, 'wait', side_effect=RuntimeError('boom')):
            self.assertIsNone(pah._sec_login_wait(CALL))                   # -> PRP uses _LoginWait


class TestBaseCall(unittest.TestCase):
    def test_ssid_change_does_not_reset(self):
        clock = [1000.0]
        guard = LoginGuard(clock=lambda: clock[0])
        for ssid in range(1, 7):                                    # a new SSID for every attempt
            guard.fail('prp', f'{CALL}-{ssid}')
        self.assertGreater(guard.wait('prp', CALL), 0)
        self.assertEqual(guard.wait('prp', f'{CALL}-15'), guard.wait('prp', CALL))
        self.assertEqual(guard.waiting()[0]['call'], CALL)
        self.assertTrue(guard.unlock('prp', f'{CALL}-3'))
        self.assertEqual(guard.wait('prp', CALL), 0)

class TestGuiModel(unittest.TestCase):
    def test_rows(self):
        from gui.security import model
        rows = model.login_wait_rows({'login_waits': [{'service': 'prp', 'call': CALL, 'fails': 6, 'left': 59.0}]},
                                     s=lambda key: key)
        self.assertEqual(rows[0][0], f'prp|{CALL}')
        self.assertEqual(rows[0][1][:3], (CALL, 'sec_svc_prp', '6'))
        self.assertEqual(model.login_wait_rows({}), [])


if __name__ == '__main__':
    unittest.main()
