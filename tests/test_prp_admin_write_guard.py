"""
Review R17 P-M1: RUN_COMMAND must not be enabled remotely, and no password can be set remotely.
Chain before: no_login level -> SET_USERDB auth_password -> login -> SET_CONFIG admin_run_cmd(_whitelist)
-> signed RUN_COMMAND. Now:
 a) SET_CONFIG (set/reset) and SET_USERDB only after login
 b) SET_CONFIG never writes prp_cfg.admin_run_cmd*, right_level_tab, global_rights
 c) SET_USERDB writes only released fields (DEV-UserDB U11, type checked): no secrets, no identity,
    'rights' locked until N43 f; 'blocked' stays writable (decision DEV-Koordination PRP-19)
plus the SOLL of the review (P-S1..S6) and NITs P-N2/P-N3.
"""
import json
import os
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_admin.prp_admin_modules import prpAdminMod_config, prpAdminMod_userdb
from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule
from tests.test_prp_phase1 import _admin, _last_response

LOCAL_PRP = {'admin_run_cmd': False, 'admin_run_cmd_whitelist': [], 'handshake_always': False}


class _Cfg:
    """ POPT_CFG stand-in: main sections only """
    def __init__(self):
        self.tab = {'prp_cfg': json.loads(json.dumps(LOCAL_PRP)),
                    'right_level_tab': {'guest': {'no_login': []}},
                    'glb_rights': {'default_level': 'basic', 'remote_access_allowed': True},
                    'gui_parm': {'x': 1}}
        self.saved = 0

    def get_CFG_by_key(self, key):
        return self.tab.get(key)

    def set_CFG_by_key(self, key, value):
        self.tab[key] = value

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class _UserDB:
    def __init__(self):
        self.entry = SimpleNamespace(Name='Alt', QTH='', auth_password=None, sys_pw='', rights='basic',
                                     blocked=False, telnet_pw_hash='', telnet_access='off', Call='MD1ATK')
        self.saved = 0

    def get_entry(self, call, add_new=False):
        return self.entry if call == 'MD1ATK' else None

    def save_data(self):
        self.saved += 1


class _Base(unittest.TestCase):
    def setUp(self):
        self.cfg, self.udb = _Cfg(), _UserDB()
        for mod, name, obj in ((prpAdminMod_config, 'POPT_CFG', self.cfg), (prpAdminMod_userdb, 'USER_DB', self.udb)):
            p = mock.patch.object(mod, name, obj)
            p.start()
            self.addCleanup(p.stop)

    def _req(self, sub_op, payload, logged_in=True, signed=False):
        admin, root = _admin(logged_in=logged_in)
        admin.execute_sub_op('u', ADMIN_SUB_OP[sub_op], json.dumps(payload).encode(), request_seq=7, signed=signed)
        return _last_response(root)['json']


class TestChainWithoutLogin(_Base):
    """ a) the whole chain of the review stops at the first step """
    def test_set_userdb_password_needs_login(self):
        resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'auth_password': 'x'}}, logged_in=False)
        self.assertEqual(resp, {'status': 'error', 'reason': 'login required'})
        self.assertIsNone(self.udb.entry.auth_password)
        self.assertEqual(self.udb.saved, 0)

    def test_set_userdb_harmless_field_needs_login_too(self):
        resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'Name': 'Neu'}}, logged_in=False)
        self.assertEqual(resp['reason'], 'login required')
        self.assertEqual(self.udb.entry.Name, 'Alt')

    def test_set_config_needs_login(self):
        for key, value in (('prp_cfg.admin_run_cmd', True), ('gui_parm.x', 2)):
            resp = self._req('SET_CONFIG', {'op': 'set', 'key': key, 'value': value}, logged_in=False)
            self.assertEqual(resp['reason'], 'login required', key)
        resp = self._req('SET_CONFIG', {'op': 'reset', 'key': 'conn_history'}, logged_in=False)
        self.assertEqual(resp['reason'], 'login required')
        self.assertEqual(self.cfg.tab['prp_cfg'], LOCAL_PRP)
        self.assertEqual(self.cfg.saved, 0)

    def test_reading_userdb_needs_login_too(self):
        # decision DEV-Koordination (SECURITY>PRP-3 KANN 2): UserDB holds data of third parties
        resp = self._req('GET_USERDB', {'call': 'MD1ATK'}, logged_in=False)
        self.assertEqual(resp, {'status': 'error', 'reason': 'login required'})
        resp = self._req('GET_USERDB', {'call': 'MD1ATK'}, logged_in=True)
        self.assertEqual(resp['status'], 'ok')
        self.assertNotIn('auth_password', resp['user'])


