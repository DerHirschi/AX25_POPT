"""
N41: PRP-Admin RUN_COMMAND absichern (Entscheidung des Nutzers 2026-12-20, ohne automatische Umstellung).
a) leere Whitelist = nichts, '*' = alles   b) nur exakte Treffer (Name ohne Pfad / genau dieser Pfad)
c) Warnung bei '*', Shells und Interpretern (GUI-Text in 11 Sprachen)
d) RUN_COMMAND, Restart, Reboot, Shutdown nur nach Login   e) RUN_COMMAND nur signiert
"""
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.string_tab_prp import STR_TABLE_PRP
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler, ADMIN_SUB_OP
from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule
from tests.test_prp_phase1 import _AdminRoot, _last_response
from tests.test_prp_netrom_l4 import _pair

RUN = ADMIN_SUB_OP['RUN_COMMAND']


def _policy(enabled, whitelist):
    return mock.patch.object(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (enabled, whitelist)))


def _admin(logged_in=True):
    root = _AdminRoot()
    root.prp_state_manager = SimpleNamespace(get_own=lambda k: logged_in if k == 'login_ok' else None)
    root.prp_auth = SimpleNamespace(login_valid=lambda: logged_in)     # P5/P6: asked instead of login_ok
    return PRPAdminHandler(root), root


def _join_run_threads():
    for t in threading.enumerate():
        if t.name == 'PRP-Admin-RunCmd':
            t.join(5)


