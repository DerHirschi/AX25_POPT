import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Global switch 'lock remote control for all connections' (KOORDINATION>SECURITY-43 point 5, DEV-Security):
core/security/remote_lock and its hooks in the SYS login, the CLI sysop rights, the PRP login and PRP-Admin.
Fail closed: a broken state file and any error count as locked. Invented calls (MD<n>xxx).
"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_main import BaycomLoginServer as baycom
from cli.cli_main import login_pw as lp
from cli.cli_main.cliMain import DefaultCLI
from core.security import remote_lock as rl
from prp import prp_auth_handler as prp_auth
from prp.prp_admin import prpAdmin_handler as prp_admin
from web import api_sys
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

PW = 'k3x9qwz7'


class LockBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'security', rl.FILE_NAME)
        old = rl._path
        rl.set_path(self.path)
        self.addCleanup(rl.set_path, old)
        self.sec = MagicMock()
        p = patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)

    def write(self, text):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(text)
        rl.set_path(self.path)


class TestState(LockBase):
    def test_factory_state_unlocked(self):
        self.assertFalse(rl.is_remote_locked())
        self.assertEqual(rl.lock_state()['locked'], False)

    def test_switch_on_is_stored_owner_only_and_survives_a_restart(self):
        with self.assertLogs(rl.logger, 'WARNING'):
            self.assertTrue(rl.set_remote_locked(True, by='gui'))
        self.assertTrue(rl.is_remote_locked())
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f)['locked'], True)
        if os.name != 'nt':
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        rl.set_path(self.path)                      # 'restart': read again
        with self.assertLogs(rl.logger, 'WARNING'):
            self.assertTrue(rl.load())
        self.assertTrue(rl.is_remote_locked())
        self.assertEqual(rl.lock_state()['by'], 'gui')

    def test_switch_off(self):
        with self.assertLogs(rl.logger, 'WARNING'):
            rl.set_remote_locked(True, by='gui')
            rl.set_remote_locked(False, by='gui')
        self.assertFalse(rl.is_remote_locked())
        rl.set_path(self.path)
        self.assertFalse(rl.is_remote_locked())

    def test_audited(self):
        with self.assertLogs(rl.logger, 'WARNING'):
            rl.set_remote_locked(True, by='gui')
        self.sec.audit.assert_called_once_with('security', 'remote_lock_on', call='gui', old='off', new='on')   # R62b

    def test_by_is_cleaned(self):
        with self.assertLogs(rl.logger, 'WARNING'):
            rl.set_remote_locked(True, by='gu\x1bi\r\n' + 'x' * 80)
        self.assertEqual(rl.lock_state()['by'], 'gui' + 'x' * (rl.BY_MAX - 3))

    def test_broken_file_is_locked(self):
        self.write('{not json')
        with self.assertLogs(rl.logger, 'ERROR'):
            self.assertTrue(rl.is_remote_locked())
        self.assertTrue(rl.lock_state()['error'])

    def test_file_without_valid_state_is_locked(self):
        for text in ('[]', '{}', '{"locked": "no"}', '{"locked": 0}'):
            with self.subTest(text=text):
                self.write(text)
                with self.assertLogs(rl.logger, 'ERROR'):
                    self.assertTrue(rl.is_remote_locked())

    def test_unreadable_file_is_locked(self):
        self.write('{"locked": false}')
        with patch('builtins.open', side_effect=PermissionError(13, 'denied')):
            with self.assertLogs(rl.logger, 'ERROR'):
                self.assertTrue(rl.is_remote_locked())

    def test_lock_error_names_the_real_way_out(self):
        # L12 (Lücken-Audit R42 Teil 2): the line named no real place to switch; now the side bar page and the console
        for text in ('{not json', '{}'):
            with self.subTest(text=text):
                self.write(text)
                with self.assertLogs(rl.logger, 'ERROR') as logs:
                    self.assertTrue(rl.is_remote_locked())
                line = '\n'.join(logs.output)
                self.assertIn('--remote-lock', line)               # both real ways: console and side bar
                self.assertIn('Global > Betrieb', line)

    def test_error_in_the_check_counts_as_locked(self):
        with patch.object(rl, '_current', side_effect=RuntimeError('x')):
            with self.assertLogs(rl.logger, 'ERROR'):
                self.assertTrue(rl.is_remote_locked())
            self.assertTrue(rl.lock_state()['locked'])

    def test_failed_save_applies_at_once_and_says_so(self):
        with patch('core.security.store.write_json_atomic', side_effect=OSError(28, 'full')):
            with self.assertLogs(rl.logger, 'WARNING') as cm:
                self.assertFalse(rl.set_remote_locked(True, by='gui'))
        self.assertTrue(rl.is_remote_locked())
        self.assertIn('not saved', rl.lock_state()['error'])
        self.assertTrue(any('ERROR' in line for line in cm.output))

    def test_audit_error_does_not_stop_the_switch(self):
        self.sec.audit.side_effect = RuntimeError('x')
        with self.assertLogs(rl.logger, 'WARNING'):
            self.assertTrue(rl.set_remote_locked(True, by='gui'))
        self.assertTrue(rl.is_remote_locked())


