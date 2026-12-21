import cli  # noqa: F401  (import order: avoids circular imports)
"""
Network inventory switches (PRIO 63 B2, cfg/net_inventory_cfg.py, USERDB>CONFIG-2): defaults from
core/net_inventory/catalog.DEFAULTS with the master switch off, normalizing (unknown keys dropped, wrong type
gives the default, numbers clamped), Main_CFG getter/setter, old configs, schema and the import rule (a foreign
export never switches the inventory on).
"""
import os
import tempfile
import unittest

from cfg import cfg_schema as S, cfg_transfer as T
from cfg.net_inventory_cfg import LIMITS, SWITCHES, getNew_net_inventory_cfg, normalize_net_inventory_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.net_inventory.catalog import DEFAULTS as CATALOG


class NormalizeTest(unittest.TestCase):
    def test_defaults(self):
        new = getNew_net_inventory_cfg()
        self.assertFalse(new['enabled'])                                 # off by default
        self.assertEqual(dict(new, enabled=CATALOG['enabled']), CATALOG)  # everything else from the catalogue
        self.assertEqual(normalize_net_inventory_cfg(None), new)
        self.assertEqual(normalize_net_inventory_cfg({}), new)

    def test_every_key_described(self):
        self.assertEqual(set(SWITCHES) | set(LIMITS), set(CATALOG))
        for key, (low, high) in LIMITS.items():
            with self.subTest(key=key):
                self.assertTrue(low <= CATALOG[key] <= high)

    def test_wrong_type_gives_default(self):
        new = getNew_net_inventory_cfg()
        got = normalize_net_inventory_cfg({'enabled': 1, 'src_nr': 'no', 'pull_s': '30', 'tx_pause_ms': 1.5,
                                           'buffer_max': True, 'pos_confirm_n': None})
        self.assertEqual(got, new)

    def test_clamped(self):
        got = normalize_net_inventory_cfg({'pull_s': 1, 'tx_max_items': 99999, 'tx_pause_ms': -5,
                                           'buffer_max': 10, 'batch_max_items': 10 ** 9, 'pos_confirm_n': 0})
        self.assertEqual((got['pull_s'], got['tx_max_items'], got['tx_pause_ms'], got['buffer_max'],
                          got['batch_max_items'], got['pos_confirm_n']), (10, 5000, 0, 1000, 20000, 1))

    def test_unknown_keys_dropped(self):
        got = normalize_net_inventory_cfg({'enabled': True, 'newer': 1, 'src_mh': False})
        self.assertNotIn('newer', got)
        self.assertTrue(got['enabled'])
        self.assertFalse(got['src_mh'])

    def test_copy(self):
        raw = {'pull_s': 120}
        got = normalize_net_inventory_cfg(raw)
        got['pull_s'] = 5
        self.assertEqual(raw, {'pull_s': 120})


class MainCfgTest(TmpDataDirMixin, unittest.TestCase):
    def test_getter_setter(self):
        cfg = Main_CFG()
        self.assertEqual(cfg.get_net_inventory_cfg(), getNew_net_inventory_cfg())
        cfg.set_net_inventory_cfg({'enabled': True, 'pull_s': 99999, 'src_bbs': False})
        got = cfg.get_net_inventory_cfg()
        self.assertEqual((got['enabled'], got['pull_s'], got['src_bbs']), (True, 3600, False))
        got['enabled'] = False                      # a copy
        self.assertTrue(cfg.get_net_inventory_cfg()['enabled'])
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(Main_CFG().get_net_inventory_cfg()['pull_s'], 3600)

    def test_raw_garbage_read_normalized(self):
        cfg = Main_CFG()
        cfg._config['net_inventory'] = {'enabled': 'yes', 'pull_s': 'x', 'junk': 1}
        self.assertEqual(cfg.get_net_inventory_cfg(), getNew_net_inventory_cfg())

    def test_old_config_without_key(self):
        cfg = Main_CFG()
        del cfg._config['net_inventory']
        cfg.save_MAIN_CFG_to_file()
        old = Main_CFG()
        self.assertEqual(old._config['net_inventory'], getNew_net_inventory_cfg())   # filled at load
        self.assertFalse(old.get_net_inventory_cfg()['enabled'])


class SchemaTest(unittest.TestCase):
    def test_entries(self):
        paths = {e['path'] for e in S.SCHEMA if e['path'].startswith('net_inventory.')}
        self.assertEqual(paths, {'net_inventory.' + key for key in CATALOG})
        for key in SWITCHES:
            self.assertEqual(S.find('net_inventory.' + key)['type'], 'bool')
        for key, limit in LIMITS.items():
            with self.subTest(key=key):
                self.assertEqual(S.find('net_inventory.' + key)['range'], limit)
        self.assertFalse(any(S.find(p)['remote'] for p in paths))
        self.assertEqual({S.find(p)['owner'] for p in paths}, {'DEV-UserDB'})


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    def _doc(self, inventory):
        src = Main_CFG()
        src.set_net_inventory_cfg(inventory)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=['general'])))

    def _import(self, doc, local_on, mode=T.MODE_MERGE):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                dst.set_net_inventory_cfg({'enabled': local_on})
                T.apply_import(dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                return dst.get_net_inventory_cfg()
            finally:
                os.chdir(here)

    def test_exported(self):
        doc = self._doc({'pull_s': 300})
        self.assertEqual(doc['sections']['general']['net_inventory']['pull_s'], 300)

    def test_import_never_switches_on(self):
        doc = self._doc({'enabled': True, 'pull_s': 300})
        for mode in (T.MODE_MERGE, T.MODE_REPLACE):
            with self.subTest(mode=mode):
                got = self._import(doc, local_on=False, mode=mode)
                self.assertFalse(got['enabled'])
                self.assertEqual(got['pull_s'], 300)                  # the other values are taken
        self.assertTrue(self._import(doc, local_on=True)['enabled'])
        off = self._doc({'enabled': False})
        self.assertFalse(self._import(off, local_on=True)['enabled'])  # switching off is taken


if __name__ == '__main__':
    unittest.main()