class TestLoggedInStillProtected(_Base):
    """ b) + c): also a logged-in remote admin cannot enable RUN_COMMAND or set secrets """
    def test_run_cmd_keys_refused(self):
        for key, value in (('prp_cfg.admin_run_cmd', True), ('prp_cfg.admin_run_cmd_whitelist', ['*']),
                           ('prp_cfg.admin_run_cmd_whitelist.0', '*'),
                           ('right_level_tab.guest.no_login', ['prp_admin']), ('global_rights', {}),
                           ('glb_rights', {}), ('glb_rights.default_level', 'sysop'),
                           ('glb_rights.login_required_for_extended', False)):
            resp = self._req('SET_CONFIG', {'op': 'set', 'key': key, 'value': value})
            self.assertEqual(resp['status'], 'error', key)
            self.assertIn('not writable remotely', resp['reason'], key)
        self.assertEqual(self.cfg.tab['prp_cfg'], LOCAL_PRP)
        self.assertEqual(self.cfg.tab['glb_rights'], {'default_level': 'basic', 'remote_access_allowed': True})
        self.assertEqual(self.cfg.saved, 0)

    def test_set_userdb_noted_as_sysop_edit(self):
        """ DEV-UserDB A3 S0 (USERDB>PRP-4): a PRP admin's change is source M, before saving """
        order = []
        self.udb.note_local_edit = lambda call, source: order.append(('note', call, source))
        self.udb.save_data = lambda: order.append(('save',))
        resp = self._req('SET_USERDB', {'call': 'md1atk', 'data': {'Name': 'Neu'}})
        self.assertEqual(resp['status'], 'ok')
        self.assertEqual(order, [('note', 'MD1ATK', 'M'), ('save',)])

    def test_set_userdb_note_error_still_saves(self):
        def boom(call, source):
            raise RuntimeError('x')
        self.udb.note_local_edit = boom
        with mock.patch.object(prpAdminMod_userdb, 'log_throttled') as log:
            resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'Name': 'Neu'}})
        self.assertEqual((resp['status'], self.udb.saved), ('ok', 1))
        self.assertTrue(log.called)

    def test_set_userdb_without_note_function(self):
        resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'Name': 'Neu'}})
        self.assertEqual((resp['status'], self.udb.saved), ('ok', 1))

    def test_protected_keys_are_real_config_keys(self):
        # review R17 follow-up: 'global_rights' is only the property name, the key is 'glb_rights'
        from cfg.popt_config import POPT_CFG
        for key in ('right_level_tab', 'glb_rights'):
            self.assertIn(key, POPT_CFG._default_cfg_tab)
            self.assertIn(key, prpAdminMod_config._PROTECTED_TOP_KEYS)

    def test_whole_prp_cfg_keeps_local_run_cmd_values(self):
        new = dict(LOCAL_PRP, admin_run_cmd=True, admin_run_cmd_whitelist=['*'], handshake_always=True)
        resp = self._req('SET_CONFIG', {'op': 'set', 'key': 'prp_cfg', 'value': new})
        self.assertEqual(resp['status'], 'ok')
        self.assertTrue(self.cfg.tab['prp_cfg']['handshake_always'])           # other values are taken
        self.assertFalse(self.cfg.tab['prp_cfg']['admin_run_cmd'])
        self.assertEqual(self.cfg.tab['prp_cfg']['admin_run_cmd_whitelist'], [])
        resp = self._req('SET_CONFIG', {'op': 'set', 'key': 'prp_cfg', 'value': '*'})
        self.assertEqual(resp['status'], 'error')

    def test_other_config_still_writable(self):
        resp = self._req('SET_CONFIG', {'op': 'set', 'key': 'prp_cfg.handshake_always', 'value': True})
        self.assertEqual(resp['status'], 'ok')
        self.assertTrue(self.cfg.tab['prp_cfg']['handshake_always'])

    def test_secret_fields_refused_all_or_nothing(self):
        for field in ('auth_password', 'sys_pw', 'telnet_pw_hash', 'telnet_access', 'rights', 'Call', 'TYP'):  # TYP: L15
            resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'Name': 'Neu', field: 'x'}})
            self.assertEqual(resp['status'], 'error', field)
            self.assertEqual(resp['rejected'], [field])
        resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'rights': {'no_login': ['prp_admin']}}})
        self.assertEqual(resp['rejected'], ['rights'])
        self.assertEqual(self.udb.entry.Name, 'Alt')                          # nothing written
        self.assertIsNone(self.udb.entry.auth_password)
        self.assertEqual(self.udb.saved, 0)

    def test_released_fields_writable(self):
        resp = self._req('SET_USERDB', {'call': 'MD1ATK', 'data': {'Name': 'Neu', 'QTH': 'Ort', 'blocked': True},
                                        'merge': True})
        self.assertEqual(resp['status'], 'ok')
        self.assertEqual((self.udb.entry.Name, self.udb.entry.QTH, self.udb.entry.blocked), ('Neu', 'Ort', True))
        self.assertEqual(self.udb.entry.rights, 'basic')


