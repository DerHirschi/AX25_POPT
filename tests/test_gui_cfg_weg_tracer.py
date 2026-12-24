"""Gap audit r53 (KOORDINATION>GUI-2-66 point 9): gui_main_parm.gui_cfg_tracer is stored always as False on purpose
(the tracer transmits: off after every start). The schema entry says so now; this test ties the schema text to
the code - if the main window ever stores the real state, the schema has to change with it."""
import cli  # noqa: F401  (import order: avoids circular imports)
import inspect
import re
import unittest

from cfg import cfg_schema


class TracerAtStartTest(unittest.TestCase):
    def test_schema_says_always_off(self):
        entry = cfg_schema.find('gui_main_parm.gui_cfg_tracer')
        self.assertEqual(entry['type'], 'bool')
        self.assertIn('aus', entry['help'][0])
        self.assertIn('off', entry['help'][1])
        self.assertIn('start', entry['label'][1].lower())

    def test_main_window_stores_false_and_hands_it_on(self):
        from gui.guiMain import guiMain
        save = inspect.getsource(guiMain.PoPT_GUI_Main._save_GUIvars)
        self.assertRegex(save, r"\n\s*guiCfg\['gui_cfg_tracer'\]\s*=\s*False")
        self.assertFalse(re.search(r"\n\s*guiCfg\['gui_cfg_tracer'\]\s*=\s*bool", save))
        self.assertIn('self.set_tracer()', inspect.getsource(guiMain.PoPT_GUI_Main._set_CFG))

    def test_default_off(self):
        from cfg.default_config import getNew_maniGUI_parm
        self.assertIs(getNew_maniGUI_parm()['gui_cfg_tracer'], False)


if __name__ == '__main__':
    unittest.main()