class TestWhitelist(unittest.TestCase):
    # a) leer = nichts, '*' = alles
    def test_a_empty_whitelist_allows_nothing(self):
        with _policy(True, []):
            args, reason = AdminSystemModule.check_run_command('echo hi')
        self.assertIsNone(args)
        self.assertIn('disabled', reason)        # Client zeigt RUN_COMMAND dann als gesperrt

    def test_a_star_allows_everything(self):
        with _policy(True, ['*']):
            self.assertEqual(AdminSystemModule.check_run_command('/opt/x/tool -v')[0], ['/opt/x/tool', '-v'])
            self.assertEqual(AdminSystemModule.check_run_command('uname -a')[0], ['uname', '-a'])

    def test_a_option_off_wins_over_star(self):
        with _policy(False, ['*']):
            args, reason = AdminSystemModule.check_run_command('echo hi')
        self.assertIsNone(args)
        self.assertIn('disabled', reason)

    # b) nur exakte Treffer
    def test_b_bare_name_does_not_allow_a_path(self):
        with _policy(True, ['uptime']):
            self.assertEqual(AdminSystemModule.check_run_command('uptime')[0], ['uptime'])
            args, reason = AdminSystemModule.check_run_command('/tmp/evil/uptime')
        self.assertIsNone(args)
        self.assertIn('whitelist', reason)

    def test_b_path_entry_only_for_exactly_this_path(self):
        with _policy(True, ['/usr/bin/uptime']):
            self.assertEqual(AdminSystemModule.check_run_command('/usr/bin/uptime')[0], ['/usr/bin/uptime'])
            self.assertIsNone(AdminSystemModule.check_run_command('uptime')[0])
            self.assertIsNone(AdminSystemModule.check_run_command('/bin/uptime')[0])
            self.assertIsNone(AdminSystemModule.check_run_command('/usr/bin/../bin/uptime')[0])

    # c) Hinweis auf Einträge, die alles freigeben
    def test_c_risky_entries(self):
        risky = AdminSystemModule.risky_entries(['uptime', 'df', 'python3.11', '/bin/sh', 'find', '*'])
        self.assertEqual(risky, ['python3.11', '/bin/sh', 'find', '*'])
        self.assertEqual(AdminSystemModule.risky_entries(['uptime', 'df', 'free']), [])

    def test_c_settings_warning(self):
        from gui.settings.guiPRPSettings import run_cmd_warning
        get = lambda k: k + ':{}'                                   # noqa: E731
        self.assertEqual(run_cmd_warning(False, ['*'], get), ('', None))
        self.assertTrue(run_cmd_warning(True, [], get)[0].startswith('prp_admin_run_cmd_empty_info'))
        self.assertTrue(run_cmd_warning(True, ['uptime', '*'], get)[0].startswith('prp_admin_run_cmd_all_warn'))
        text, color = run_cmd_warning(True, ['uptime', 'bash'], get)
        self.assertEqual(text, 'prp_admin_run_cmd_risky_warn:bash')
        self.assertTrue(color)
        self.assertEqual(run_cmd_warning(True, ['uptime', 'df'], get), ('', None))

    def test_c_texts_in_all_languages(self):
        for key in ('prp_admin_run_cmd_hint', 'prp_admin_run_cmd_whitelist', 'prp_admin_run_cmd_all_warn',
                    'prp_admin_run_cmd_risky_warn', 'prp_admin_run_cmd_empty_info'):
            texts = STR_TABLE_PRP[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        for t in STR_TABLE_PRP['prp_admin_run_cmd_risky_warn']:
            self.assertIn('{}', t)
        for t in STR_TABLE_PRP['prp_admin_run_cmd_whitelist']:
            self.assertIn('*', t)


class TestAccess(unittest.TestCase):
    # d) nur nach Login, auch wenn die Rechtestufe prp_admin ohne Login erlaubt
    def test_d_dangerous_ops_need_login(self):
        for name in ('RESTART_POPT', 'REBOOT', 'SHUTDOWN', 'RUN_COMMAND'):
            admin, root = _admin(logged_in=False)
            with _policy(True, ['*']):
                admin.execute_sub_op('u', ADMIN_SUB_OP[name], b'{"cmd":"echo hi"}', request_seq=2, signed=True)
            resp = _last_response(root)
            self.assertEqual(resp['json'], {'status': 'error', 'reason': 'login required'}, name)
            self.assertEqual(admin._deferred_actions, [], name)        # nichts geplant

    def test_d_harmless_ops_unchanged_without_login(self):
        admin, root = _admin(logged_in=False)
        admin.execute_sub_op('u', ADMIN_SUB_OP['PING'], b'{"ts":1}', request_seq=1)
        self.assertEqual(_last_response(root)['json']['status'], 'ok')

    def test_d_restart_after_login_is_scheduled(self):
        calls = []
        admin, root = _admin(logged_in=True)
        with mock.patch.object(AdminSystemModule, '_do_restart', staticmethod(lambda core, call: calls.append(1))):
            admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}', request_seq=1)
            self.assertEqual(_last_response(root)['json'], {'status': 'ok', 'action': 'restart'})
            admin.task()
        self.assertEqual(calls, [1])

    # e) RUN_COMMAND nur signiert
    def test_e_unsigned_run_command_refused(self):
        admin, root = _admin(logged_in=True)
        with _policy(True, ['echo']):
            admin.execute_sub_op('u', RUN, b'{"cmd":"echo hi"}', request_seq=3, signed=False)
        _join_run_threads()
        resp = _last_response(root)
        self.assertEqual(resp['json']['status'], 'error')
        self.assertIn('signed', resp['json']['reason'])

    def test_e_signed_run_command_over_real_prp_pair(self):
        """ Ende zu Ende: Login, signierte Anfrage über zwei echte PRP-Instanzen (NET/ROM-L4) """
        eng, a, b = _pair()
        a.prp.manual_handshake()
        for _ in range(20):
            a.cron()
            b.cron()
        self.assertTrue(a.prp.get_rem_state_by_key('login_ok'), 'auto login failed')
        got = []
        with _policy(True, ['echo']):
            a.prp.prp_admin.send_admin_request_seq(RUN, b'{"cmd":"echo hi"}',
                                                    callback=lambda op, data: got.append(data))
            for _ in range(10):
                a.cron()
                b.cron()
            _join_run_threads()
            for _ in range(10):
                a.cron()
                b.cron()
        self.assertTrue(got, 'no answer')
        answer = json.loads(got[-1]) if isinstance(got[-1], (bytes, str)) else got[-1]
        self.assertEqual(answer.get('status'), 'ok', answer)
        self.assertEqual(answer['output'].strip(), 'hi')


if __name__ == '__main__':
    unittest.main()
