"""
B8 (Lücken-Audit R42): the automatic start of the DX mode (auto_on_dx_alarm, auto_reasons) could never be
switched on - nothing outside cfg/ called set_dx_mode_cfg. DxMode.set_cfg / CoreAPI.set_dx_mode_cfg are the
way for the DX mode window and CLI DXMODE AUTO; status() tells whether the automatic start is on.
"""
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.dx_mode_cfg import getNew_dx_mode_cfg, normalize_dx_mode_cfg
from core.dx_mode import DxMode


class _Store:
    """ like POPT_CFG: stores the normalized value, hands out a normalized copy """

    def __init__(self):
        self.value = getNew_dx_mode_cfg()
        self.saved = 0

    def get(self):
        return normalize_dx_mode_cfg(self.value)

    def set(self, cfg):
        self.value = normalize_dx_mode_cfg(cfg)

    def save(self):
        self.saved += 1


class TestSetCfg(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='dxb8_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.store = _Store()
        self.dx = DxMode(SimpleNamespace(), clock=time.time, cfg_get=self.store.get, cfg_set=self.store.set,
                         cfg_save=self.store.save, port_cfg_get=lambda pid: {}, data_dir=self.tmp)

    def test_switch_auto_on_and_off(self):
        self.assertFalse(self.dx.status()['auto'])               # factory value: by hand only
        with self.assertLogs('PoPT', 'INFO') as cm:
            cfg = self.dx.set_cfg({'auto_on_dx_alarm': True}, by='GUI')
        self.assertTrue(cfg['auto_on_dx_alarm'])
        self.assertTrue(self.store.value['auto_on_dx_alarm'])
        self.assertTrue(self.dx.status()['auto'])
        self.assertEqual(self.store.saved, 1)
        self.assertTrue(any('auto_on_dx_alarm: False -> True' in line and '(GUI)' in line for line in cm.output))
        with self.assertLogs('PoPT', 'INFO'):
            self.dx.set_cfg({'auto_on_dx_alarm': False})
        self.assertFalse(self.dx.status()['auto'])
        self.assertEqual(self.store.saved, 2)

    def test_auto_switch_reaches_the_alarm_path(self):
        # counter-check: with the factory value a DX alarm does not start the mode, after set_cfg it is allowed
        self.assertFalse(self.dx.cfg()['auto_on_dx_alarm'])
        with self.assertLogs('PoPT', 'INFO'):
            self.dx.set_cfg({'auto_on_dx_alarm': True, 'auto_reasons': ['dx', 'new']})
        self.assertTrue(self.dx.cfg()['auto_on_dx_alarm'])
        self.assertEqual(self.dx.status()['auto_reasons'], ['dx', 'new'])

    def test_other_keys_stay(self):
        self.store.value['tail_min'] = 33
        with self.assertLogs('PoPT', 'INFO'):
            self.dx.set_cfg({'auto_on_dx_alarm': True})
        self.assertEqual(self.store.value['tail_min'], 33)

    def test_values_normalized_and_unknown_ignored(self):
        with self.assertLogs('PoPT', 'WARNING') as cm:
            cfg = self.dx.set_cfg({'max_min': 10 ** 6, 'auto_on_dx_alarm': 'yes', 'bogus': 1})
        self.assertIn('bogus', cm.output[0])
        self.assertNotIn('bogus', self.store.value)
        self.assertFalse(cfg['auto_on_dx_alarm'])                # wrong type: unchanged
        self.assertLess(cfg['max_min'], 10 ** 6)                  # clamped

    def test_nothing_changed_nothing_saved(self):
        self.dx.set_cfg({'auto_on_dx_alarm': False})
        self.assertEqual(self.store.saved, 0)

    def test_save_false(self):
        with self.assertLogs('PoPT', 'INFO'):
            self.dx.set_cfg({'auto_on_dx_alarm': True}, save=False)
        self.assertEqual(self.store.saved, 0)

    def test_store_error_keeps_old_value(self):
        def broken(_cfg):
            raise OSError('disk')
        self.dx._cfg_set = broken
        with self.assertLogs('PoPT', 'ERROR'):
            cfg = self.dx.set_cfg({'auto_on_dx_alarm': True})
        self.assertFalse(cfg['auto_on_dx_alarm'])

    def test_save_error_logged(self):
        def broken():
            raise OSError('disk full')
        self.dx._cfg_save = broken
        with self.assertLogs('PoPT', 'ERROR') as cm:
            cfg = self.dx.set_cfg({'auto_on_dx_alarm': True})
        self.assertTrue(cfg['auto_on_dx_alarm'])
        self.assertIn('not saved', cm.output[0])


class TestCoreApi(unittest.TestCase):
    def test_passes_through_and_none_without_dx(self):
        from core.core_api import CoreAPI
        api = CoreAPI.__new__(CoreAPI)
        dx = mock.Mock()
        dx.set_cfg.return_value = {'auto_on_dx_alarm': True}
        with mock.patch.object(CoreAPI, 'get_dx_mode', return_value=dx):
            self.assertEqual(api.set_dx_mode_cfg({'auto_on_dx_alarm': True}, by='CLI'), {'auto_on_dx_alarm': True})
        dx.set_cfg.assert_called_once_with({'auto_on_dx_alarm': True}, by='CLI')
        with mock.patch.object(CoreAPI, 'get_dx_mode', return_value=None):
            self.assertIsNone(api.set_dx_mode_cfg({'auto_on_dx_alarm': True}))


if __name__ == '__main__':
    unittest.main()
