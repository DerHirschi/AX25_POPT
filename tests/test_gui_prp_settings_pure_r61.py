"""
R61 (KOORDINATION>PRP-62/-63): the PRP pages of the settings (guiPRPSettings, prp_ui_section) load no PRP runtime:
only the constant modules prp.prp_ui.ui_const and run_cmd_const and the package __init__ files. The key store is
reached through the facade (tests/test_gui_prp_ui_key_proxy.py).
"""
import unittest

from tests.test_prp_r61_pure import NEW_CONST, _loaded


class TestSettingsPagesPure(unittest.TestCase):
    def test_gui_settings_load_no_prp_runtime(self):
        """ the two settings modules: no PRP module but the constant ones (and the package __init__ files) """
        for mod in ('gui.settings.prp_ui_section', 'gui.settings.guiPRPSettings', 'gui.settings.prp_shell_section'):
            with self.subTest(mod):
                prp_mods = [m for m in _loaded(mod) if m.split('.')[0] == 'prp']
                allowed = {'prp', 'prp.prp_ui', 'prp.prp_admin', 'prp.prp_admin.prp_admin_modules', *NEW_CONST}
                self.assertLessEqual(set(prp_mods), allowed, mod)

    def test_settings_page_reads_the_const_modules(self):
        from gui.settings import guiPRPSettings, prp_ui_section
        from prp.prp_admin.prp_admin_modules import run_cmd_const
        from prp.prp_ui import ui_const
        for name in ('RUN_CMD_ALL', 'parse_whitelist_text', 'format_whitelist_text', 'risky_entries'):
            self.assertIs(getattr(guiPRPSettings, name), getattr(run_cmd_const, name), name)
        self.assertIs(prp_ui_section.AVAILABLE, ui_const.UI_AVAILABLE)
        self.assertIs(prp_ui_section.OBJ_AVAILABLE, ui_const.UI_OBJ_AVAILABLE)
        self.assertIs(prp_ui_section.BC_FROM_MAX, ui_const.BC_FROM_MAX)


if __name__ == '__main__':
    unittest.main()
