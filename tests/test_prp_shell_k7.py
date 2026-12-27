"""
PRIO 104 K7 (spec prp.md D.11): RUN_COMMAND with whitelist entries that allow any command - a WARN in the setup
check of the security center (prp/prp_admin/run_cmd_check.py, registered at the start) and a warning when such an
entry is saved in PRP > Options. The default config comment says what an empty list means (N41: nothing).
"""
import os
import tkinter as tk
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp.prp_admin import run_cmd_check as rc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HintTest(unittest.TestCase):
    def hints(self, on, words):
        return rc.setup_hints(lambda: {'admin_run_cmd': on, 'admin_run_cmd_whitelist': words})

    def test_warn_only_when_on_and_risky(self):
        self.assertEqual(self.hints(False, ['*']), [])
        self.assertEqual(self.hints(True, []), [])
        self.assertEqual(self.hints(True, ['df', 'uptime', '"df -h"']), [])
        for word in ('*', 'sh', 'bash', 'dash', 'zsh', 'python3', 'perl', 'ruby', 'lua', 'awk', 'env', 'find',
                     'xargs', 'busybox', '/usr/bin/python3.11'):
            with self.subTest(word=word):
                hint = self.hints(True, ['df', word])
                self.assertEqual(len(hint), 1)
                self.assertEqual((hint[0]['check'], hint[0]['severity'], hint[0]['obj']),
                                 (rc.CHECK, 'warn', 'prp_cfg'))
                self.assertIn(word, hint[0]['args']['entries'])
                self.assertEqual(hint[0]['text_key'], 'sec_hint_prp_run_cmd_risky')

    def test_exactly_true(self):
        self.assertEqual(self.hints('yes', ['*']), [])

    def test_text_in_every_language(self):
        from cfg.string_tab_prp import STR_TABLE_PRP
        texts = STR_TABLE_PRP['sec_hint_prp_run_cmd_risky']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertIn('{entries}', text)

    def test_many_entries_shortened(self):
        hint = self.hints(True, ['sh', 'bash', 'dash', 'zsh', 'ksh', 'csh', 'tcsh', 'fish', 'perl', 'ruby'])
        self.assertTrue(hint[0]['args']['entries'].endswith('…'))


class RegisterTest(unittest.TestCase):
    def test_register(self):
        sec = mock.Mock()
        self.assertTrue(rc.register(sec))
        sec.register_check.assert_called_once_with(rc.NAME, rc.setup_hints)

    def test_register_never_raises(self):
        sec = mock.Mock()
        sec.register_check.side_effect = RuntimeError('x')
        with mock.patch.object(rc, 'log_throttled') as warn:
            self.assertFalse(rc.register(sec))
        self.assertTrue(warn.called)

    def test_registered_at_the_start(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('register_run_cmd_check(self._security)', src)
        head = src[:src.index('register_run_cmd_check(self._security)')]
        # a failing import never stops the start: the block is inside its own try
        self.assertGreater(head.rindex('try:'), head.rindex('own_calls.register_sessions('))

    def test_empty_whitelist_allows_nothing(self):
        from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule
        with mock.patch.object(AdminSystemModule, 'run_command_policy', return_value=(True, [])):
            _args, why = AdminSystemModule.check_run_command('uptime')
        self.assertIn('empty whitelist', why)

    def test_default_config_comment(self):
        with open(os.path.join(ROOT, 'cfg', 'default_config.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('Leer + aktiv = alle', src)


class SaveWarningTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def save(self, stored, on, text):
        from cfg.popt_config import POPT_CFG
        from gui.settings import guiPRPSettings
        from tests.test_gui_prp_shell_section import FakeProxy
        said = []
        with mock.patch.object(type(POPT_CFG), 'prp_cfg', new_callable=mock.PropertyMock, return_value=dict(stored)), \
                mock.patch.object(POPT_CFG, 'set_prp_cfg'), \
                mock.patch.object(guiPRPSettings, 'ShellProxy', lambda _w: FakeProxy()):
            tab = guiPRPSettings.PRPSettings(self.root)
            tab._run_cmd_say = lambda title, text: said.append(text)
            tab._run_cmd_var.set(on)
            tab._run_cmd_whitelist_var.set(text)
            tab.save_config()
        return said

    def test_new_risky_entry_warned_once(self):
        said = self.save({'admin_run_cmd': True, 'admin_run_cmd_whitelist': ['df']}, True, 'df bash')
        self.assertEqual(len(said), 1)
        self.assertIn('bash', said[0])

    def test_no_warning_when_unchanged_off_or_harmless(self):
        stored = {'admin_run_cmd': True, 'admin_run_cmd_whitelist': ['bash']}
        self.assertEqual(self.save(stored, True, 'bash'), [])
        self.assertEqual(self.save({}, False, 'bash'), [])
        self.assertEqual(self.save({}, True, 'df uptime'), [])


if __name__ == '__main__':
    unittest.main()