def locked(value=True):
    return patch.multiple('cli.cli_main.BaycomLoginServer', is_remote_locked=lambda: value,
                          remote_lock_refused=lambda *a, **k: None)


class TestSysLogin(unittest.TestCase):
    def server(self):
        srv = baycom.BaycomLoginServer.__new__(baycom.BaycomLoginServer)
        srv._password, srv._own_state_id, srv._fails, srv._attempt_count = PW, 50, 0, 0
        srv._is_auth, srv._connection, srv._my_call_str, srv._to_call_str = False, None, 'MD1NOD', 'MD2XYZ'
        srv._text_input, srv._positions = '', None
        srv._cliMain = SimpleNamespace(state_index=1, skip_prompt=False, change_cli_state=lambda i: None,
                                       call_unproven=lambda: False,
                                       rights_manager=SimpleNamespace(get_auth_password=lambda c: PW))
        return srv

    def setUp(self):
        baycom._FAIL_SERIES.clear()
        self.addCleanup(baycom._FAIL_SERIES.clear)
        for name in ('report_conn', 'get_security'):
            p = patch.object(baycom, name, MagicMock())
            p.start()
            self.addCleanup(p.stop)

    def test_no_challenge_while_locked(self):
        srv = self.server()
        with locked():
            out = srv.cmd_baycomSrv_login()
        self.assertIn('Remote control is locked', out)
        self.assertNotIn('Enter password', out)
        self.assertIsNone(srv._positions)
        self.assertEqual(srv._fails, 0)

    def test_running_sys_login_ends_and_stays_ended(self):
        srv = self.server()
        with locked(False):
            srv.cmd_baycomSrv_login()
            srv._text_input = lp.baycom_expected(PW, srv._positions)
            srv._check_response()
            self.assertTrue(srv.is_auth)
        with locked():
            with self.assertLogs(baycom.logger, 'WARNING'):
                self.assertFalse(srv.is_auth)
        with locked(False):
            self.assertFalse(srv.is_auth)          # lifted: log in again

    def test_lock_while_the_challenge_is_open(self):
        srv = self.server()
        with locked(False):
            srv.cmd_baycomSrv_login()
        srv._text_input = lp.baycom_expected(PW, srv._positions)
        with locked():
            srv._check_response()
            self.assertFalse(srv.is_auth)

    def test_unlocked_login_works(self):
        srv = self.server()
        with locked(False):
            srv.cmd_baycomSrv_login()
            srv._text_input = lp.baycom_expected(PW, srv._positions)
            srv._check_response()
            self.assertTrue(srv.is_auth)


class TestCliSysopRight(unittest.TestCase):
    def cli(self, sys_login=True, right=True):
        return SimpleNamespace(
            _BaycomAuth_srv=SimpleNamespace(is_auth=sys_login), _connection=SimpleNamespace(to_call_str='MD2XYZ'),
            is_unproven_guest=lambda: False, conn_call_unproven=lambda: False, _fixed_rights_level='',
            rights_manager=SimpleNamespace(is_cli_right=lambda *a, **k: right, cli_right_named=lambda *a, **k: right),
            _sysop_right_error=lambda *a: None,
            _sys_login_sysop=lambda: True)      # E12.08: MD2XYZ is an admin, SYS makes him the sysop

    def check(self, lock, *args, **kwargs):
        with patch('cli.cli_main.cliMain.is_remote_locked', lambda: lock), \
                patch('cli.cli_main.cliMain.remote_lock_refused', lambda *a, **k: None):
            return DefaultCLI.sysop_right(self.cli(*args, **kwargs), *self.right_args)

    def test_sys_and_rights_refused_while_locked(self):
        for self.right_args in ((), ('routing_sysop',), ('beacon_sysop', True)):
            with self.subTest(args=self.right_args):
                self.assertFalse(self.check(True, sys_login=True, right=True))

    def test_unlocked_as_before(self):
        self.right_args = ()
        self.assertTrue(self.check(False, sys_login=True))
        self.right_args = ('routing_sysop',)
        self.assertTrue(self.check(False, sys_login=False, right=True))
        self.assertFalse(self.check(False, sys_login=False, right=False))


