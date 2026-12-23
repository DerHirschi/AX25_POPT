import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte: rights review of the new commands and settings of R41/R42 (KOORDINATION, R42).

* COMP (online compression of the own connection): a normal CLI right - levels basic/extended without login,
  admin through 'all'; never guest, minimal or the Telnet guest.
* Function rights (CLI_FUNCTION_RIGHTS, also bbs_hold_*): every one in core/rights with the factory role
  'admin' after the login, and a text in every language for the rights level editor.
* Port keys parm_tx_confirm, parm_T1_min/_max/_jitter: no CLI command and no System-Web write them; remotely
  only the PRP admin (SET_CONFIG, has_admin_rights), and never without the access port protection.
Calls are invented (MD<n>xxx).
"""
import unittest


class CompRightTest(unittest.TestCase):

    def test_comp_is_a_cli_right_of_basic_and_extended(self):
        from cfg.default_config import getNew_RightLevelTab
        from cli.cli_const import CLI_DEF_CMD_ALL, CLI_RIGHTS_MIGRATION, CLI_SYSOP_ONLY_CMDS
        self.assertIn('COMP', CLI_DEF_CMD_ALL)
        self.assertNotIn('COMP', CLI_SYSOP_ONLY_CMDS)
        self.assertIn((11, 'no_login', ['COMP']), CLI_RIGHTS_MIGRATION)     # stored levels basic/extended
        levels = getNew_RightLevelTab()
        for name in ('basic', 'extended'):
            self.assertIn('COMP', levels[name]['no_login'], name)
        self.assertIn('all', levels['admin']['no_login'])
        for name in ('guest', 'minimal', 'telnet_guest'):
            self.assertNotIn('COMP', levels[name]['no_login'] + levels[name]['with_login'], name)

    def test_comp_never_for_the_telnet_guest(self):
        from cli.cli_const import CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS
        self.assertNotIn('COMP', CLI_TELNET_GUEST_CMDS)
        self.assertNotIn('COMP', CLI_GUEST_CMDS)

    def test_comp_has_a_group_in_the_editor(self):
        from gui.guiRightLevelEditor import cmd_areas
        self.assertEqual(cmd_areas().get('COMP'), 'general')


class FunctionRightsTest(unittest.TestCase):

    def test_every_function_right_is_registered_for_the_sysop(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        from core.rights.registry import FUNCTION_RIGHTS, default_registry
        reg = default_registry()
        for right in CLI_FUNCTION_RIGHTS:
            self.assertIn(right, FUNCTION_RIGHTS, right)
            spec = reg.get(FUNCTION_RIGHTS[right])
            self.assertEqual((spec.min_role, spec.needs_login, spec.local_only), ('admin', True, False), right)

    def test_every_function_right_has_a_text_in_every_language(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        from cfg.string_tab import STR_TABLE
        for right in CLI_FUNCTION_RIGHTS:
            texts = STR_TABLE['func_right_' + right]
            self.assertEqual(len(texts), len(STR_TABLE['ask_delete_level']), right)
            self.assertTrue(all(f'({right})' in text for text in texts), right)
            self.assertEqual(texts[0], CLI_FUNCTION_RIGHTS[right], right)    # DE = the text of cli_const
            self.assertNotIn(texts[1], texts[2:], right)                     # translated, no English fallback


class SchedRightsTest(unittest.TestCase):
    """ CLI>RECHTE-11: SCHED (DEV-CLI) - registered and translated before the command needs them """

    def test_sched_rights_ready(self):
        from cfg.string_tab import STR_TABLE
        from core.rights.registry import FUNCTION_RIGHTS, default_registry
        reg = default_registry()
        for right in ('sched_view', 'sched_admin'):
            spec = reg.get(FUNCTION_RIGHTS[right])
            self.assertEqual((spec.min_role, spec.needs_login), ('admin', True), right)
            self.assertEqual(len(STR_TABLE['func_right_' + right]), len(STR_TABLE['ask_delete_level']))

    def test_sched_never_in_a_factory_level(self):
        from cfg.default_config import getNew_RightLevelTab
        for name, level in getNew_RightLevelTab().items():
            for right in ('sched_view', 'sched_admin', 'SCHED'):
                self.assertNotIn(right, level['no_login'] + level['with_login'], name)


class RemotePortKeysTest(unittest.TestCase):
    KEYS = ('parm_tx_confirm', 'parm_T1_min', 'parm_T1_max', 'parm_T1_jitter')

    def test_no_cli_command_writes_them(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cli')
        for folder, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith('.py'):
                    continue
                with open(os.path.join(folder, name), encoding='utf-8') as file:
                    text = file.read()
                for key in self.KEYS:
                    self.assertNotIn(key, text, f'{name}: {key}')

    def test_system_web_only_reads(self):
        """ System-Web: besides login/logout only GET routes - and since stage B (Web B1-B3) the sudo route and one
        POST route per registered action, each sysop only. That they answer 404 while the GUI switch is off is
        test_web_sys_actions' part (SECURITY>RECHTE-22). """
        from types import SimpleNamespace
        from web import api_sys
        from web.sys_actions import build_registry
        routes = []
        app = SimpleNamespace(route=lambda method, path, fnc, **kw: routes.append((method, path, kw.get('role'))))
        listener = SimpleNamespace(app=app, security=None, cfg={})
        api = api_sys.install_sys_api(listener, accounts=object(), facade=object())
        self.assertTrue(routes)
        actions = {'/api/act/' + name for name in build_registry(getattr(api, 'facade', object())).names()}
        writes = {path: role for method, path, role in routes if method != 'GET'}
        self.assertEqual(set(writes), {'/api/login', '/api/logout', '/api/sudo'} | actions)
        for path, role in writes.items():
            if path not in ('/api/login', '/api/logout'):
                self.assertEqual(role, api_sys.ROLE_SYSOP, path)       # no change without a sysop session

    def test_prp_admin_never_without_access_port_protection(self):
        from prp.prp_admin import port_guard
        for key in self.KEYS:
            self.assertGreaterEqual(port_guard.key_level(key), port_guard.LEVEL_WARN, key)
        self.assertEqual(port_guard.key_level('parm_tx_confirm'), port_guard.LEVEL_DANGER)


if __name__ == '__main__':
    unittest.main()
