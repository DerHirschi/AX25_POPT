import cli  # noqa: F401  (import order: avoids circular imports)
"""Gap audit r53 (KOORDINATION>GUI-2-66 point 1): log_cfg.cmd_log (CLI command log, cli/cli_cmd_log.py) can be
switched in settings "General" › Logs. Round trip, old config without the key (default on), remote form without
the field keeps the stored value, texts in 11 languages."""
import unittest

from cfg.logger_config import getNew_logging_cfg
from fnc.str_fnc import get_strTab
from gui.settings import general_model as model
from test_gui_dump_settings import TabTest, start


class ModelTest(unittest.TestCase):
    def test_default_on_and_round_trip(self):
        cfgs = start()
        form = model.form_from_cfg(*cfgs)
        self.assertIs(form['cmd_log'], True)
        result, errors = model.collect(form, *cfgs)
        self.assertEqual((errors, result['log']['cmd_log']), ([], True))
        self.assertNotIn('log', model.changed_parts(result, *cfgs))

    def test_switch_off(self):
        cfgs = start()
        result, errors = model.collect(dict(model.form_from_cfg(*cfgs), cmd_log=False), *cfgs)
        self.assertEqual((errors, result['log']['cmd_log']), ([], False))
        self.assertEqual(model.changed_parts(result, *cfgs), {'log'})

    def test_old_config_and_form_without_field(self):
        form = model.form_from_cfg(*start({'retention_days': 30, 'max_mb': 10, 'files': 3}))
        self.assertIs(form['cmd_log'], True)
        cfgs = start(dict(getNew_logging_cfg(), cmd_log=False))
        form = model.form_from_cfg(*cfgs)
        del form['cmd_log']
        result, _errors = model.collect(form, *cfgs)
        self.assertIs(result['log']['cmd_log'], False)

    def test_texts_in_every_language(self):
        for key in ('cfg_gen_cmd_log', 'cfg_gen_cmd_log_tip'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts)), 11, key)


class CmdLogTabTest(TabTest):
    def test_switch_off_is_saved_and_read(self):
        tab = self.tab()
        self.assertIs(tab._vars['cmd_log'].get(), True)
        tab._vars['cmd_log'].set(False)
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertIs(self.cfg.get_logging_cfg()['cmd_log'], False)
        self.assertIs(self.tab()._vars['cmd_log'].get(), False)             # read back
        from unittest.mock import patch
        from cli import cli_cmd_log
        with patch('cfg.popt_config.POPT_CFG', self.cfg):
            self.assertFalse(cli_cmd_log.is_enabled())                      # the reader sees it


del TabTest

if __name__ == '__main__':
    unittest.main()
