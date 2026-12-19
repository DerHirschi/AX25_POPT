import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Converse (released KOORDINATION>CONFIG-21): main key 'converse' with flood protection
settings rate_lines (0 = off, 0..200) and rate_window (1..120 s).
"""
import unittest

from cfg import cfg_transfer
from cfg.converse_cfg import getNew_converse_cfg, normalize_converse_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

DEFAULT = {'rate_lines': 20, 'rate_window': 10}


class ConverseNormalizeTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(getNew_converse_cfg(), DEFAULT)
        self.assertEqual(normalize_converse_cfg(None), DEFAULT)
        self.assertEqual(normalize_converse_cfg({}), DEFAULT)

    def test_limits_and_invalid_values(self):
        self.assertEqual(normalize_converse_cfg({'rate_lines': 0, 'rate_window': 1}),
                         {'rate_lines': 0, 'rate_window': 1})          # 0 lines = off
        self.assertEqual(normalize_converse_cfg({'rate_lines': 999, 'rate_window': 0}),
                         {'rate_lines': 200, 'rate_window': 1})
        self.assertEqual(normalize_converse_cfg({'rate_lines': -5, 'rate_window': 500}),
                         {'rate_lines': 0, 'rate_window': 120})
        self.assertEqual(normalize_converse_cfg({'rate_lines': 'x', 'rate_window': True}), DEFAULT)
        self.assertEqual(normalize_converse_cfg({'rate_lines': '30'})['rate_lines'], 30)

    def test_unknown_keys_kept_and_input_not_changed(self):
        raw = {'rate_lines': 999, 'future_key': 'x'}
        result = normalize_converse_cfg(raw)
        self.assertEqual(result['future_key'], 'x')
        self.assertEqual(raw['rate_lines'], 999)


class ConverseCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_default_and_save_load(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_converse_cfg(), DEFAULT)
        cfg.set_converse_cfg({'rate_lines': 5, 'rate_window': 30})
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_converse_cfg(), {'rate_lines': 5, 'rate_window': 30})

    def test_copy_semantics(self):
        cfg = Main_CFG()
        got = cfg.get_converse_cfg()
        got['rate_lines'] = 1
        self.assertEqual(cfg.get_converse_cfg(), DEFAULT)
        mine = {'rate_lines': 7, 'rate_window': 7}
        cfg.set_converse_cfg(mine)
        mine['rate_lines'] = 99
        self.assertEqual(cfg.get_converse_cfg()['rate_lines'], 7)

    def test_old_config_gets_missing_sub_keys(self):
        cfg = Main_CFG()
        cfg.set_CFG_by_key('converse', {'rate_lines': 3})
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_converse_cfg(), {'rate_lines': 3, 'rate_window': 10})

    def test_export_and_import(self):
        self.assertIn('converse', cfg_transfer.SECTIONS['general'])
        cfg = Main_CFG()
        doc = cfg_transfer.build_export(cfg, ['general'])
        doc['sections']['general']['converse'] = {'rate_lines': 500, 'rate_window': 30}
        cfg_transfer.apply_import(cfg, doc, sections=['general'], backup=False)
        self.assertEqual(cfg.get_converse_cfg(), {'rate_lines': 200, 'rate_window': 30})


if __name__ == '__main__':
    unittest.main()
