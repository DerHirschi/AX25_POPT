import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R43 C4 (rights hunt R42, DEV-Rechte FEHLERJAGD_RECHTE_R42.md): the SYS password is read fresh for every challenge,
and a SYS login ends when the stored password was changed or removed since the login (fail closed: unreadable
counts as changed). Before, BaycomLoginServer read it once per connection: after a change the old one still
worked in open sessions and is_auth stayed. Invented passwords and calls only.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_main import BaycomLoginServer as baycom
from cli.cli_main import login_pw as lp

OLD, NEW = 'k3x9qwz7', 'p8m2vtr4'


class TestSysPasswordChange(unittest.TestCase):
    def setUp(self):
        self.pw = [OLD]
        baycom._FAIL_SERIES.clear()
        self.addCleanup(baycom._FAIL_SERIES.clear)
        for name, value in (('report_conn', MagicMock()), ('get_security', MagicMock()),
                            ('is_remote_locked', lambda: False)):
            p = patch.object(baycom, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _get(self, _call):
        value = self.pw[0]
        if isinstance(value, Exception):
            raise value
        return value

    def server(self):
        rights = SimpleNamespace(get_auth_password=self._get)
        cli_main = SimpleNamespace(state_index=1, skip_prompt=False, change_cli_state=lambda i: None,
                                   call_unproven=lambda: False, rights_manager=rights)
        srv = baycom.BaycomLoginServer.__new__(baycom.BaycomLoginServer)
        srv._cliMain, srv._connection, srv._my_call_str, srv._to_call_str = cli_main, None, 'MD1NOD', 'MD2XYZ'
        srv._password, srv._login_password = self.pw[0], None
        srv._own_state_id, srv._fails, srv._attempt_count, srv._is_auth = 50, 0, 0, False
        srv._text_input, srv._positions = '', None
        return srv

    @staticmethod
    def login(srv, password):
        out = srv.cmd_baycomSrv_login()
        if srv._positions is None:
            return out
        srv._text_input = lp.baycom_expected(password, srv._positions)
        srv._check_response()
        return out

    def test_new_password_counts_at_the_next_challenge(self):
        srv = self.server()
        self.pw[0] = NEW                       # changed after the connect, before SYS
        self.login(srv, OLD)
        self.assertFalse(srv.is_auth)          # the old one no longer works
        self.login(srv, NEW)
        self.assertTrue(srv.is_auth)

    def test_change_ends_a_running_sys_login(self):
        srv = self.server()
        self.login(srv, OLD)
        self.assertTrue(srv.is_auth)
        self.pw[0] = NEW
        with self.assertLogs(baycom.logger, 'WARNING'):
            self.assertFalse(srv.is_auth)
        self.pw[0] = OLD                        # back again: still ended, log in again
        self.assertFalse(srv.is_auth)

    def test_removed_or_unreadable_password_ends_it(self):
        for gone in (None, '', RuntimeError('db')):
            with self.subTest(gone=gone):
                self.pw[0] = OLD
                srv = self.server()
                self.login(srv, OLD)
                self.assertTrue(srv.is_auth)
                self.pw[0] = gone
                with self.assertLogs(baycom.logger, 'WARNING'):
                    self.assertFalse(srv.is_auth)

    def test_no_password_no_challenge(self):
        self.pw[0] = None
        srv = self.server()
        self.assertIn('Login not allowed', srv.cmd_baycomSrv_login())

    def test_unchanged_password_keeps_the_login(self):
        srv = self.server()
        self.login(srv, OLD)
        for _ in range(3):
            self.assertTrue(srv.is_auth)
        srv.cmd_baycomSrv_logout()
        self.assertIsNone(srv._login_password)


if __name__ == '__main__':
    unittest.main()