class TestPrp(unittest.TestCase):
    def auth(self, login_ok=True):
        a = prp_auth.PRPAuthHandler.__new__(prp_auth.PRPAuthHandler)
        a._call = 'MD2XYZ'
        own = {'login_ok': login_ok}
        a._state_manager = SimpleNamespace(get_own=own.get, set_own=own.__setitem__, drop_unallowed=lambda: {})
        a._prp_root = SimpleNamespace(is_handshake=True, uid='U1', prp_tx=lambda *a, **k: None,
                                      prp_rights=SimpleNamespace(is_blocked=lambda c: False,
                                                                 get_auth_password=lambda c: PW,
                                                                 get_prp_secret=secret_of(lambda c: PW)))
        a._fails = SimpleNamespace(wait=lambda c: 0)
        a._nonces = SimpleNamespace(done=lambda n: None)
        a._srv_nonce = None
        a.admin_sig = prp_auth.AdminSigner()
        a._fp_salt = b'0' * 16
        a._login_gen = 1
        a._login_pw_fp = a._pw_fingerprint(a._server_password)       # N169: the fingerprint is over H
        return a

    @staticmethod
    def lock(value):
        return patch.multiple(prp_auth, is_remote_locked=lambda: value, remote_lock_refused=lambda *a, **k: None,
                              _sec_login_wait=lambda c: None)

    def test_login_no_longer_counts_while_locked(self):
        """ P5 (R43, SECURITY>PRP-51): the lock ends the login - after unlocking it does not come back """
        a = self.auth()
        with self.lock(False), patch.object(prp_auth, 'lock_generation', lambda: 1):
            self.assertTrue(a.is_authenticated('MD2XYZ'))
        with self.lock(True), patch.object(prp_auth, 'lock_generation', lambda: 2):
            self.assertFalse(a.is_authenticated('MD2XYZ'))
        with self.lock(False), patch.object(prp_auth, 'lock_generation', lambda: 2):
            self.assertFalse(a.is_authenticated('MD2XYZ'))

    def test_no_new_login_while_locked(self):
        a = self.auth(login_ok=False)
        with self.lock(True):
            self.assertEqual(a._login_refusal(), 'remote control locked')
        with self.lock(False):
            self.assertIsNone(a._login_refusal())

    def test_admin_refused_while_locked(self):
        h = prp_admin.PRPAdminHandler.__new__(prp_admin.PRPAdminHandler)
        h._prp_root = SimpleNamespace(to_call_str='MD2XYZ')
        h._init_client_call = 'MD2XYZ'
        h._prp_rights_manager = SimpleNamespace(is_function_allowed=lambda call, fnc: True)
        with patch.multiple(prp_admin, is_remote_locked=lambda: True, remote_lock_refused=lambda *a, **k: None):
            self.assertFalse(h.has_admin_access)
        with patch.multiple(prp_admin, is_remote_locked=lambda: False, remote_lock_refused=lambda *a, **k: None):
            self.assertTrue(h.has_admin_access)


