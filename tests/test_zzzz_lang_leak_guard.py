"""
Guard against a GUI language leaking from one test to the next (R44 full run: test_gui_userdb_peer_params left
POPT_CFG.get_guiCFG_language patched to Spanish, test_port_settings_protocol_r35 and others failed far away).
The module name sorts last, so in a full run (one process, modules in name order) it runs after all others and
sees what they left: the real POPT_CFG must answer the language of its own config, without a patch on the object.
Alone it passes trivially. When it fails: find the module by running the modules in order and checking
POPT_CFG.get_guiCFG_language() after each one.
"""
import unittest

from cfg.popt_config import POPT_CFG


class TestNoLanguageLeak(unittest.TestCase):
    def test_language_method_not_patched(self):
        self.assertNotIn('get_guiCFG_language', vars(POPT_CFG),
                         'a test left POPT_CFG.get_guiCFG_language patched (patcher started without stop)')

    def test_language_is_the_configured_one(self):
        stored = POPT_CFG._config.get('gui_main_parm', {}).get('gui_lang', 1)
        self.assertEqual(POPT_CFG.get_guiCFG_language(), int(stored))


if __name__ == '__main__':
    unittest.main()