class TestRunCommandRules(unittest.TestCase):
    def test_s6_string_whitelist_ignored(self):
        cfg = SimpleNamespace(prp_cfg={'admin_run_cmd': True, 'admin_run_cmd_whitelist': 'uptime'})
        with mock.patch('cfg.popt_config.POPT_CFG', cfg):
            self.assertEqual(AdminSystemModule.run_command_policy(), (True, []))

    def test_s4_entry_with_arguments_is_exact_command_line(self):
        wl = ['df -h', 'uptime']
        self.assertTrue(AdminSystemModule.is_whitelisted(['df', '-h'], wl))
        self.assertFalse(AdminSystemModule.is_whitelisted(['df', '-h', '/'], wl))
        self.assertFalse(AdminSystemModule.is_whitelisted(['df'], wl))
        self.assertTrue(AdminSystemModule.is_whitelisted(['uptime', '-p'], wl))    # bare name: args free
        with mock.patch.object(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, wl))):
            self.assertEqual(AdminSystemModule.check_run_command('df -h')[0], ['df', '-h'])
            self.assertIsNone(AdminSystemModule.check_run_command('df -a')[0])

    def test_s4_settings_field_quotes_exact_lines(self):
        text = 'uptime "df  -h" C:\\tools\\x.exe ""'
        wl = AdminSystemModule.parse_whitelist_text(text)
        self.assertEqual(wl, ['uptime', 'df -h', 'C:\\tools\\x.exe'])
        self.assertEqual(AdminSystemModule.parse_whitelist_text(AdminSystemModule.format_whitelist_text(wl)), wl)
        self.assertEqual(AdminSystemModule.format_whitelist_text(wl), 'uptime "df -h" C:\\tools\\x.exe')

    def test_n2_bat_cmd_refused_even_with_star(self):
        with mock.patch.object(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, ['*']))):
            args, reason = AdminSystemModule.check_run_command('C:/x/run.BAT a')
        self.assertIsNone(args)
        self.assertIn('.bat', reason)

    def test_n3_more_risky_entries(self):
        self.assertEqual(AdminSystemModule.risky_entries(['setsid', '/lib64/ld-linux-x86-64.so.2', 'x.cmd',
                                                          'df -h', 'rm -rf /tmp/x', 'uptime']),
                         ['setsid', '/lib64/ld-linux-x86-64.so.2', 'x.cmd'])   # exact lines are not risky


