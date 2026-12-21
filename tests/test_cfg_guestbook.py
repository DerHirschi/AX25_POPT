import cli  # noqa: F401  (import order: avoids circular imports)
"""
Guestbook settings of the node CLI (cfg/guestbook_cfg.py, R35, CLI>CONFIG-5):
POPT_CFG.get_guestbook_cfg()/set_guestbook_cfg(), defaults (off), clamped values, old configs,
schema limits and the import rule (a foreign export never switches the guestbook on).
"""
import os
import tempfile
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.guestbook_cfg import LIMITS, getNew_guestbook_cfg, normalize_guestbook_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

DEFAULTS = {'on': False, 'flood_interval_min': 10, 'flood_per_day': 5, 'keep': 50}


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(getNew_guestbook_cfg(), DEFAULTS)
        self.assertEqual(normalize_guestbook_cfg(None), DEFAULTS)
        self.assertEqual(normalize_guestbook_cfg({}), DEFAULTS)

    def test_limits(self):
        self.assertEqual(LIMITS, {'flood_interval_min': (0, 1440), 'flood_per_day': (0, 1000), 'keep': (1, 1000)})

    def test_clamped_and_invalid(self):
        got = normalize_guestbook_cfg({'flood_interval_min': 99999, 'flood_per_day': -3, 'keep': 0, 'on': 'yes'})
        self.assertEqual(got, {'on': False, 'flood_interval_min': 1440, 'flood_per_day': 0, 'keep': 1})
        got = normalize_guestbook_cfg({'flood_interval_min': 'x', 'flood_per_day': True, 'keep': None, 'on': 1})
        self.assertEqual(got, DEFAULTS)
        self.assertEqual(normalize_guestbook_cfg({'keep': '200', 'on': True})['keep'], 200)
        self.assertEqual(normalize_guestbook_cfg({'flood_per_day': float('inf')})['flood_per_day'], 5)

    def test_unknown_keys_kept(self):
        self.assertEqual(normalize_guestbook_cfg({'newer': 1})['newer'], 1)

    def test_copy(self):
        raw = {'keep': 20}
        normalize_guestbook_cfg(raw)
        self.assertEqual(raw, {'keep': 20})


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_getter_setter(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_guestbook_cfg(), DEFAULTS)
        cfg.set_guestbook_cfg({'on': True, 'flood_interval_min': 0, 'flood_per_day': 2000, 'keep': 30})
        self.assertEqual(cfg.get_guestbook_cfg(), {'on': True, 'flood_interval_min': 0, 'flood_per_day': 1000,
                                                    'keep': 30})
        got = cfg.get_guestbook_cfg()
        got['on'] = False                       # a copy
        self.assertTrue(cfg.get_guestbook_cfg()['on'])
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_guestbook_cfg()['keep'], 30)

    def test_old_config_without_key(self):
        cfg = Main_CFG()
        del cfg._config['guestbook']
        cfg.save_MAIN_CFG_to_file()
        old = Main_CFG()
        self.assertEqual(old._config['guestbook'], DEFAULTS)     # filled at load (default table)
        self.assertEqual(old.get_guestbook_cfg(), DEFAULTS)


class SchemaTest(unittest.TestCase):
    def test_entries(self):
        self.assertEqual(S.find('guestbook.on')['type'], 'bool')
        self.assertFalse(S.find('guestbook.on')['remote'])
        for key, limit in LIMITS.items():
            with self.subTest(key=key):
                self.assertEqual(S.find('guestbook.' + key)['range'], limit)
        self.assertEqual({e['path'] for e in S.SCHEMA if e['path'].startswith('guestbook.')},
                         {'guestbook.' + key for key in DEFAULTS})


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, guestbook):
        src = Main_CFG()
        src.set_guestbook_cfg(guestbook)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['general'])))

    def _import(self, doc, local_on):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                dst.set_guestbook_cfg(dict(DEFAULTS, on=local_on))
                T.apply_import(dst, doc, modes={'general': T.MODE_MERGE}, sections=['general'], backup=False)
                return dst.get_guestbook_cfg()
            finally:
                os.chdir(here)

    def test_exported(self):
        doc = self._doc({'on': True, 'keep': 70})
        self.assertEqual(doc['sections']['general']['guestbook']['keep'], 70)

    def test_import_never_switches_on(self):
        doc = self._doc({'on': True, 'flood_interval_min': 30, 'flood_per_day': 3, 'keep': 70})
        self.assertEqual(self._import(doc, local_on=False),
                         {'on': False, 'flood_interval_min': 30, 'flood_per_day': 3, 'keep': 70})
        self.assertTrue(self._import(doc, local_on=True)['on'])
        off = self._doc({'on': False})
        self.assertFalse(self._import(off, local_on=True)['on'])      # switching off is taken


if __name__ == '__main__':
    unittest.main()