class TestSysWeb(LockBase):
    def api(self):
        api = api_sys.SysApi.__new__(api_sys.SysApi)
        api.facade = SimpleNamespace(section=lambda name, **_kw: {'x': 1},   # role= since 51e63cb6
                                     allowed=lambda name, role: True)     # section roles since stage A (R43)
        api.auth = MagicMock()
        api.accounts = SimpleNamespace(lookup=lambda call: SimpleNamespace(can_login=True, pw_hash='h', role='admin'))
        api.listener = MagicMock()
        api.listener.cookie_header = lambda token, expire=False: ('Set-Cookie', 'popt_sys=; Max-Age=0')
        return api

    @staticmethod
    def lock(value):
        return patch.multiple(api_sys, is_remote_locked=lambda: value, remote_lock_refused=lambda *a, **k: None)

    @staticmethod
    def session_data(gen):
        return {'pwfp': api_sys._pw_fingerprint('h'), 'gui_role': 'admin', 'rlock_gen': gen}

    def req(self, data):
        return SimpleNamespace(ip='192.0.2.5', cookie='tok', session=SimpleNamespace(user='MD1SYS', data=data))

    def test_login_refused_without_checking_the_password(self):
        api = self.api()
        with self.lock(True):
            self.assertEqual(api.login(SimpleNamespace(ip='192.0.2.5', json=lambda: {})).status, 403)
        api.auth.login.assert_not_called()

    def test_sessions_end_and_reads_refused(self):
        api = self.api()
        data = self.session_data(rl.lock_generation())
        with self.lock(True):
            self.assertFalse(api._account_ok('MD1SYS', data))
            self.assertEqual(api._reader('overview')(self.req(data)).status, 403)
            self.assertEqual(api.me(self.req(data)).status, 403)
        with self.lock(False):
            self.assertTrue(api._account_ok('MD1SYS', data))
            self.assertEqual(api._reader('overview')(self.req(data)).status, 200)

    def test_generation_changes_only_when_locked(self):
        gen = rl.lock_generation()
        rl.set_remote_locked(False, 'gui')
        self.assertEqual(rl.lock_generation(), gen)
        rl.set_remote_locked(True, 'gui')
        self.assertEqual(rl.lock_generation(), gen + 1)
        rl.set_remote_locked(False, 'gui')
        self.assertEqual(rl.lock_generation(), gen + 1)

    def test_locked_start_is_a_new_generation(self):
        gen = rl.lock_generation()
        self.write('{"locked": true, "by": "gui", "since": 1}')
        self.assertTrue(rl.is_remote_locked())
        self.assertEqual(rl.lock_generation(), gen + 1)

    def test_idle_session_from_before_the_lock_ends_after_unlock(self):
        # web review r42 SOLL: a session that sent nothing while locked was valid again after the unlock
        api = self.api()
        data = self.session_data(rl.lock_generation())
        rl.set_remote_locked(True, 'gui')
        rl.set_remote_locked(False, 'gui')
        with patch.object(api_sys, 'remote_lock_refused', lambda *a, **k: None):
            self.assertFalse(api._account_ok('MD1SYS', data))
            resp = api._reader('overview')(self.req(data))
            self.assertEqual(resp.status, 403)
            self.assertIn(('Set-Cookie', 'popt_sys=; Max-Age=0'), resp.headers)
            api.listener.sessions.drop.assert_called_with('tok')
            self.assertEqual(api.me(self.req(data)).status, 403)

    def test_refused_read_drops_the_session_at_once(self):
        api = self.api()
        data = self.session_data(rl.lock_generation())
        rl.set_remote_locked(True, 'gui')
        with patch.object(api_sys, 'remote_lock_refused', lambda *a, **k: None):
            self.assertEqual(api._reader('overview')(self.req(data)).status, 403)
        api.listener.sessions.drop.assert_called_once_with('tok')

    def test_session_without_generation_is_refused(self):
        api = self.api()
        data = self.session_data(rl.lock_generation())
        del data['rlock_gen']
        with patch.object(api_sys, 'remote_lock_refused', lambda *a, **k: None):
            self.assertFalse(api._account_ok('MD1SYS', data))

    def test_login_after_unlock_stores_the_generation(self):
        api = self.api()
        rl.set_remote_locked(True, 'gui')
        rl.set_remote_locked(False, 'gui')
        sess = SimpleNamespace(data={}, csrf='c')
        api.auth.login.return_value = (api_sys.RESULT_OK, SimpleNamespace(call='MD1SYS', pw_hash='h', role='admin'))
        api.listener.sessions.rotate.return_value = ('tok2', sess)
        req = SimpleNamespace(ip='192.0.2.5', cookie='', json=lambda: {'call': 'MD1SYS', 'password': PW})
        self.assertEqual(api.login(req).status, 200)
        self.assertEqual(sess.data['rlock_gen'], rl.lock_generation())
        self.assertTrue(api._account_ok('MD1SYS', sess.data))
        self.assertEqual(api._reader('overview')(self.req(sess.data)).status, 200)


if __name__ == '__main__':
    unittest.main()
