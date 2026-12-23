import cli  # noqa: F401  (import order: avoids circular imports)
"""
Config key 'stat_compaction' (DEV-Statistik S2b, KOORDINATION>CONFIG-41): factory 30/400 days, 0 = never,
2..3650, older configs without the section get the factory values, schema knows both fields, local only.
"""
import pickle
import unittest

from cfg import cfg_schema as S
from cfg.popt_config import Main_CFG
from cfg.schema import LOCAL_ONLY_SECTIONS
from cfg.stat_compaction_cfg import CFG_KEY, getNew_stat_compaction_cfg, normalize_stat_compaction_cfg
from cfg_tmpdir import TmpDataDirMixin


class StatCompactionCfg(TmpDataDirMixin, unittest.TestCase):

    def test_factory(self):
        self.assertEqual(getNew_stat_compaction_cfg(), {'minute_keep_days': 30, 'hour_keep_days': 400})
        self.assertEqual(Main_CFG().get_CFG_by_key(CFG_KEY), getNew_stat_compaction_cfg())

    def test_old_config_without_section(self):
        cfg = Main_CFG()
        cfg.save_MAIN_CFG_to_file()
        self.assertTrue(cfg.flush_saves(10))
        with open('data/popt_cfg.popt', 'rb') as file:
            stored = pickle.load(file)
        stored.pop(CFG_KEY, None)
        with open('data/popt_cfg.popt', 'wb') as file:
            pickle.dump(stored, file, 2)
        self.assertEqual(Main_CFG().get_CFG_by_key(CFG_KEY), getNew_stat_compaction_cfg())

    def test_normalize(self):
        for raw, want in ((0, 0), (1, 2), (2, 2), (90, 90), (3650, 3650), (9999, 3650), (-1, 30), ('7', 30),
                          (True, 30), (None, 30), (2.5, 30)):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_stat_compaction_cfg({'minute_keep_days': raw})['minute_keep_days'], want)
        self.assertEqual(normalize_stat_compaction_cfg(None), getNew_stat_compaction_cfg())
        self.assertEqual(normalize_stat_compaction_cfg({'x': 1})['x'], 1)

    def test_schema_local_only(self):
        self.assertIn(CFG_KEY, LOCAL_ONLY_SECTIONS)
        for key in getNew_stat_compaction_cfg():
            path = CFG_KEY + '.' + key
            self.assertIsNotNone(S.find(path), path)
            self.assertFalse(S.remote_writable(path))
            self.assertTrue(S.validate(path, 0)[0])
            self.assertFalse(S.validate(path, 3651)[0])


if __name__ == '__main__':
    unittest.main()
