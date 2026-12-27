"""
PRIO 104 K1: shell settings and keys - off by default, local only (remote SET, import), call list without
wildcards, password >= 10, keys per pair (never shown), privilege warnings, PRP tab fits 1280x720.
GUI tests need DISPLAY.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
import cfg.cfg_transfer as T
from cfg.default_config import getNew_PRP_cfg
from cfg.string_tab import STR_TABLE
from cfg_tmpdir import TmpDataDirMixin
from prp import prp_shell
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import keep_local_prp_values, protected_cfg_reason
from prp.prp_admin.prp_admin_modules.prpAdminMod_files import DENIED_NAMES, is_denied
from prp.prp_admin.prpAdmin_fields import lock_reason
from prp.prp_shell import host
from prp.prp_shell.keys import ShellKeyStore

KEY = bytes(range(16))
ADMIN, OWN = 'MD1ABC-2', 'MD2XYZ'


class Rights:
    def __init__(self, passwords):
        self.passwords = passwords

    def get_auth_password(self, call):
        return self.passwords.get(call.split('-')[0])


class SettingsTest(unittest.TestCase):
    def test_factory_default_off(self):
        cfg = getNew_PRP_cfg()
        self.assertIs(cfg['admin_shell'], False)
        self.assertEqual(cfg['admin_shell_calls'], [])
        self.assertFalse(prp_shell.shell_enabled(cfg))
        for value in ('1', 1, 'True', None):
            self.assertFalse(prp_shell.shell_enabled({'admin_shell': value}), value)

    def test_limits_clamped(self):
        self.assertEqual(prp_shell.limits({}), {'admin_shell_idle_min': 60, 'admin_shell_session_h': 8,
                                               'admin_shell_out_kb': 16, 'admin_shell_rate_pct': 30})
        got = prp_shell.limits({'admin_shell_idle_min': 5, 'admin_shell_session_h': 99,
                                'admin_shell_out_kb': 'viel', 'admin_shell_rate_pct': 90})
        self.assertEqual(got, {'admin_shell_idle_min': 10, 'admin_shell_session_h': 24,
                               'admin_shell_out_kb': 16, 'admin_shell_rate_pct': 50})

    def test_calls_exact_no_wildcards(self):
        cfg = {'admin_shell_calls': ['md1abc-2', 'all', '*', '', None, 'MD1ABC-2']}
        self.assertEqual(prp_shell.norm_calls(cfg['admin_shell_calls']), ['MD1ABC-2'])
        self.assertTrue(prp_shell.call_allowed(cfg, 'MD1ABC-2'))
        self.assertFalse(prp_shell.call_allowed(cfg, 'MD1ABC'))            # SSID counts
        self.assertFalse(prp_shell.call_allowed({'admin_shell_calls': 'MD1ABC-2'}, 'MD1ABC-2'))
        with mock.patch.object(prp_shell, 'norm_calls', side_effect=RuntimeError('x')), \
                mock.patch.object(prp_shell, 'log_throttled') as log:
            self.assertFalse(prp_shell.call_allowed(cfg, 'MD1ABC-2'))
        self.assertTrue(log.called)

    def test_password_state(self):
        """ K-4: since N169 only the flag prp_pw_len_ok says the length; missing or broken: 'unknown' """
        flags = {'MD1ABC': False, 'MD3AAA': True}
        rights = mock.Mock(spec=['prp_pw_len_ok'])
        rights.prp_pw_len_ok.side_effect = lambda call: flags.get(call.split('-')[0])
        self.assertEqual(prp_shell.password_state(rights, 'MD1ABC-2'), 'short')
        self.assertEqual(prp_shell.password_state(rights, 'MD3AAA'), 'ok')
        self.assertEqual(prp_shell.password_state(rights, 'MD4BBB'), 'unknown')
        self.assertEqual(prp_shell.password_state(object(), 'MD3AAA'), 'unknown')     # no helper (yet)
        bad = mock.Mock(spec=['prp_pw_len_ok'])
        bad.prp_pw_len_ok.side_effect = RuntimeError('db')
        with mock.patch.object(prp_shell, 'log_throttled') as log:
            self.assertEqual(prp_shell.password_state(bad, 'MD1ABC'), 'unknown')
        self.assertTrue(log.called)


class LocalOnlyTest(unittest.TestCase):
    def test_remote_set_refused(self):
        for key in ('prp_cfg.admin_shell', 'prp_cfg.admin_shell_calls', 'prp_cfg.admin_shell_rate_pct'):
            self.assertTrue(protected_cfg_reason(key), key)
            self.assertTrue(lock_reason(key), key)

    def test_whole_section_keeps_local(self):
        value = keep_local_prp_values({'admin_shell': True, 'admin_shell_calls': ['MD9ZZZ'], 'cli_esc_always': 1},
                                      {'admin_shell': False, 'admin_shell_calls': []})
        self.assertEqual(value, {'admin_shell': False, 'admin_shell_calls': [], 'cli_esc_always': 1})

    def test_import_never_on_calls_local(self):
        new = {'admin_shell': True}
        for path in T.IMPORT_NEVER_SWITCHED_ON['prp_cfg']:
            T._never_switched_on({'admin_shell': False}, new, path)
        self.assertIs(new['admin_shell'], False)
        self.assertIn(('admin_shell_calls',), T.IMPORT_LOCAL_PATHS['prp_cfg'])
        kept = []
        new = {'admin_shell_calls': ['MD9ZZZ']}
        T._keep_local_paths('prp_cfg', {'admin_shell_calls': [ADMIN]}, new, T.IMPORT_LOCAL_PATHS['prp_cfg'], kept)
        self.assertEqual(new['admin_shell_calls'], [ADMIN])
        self.assertIn('prp_cfg.admin_shell_calls', kept)
        # KOORDINATION D5 (R72): an import may lower the four limits, never raise them
        local = {'admin_shell_rate_pct': 30, 'admin_shell_idle_min': 20, 'admin_shell_session_h': 2,
                 'admin_shell_out_kb': 4}
        new, kept = {'admin_shell_rate_pct': 10, 'admin_shell_idle_min': 480, 'admin_shell_session_h': 'viel',
                     'x': 1}, []
        T._shell_limits_only_lowered(local, new, kept)
        self.assertEqual(new, {'admin_shell_rate_pct': 10,      # lowered: taken
                               'admin_shell_idle_min': 20,      # raised: the local value stays
                               'admin_shell_session_h': 2,      # unreadable counts as the default 8: stays
                               'admin_shell_out_kb': 4,         # missing counts as the default 16: stays
                               'x': 1})
        self.assertEqual(sorted(kept), ['prp_cfg.admin_shell_idle_min', 'prp_cfg.admin_shell_session_h'])
        new, kept = {'admin_shell_rate_pct': 99}, []
        T._shell_limits_only_lowered({}, new, kept)                 # nothing stored: the defaults count
        self.assertEqual(new, {})                                   # the default stays, no key added
        self.assertEqual(kept, ['prp_cfg.admin_shell_rate_pct'])
        new, kept = {'admin_shell_rate_pct': 5}, []                 # below the range: counts as 10, lower
        T._shell_limits_only_lowered({'admin_shell_rate_pct': 30}, new, kept)
        self.assertEqual(new['admin_shell_rate_pct'], 5)

    def test_key_file_denied_remotely(self):
        """ SECURITY>PRP-64 MUSS 1: key file and transcripts never through FILE_DOWNLOAD """
        self.assertIn('prp_shell*', DENIED_NAMES)
        for path in ('prp_shell_keys.json', 'data/prp_shell_keys.json', 'data/PRP_SHELL_KEYS.JSON',
                     '../data/prp_shell_keys.json', 'x/../data/./prp_shell_keys.json.tmp', 'data/prp_shell',
                     'data/prp_shell/2026-12-27.log', 'Prp_Shell/x.log', 'data\\prp_shell_keys.json'):
            self.assertTrue(is_denied(path), path)
        self.assertFalse(is_denied('data/prp_notes.txt'))

    def test_root_and_transcript_never_on_by_import(self):
        never = T.IMPORT_NEVER_SWITCHED_ON['prp_cfg']
        for key in ('admin_shell', 'admin_shell_root_ok', 'admin_shell_transcript'):
            self.assertIn((key,), never, key)
            new = {key: True}
            T._never_switched_on({key: False}, new, (key,))
            self.assertIs(new[key], False, key)
        cfg = getNew_PRP_cfg()
        self.assertIs(cfg['admin_shell_root_ok'], False)
        self.assertIs(cfg['admin_shell_transcript'], False)
        self.assertFalse(prp_shell.root_allowed(cfg))
        for value in ('1', 1, 'True', None):
            self.assertFalse(prp_shell.root_allowed({'admin_shell_root_ok': value}), value)
            self.assertFalse(prp_shell.transcript_on({'admin_shell_transcript': value}), value)


class ImportLimitsTest(TmpDataDirMixin, unittest.TestCase):
    """ KOORDINATION D5 (R72): through the import of a section - the file lowers a limit, never raises one;
    --local (the sysop's own file) takes it as it is """

    def _import(self, file_values, local=False):
        import copy
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        cfg._config['prp_cfg'] = dict(getNew_PRP_cfg(), admin_shell_rate_pct=20, admin_shell_idle_min=30)
        payload = {'prp_cfg': dict(copy.deepcopy(cfg._config['prp_cfg']), **file_values)}
        kept = []
        _old, new = T._new_section(cfg, 'rights', payload, T.MODE_MERGE, [], kept=kept, local=local)
        return {k: new['prp_cfg'][k] for k in ('admin_shell_rate_pct', 'admin_shell_idle_min')}, kept

    def test_only_lowered(self):
        self.assertEqual(self._import({'admin_shell_rate_pct': 50, 'admin_shell_idle_min': 10}),
                         ({'admin_shell_rate_pct': 20, 'admin_shell_idle_min': 10}, ['prp_cfg.admin_shell_rate_pct']))

    def test_local_import_takes_the_file(self):
        self.assertEqual(self._import({'admin_shell_rate_pct': 50}, local=True),
                         ({'admin_shell_rate_pct': 50, 'admin_shell_idle_min': 30}, []))


class NetAdminTest(unittest.TestCase):
    """ SECURITY>PRP-64 MUSS 2 / spec D.2: the console never from the net, also with gui.remote_system on """

    def _rule(self, stored, value, remote_system):
        from core.ui_port import net_admin
        with mock.patch.object(net_admin, '_stored', return_value=stored), \
                mock.patch.object(net_admin, 'remote_system_on', return_value=remote_system):
            return net_admin.ARG_RULES['cfg.set']({'area': 'prp_cfg', 'value': value}, None), \
                net_admin.ARG_RULES['cfg.set_many']({'items': [{'area': 'prp_cfg', 'value': value}]}, None)

    def test_cfg_set_shell_core_only(self):
        from core.ui_port.net_admin import CORE_ONLY_TEXT
        old = getNew_PRP_cfg()
        for key, value in (('admin_shell', True), ('admin_shell_calls', [ADMIN]), ('admin_shell_root_ok', True),
                           ('admin_shell_transcript', True), ('admin_shell_rate_pct', 50)):
            for remote_system in (False, True):
                new = dict(old, **{key: value})
                self.assertEqual(self._rule(old, new, remote_system), (CORE_ONLY_TEXT, CORE_ONLY_TEXT),
                                 (key, remote_system))

    def test_cfg_set_unchanged_shell_passes(self):
        old = dict(getNew_PRP_cfg(), admin_shell=True, admin_shell_calls=[ADMIN])
        new = dict(old, cli_esc_always=not old.get('cli_esc_always'))
        self.assertEqual(self._rule(old, new, False), ('', ''))

    def test_admin_request_shell_core_only(self):
        from core.ui_port import net_admin
        with mock.patch.object(net_admin, 'remote_system_on', return_value=True):
            self.assertEqual(net_admin.ARG_RULES['prp.admin_request']({'sub_op': 'SHELL'}, None),
                             net_admin.CORE_ONLY_TEXT)
            self.assertEqual(net_admin.ARG_RULES['prp.admin_request']({'sub_op': 'RUN_COMMAND'}, None),
                             net_admin.REMOTE_SYSTEM_TEXT)
            self.assertEqual(net_admin.ARG_RULES['prp.admin_request']({'sub_op': 'PING'}, None), '')


class KeyStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.path = os.path.join(self.dir, 'prp_shell_keys.json')

    def test_key_per_pair_both_ways(self):
        store = ShellKeyStore(self.path)
        self.assertIsNone(store.key(OWN, ADMIN))
        store.set_key(OWN, ADMIN, KEY)
        self.assertEqual(ShellKeyStore(self.path).key(ADMIN, OWN), KEY)    # after a restart, either order
        self.assertIsNone(store.key(OWN, 'MD1ABC'))                        # SSID counts

    def test_broken_file_no_key(self):
        with open(self.path, 'w') as f:
            f.write('{kaputt')
        self.assertIsNone(ShellKeyStore(self.path).key(OWN, ADMIN))

    def test_file_field_is_key_material(self):
        """ SECURITY>PRP-64 MUSS 2: the key field in the file is 'pair_key', which KEY_MATERIAL and NEVER_READ
        match - and the PRP-UI file keeps its old field 'key' """
        import json
        from core.ui_port.leaks import KEY_MATERIAL, NEVER_READ
        from prp.prp_ui.ui_sig import UISigStore
        store = ShellKeyStore(self.path)
        store.set_key(OWN, ADMIN, KEY)
        with open(self.path, encoding='utf-8') as f:
            entry = list(json.load(f)['pairs'].values())[0]
        self.assertEqual(entry['pair_key'], KEY.hex())
        self.assertNotIn('key', entry)
        self.assertTrue(KEY_MATERIAL.search('pair_key'))
        self.assertTrue(NEVER_READ.search('pair_key'))
        self.assertFalse(KEY_MATERIAL.search('shell_key'))     # why the field is not named so
        ui_path = os.path.join(self.dir, 'prp_ui_keys.json')
        UISigStore(ui_path).set_key(OWN, ADMIN, KEY)
        with open(ui_path, encoding='utf-8') as f:
            self.assertIn('key', list(json.load(f)['pairs'].values())[0])
        self.assertEqual(UISigStore(ui_path).has_key(OWN, ADMIN), True)

    def test_error_no_key(self):
        store = ShellKeyStore(self.path)
        store.set_key(OWN, ADMIN, KEY)
        with mock.patch('prp.prp_shell.keys.pair_id', side_effect=RuntimeError('x')), \
                mock.patch('prp.prp_shell.keys.log_throttled') as log:
            self.assertIsNone(store.key(OWN, ADMIN))
        self.assertTrue(log.called)


class HostTest(unittest.TestCase):
    def test_warnings(self):
        with mock.patch.object(host, 'is_linux', return_value=False):
            self.assertEqual(host.privilege_warnings(), [('prp_sh_warn_linux', '')])
        with mock.patch.object(host, 'is_linux', return_value=True), \
                mock.patch.object(host, 'is_root', return_value=True), \
                mock.patch.object(host, 'sudo_without_password', return_value=True), \
                mock.patch.object(host, 'root_like_groups', return_value=['docker', 'sudo']):
            self.assertEqual(host.privilege_warnings(), [('prp_sh_warn_root', ''), ('prp_sh_warn_sudo', ''),
                                                         ('prp_sh_warn_groups', 'docker, sudo')])

    def test_sudo_error_is_no(self):
        with mock.patch.object(host.subprocess, 'run', side_effect=OSError('no sudo')):
            self.assertFalse(host.sudo_without_password())
        with mock.patch.object(host.subprocess, 'run', side_effect=host.subprocess.TimeoutExpired('sudo', 3)):
            self.assertFalse(host.sudo_without_password())

    def test_groups_error_logged(self):
        with mock.patch.object(host.os, 'getgroups', side_effect=OSError('x')), \
                mock.patch.object(host, 'log_throttled') as log:
            self.assertEqual(host.root_like_groups(), [])
        self.assertTrue(log.called)

    def test_texts_all_languages(self):
        keys = [k for k in STR_TABLE if k.startswith('prp_sh_')]
        self.assertGreaterEqual(len(keys), 17)
        for key in keys:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


if __name__ == '__main__':
    unittest.main()