@unittest.skipIf(sys.platform == 'win32', 'process groups: POSIX')
class TestRunCommandExecution(unittest.TestCase):
    PY = sys.executable

    def test_s1_output_limited_while_reading(self):
        t0 = time.time()
        rc, out, truncated, timed_out = AdminSystemModule.execute_limited(
            [self.PY, '-c', 'import sys\nwhile True: sys.stdout.write("x" * 65536)'])
        self.assertTrue(truncated)
        self.assertFalse(timed_out)
        self.assertLessEqual(len(out), AdminSystemModule.RUN_CMD_READ_LIMIT)
        self.assertLess(time.time() - t0, 10)

    def test_s2_timeout_kills_process_group(self):
        with mock.patch.object(AdminSystemModule, 'RUN_CMD_TIMEOUT', 1):
            t0 = time.time()
            rc, out, truncated, timed_out = AdminSystemModule.execute_limited(
                [self.PY, '-c', 'import time; time.sleep(30)'])
        self.assertTrue(timed_out)
        self.assertLess(time.time() - t0, 8)

    def test_s2_background_child_holding_output_is_ended(self):
        # the command ends at once, a background child keeps stdout open for 30 s
        code = ('import subprocess, sys; subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]);'
                'print("hi")')
        t0 = time.time()
        rc, out, truncated, timed_out = AdminSystemModule.execute_limited([self.PY, '-c', code])
        self.assertEqual((rc, out.strip(), timed_out), (0, b'hi', False))
        self.assertLess(time.time() - t0, 10)

    def test_s3_one_command_per_connection(self):
        admin, root = _admin(logged_in=True)
        module = admin._module_map[ADMIN_SUB_OP['RUN_COMMAND']]
        module._run_lock.acquire()
        try:
            with mock.patch.object(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, ['echo']))):
                admin.execute_sub_op('u', ADMIN_SUB_OP['RUN_COMMAND'], b'{"cmd":"echo hi"}', request_seq=3, signed=True)
            self.assertIn('busy', _last_response(root)['json']['reason'])
        finally:
            module._run_lock.release()
        # free again: runs and releases the lock afterwards; the log names the resolved path (P-N1)
        with mock.patch.object(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, ['echo']))), \
                self.assertLogs('PRP-Admin', level='WARNING') as log:
            admin.execute_sub_op('u', ADMIN_SUB_OP['RUN_COMMAND'], b'{"cmd":"echo hi"}', request_seq=4, signed=True)
            for t in threading.enumerate():
                if t.name == 'PRP-Admin-RunCmd':
                    t.join(10)
        resp = _last_response(root)['json']
        self.assertEqual((resp['status'], resp['output'].strip(), resp['rc']), ('ok', 'hi', 0))
        import shutil
        self.assertTrue(any(f"-> {shutil.which('echo')}" in line for line in log.output), log.output)
        self.assertTrue(module._run_lock.acquire(blocking=False))
        module._run_lock.release()


class TestPowerNotBlocking(unittest.TestCase):
    def test_s5_reboot_runs_in_own_thread(self):
        started = threading.Event()

        def slow(cls, action):
            started.set()
            time.sleep(1)

        with mock.patch.object(AdminSystemModule, '_run_power_command', classmethod(slow)):
            t0 = time.time()
            AdminSystemModule._do_reboot()
            self.assertLess(time.time() - t0, 0.5)
            self.assertTrue(started.wait(5))


if __name__ == '__main__':
    unittest.main()
