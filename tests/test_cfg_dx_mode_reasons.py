"""
PRIO 53 X-H (CORE>CONFIG-19): dx_mode_cfg['auto_reasons'] - station alarm reasons that start the DX mode by itself
(with auto_on_dx_alarm). Default ['dx'] (X10); an old config without the key gets the default; unknown values are
dropped, empty or broken -> ['dx']. The reasons equal core/station_alarm.REASONS without 'more'.
"""
import cli  # noqa: F401  (test convention: import order like PoPT)
import unittest

from cfg import cfg_schema as S
from cfg.dx_mode_cfg import AUTO_REASONS, getNew_dx_mode_cfg, normalize_dx_mode_cfg


class AutoReasons(unittest.TestCase):

    def test_same_as_station_alarm(self):
        from core.station_alarm import REASONS
        self.assertEqual(set(AUTO_REASONS), set(REASONS) - {'more'})

    def test_default_and_old_config(self):
        self.assertEqual(getNew_dx_mode_cfg()['auto_reasons'], ['dx'])
        self.assertEqual(normalize_dx_mode_cfg({'auto_on_dx_alarm': True})['auto_reasons'], ['dx'])
        self.assertIsNot(getNew_dx_mode_cfg()['auto_reasons'], getNew_dx_mode_cfg()['auto_reasons'])

    def test_normalize(self):
        cases = (
            (['rare', 'dx', 'rare', 'more', 'bogus', 5], ['rare', 'dx']),
            (('list', 'new'), ['new', 'list']),
            ([], ['dx']),
            (['more'], ['dx']),
            ('dx', ['dx']),
            (None, ['dx']),
        )
        for raw, want in cases:
            self.assertEqual(normalize_dx_mode_cfg({'auto_reasons': raw})['auto_reasons'], want, raw)

    def test_schema(self):
        entry = S.find('dx_mode_cfg.auto_reasons')
        self.assertIsNotNone(entry)
        self.assertEqual(entry['group'], 'dx_mode')
        self.assertFalse(S.remote_writable('dx_mode_cfg.auto_reasons'))
        self.assertTrue(S.validate('dx_mode_cfg.auto_reasons', ['dx', 'rare'])[0])
        self.assertFalse(S.validate('dx_mode_cfg.auto_reasons', ['bogus'])[0])


if __name__ == '__main__':
    unittest.main()
