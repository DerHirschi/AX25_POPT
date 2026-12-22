import cli  # noqa: F401  (import order: avoids circular imports)
"""
Notify category 'station_alarm' (R41 D7, CORE>CONFIG-16): replaces 'dx_alarm'; a stored switch of 'dx_alarm' is
taken over on load (main switch and per target), then the old name is gone.
"""
import unittest

from cfg.notify_cfg import CATEGORIES, normalize_notify_cfg
from cfg.notify_category_tr import CATEGORY_TR
from cfg.schema import notify as notify_schema


class StationAlarmCategoryTest(unittest.TestCase):
    def test_category(self):
        self.assertIs(CATEGORIES['station_alarm'], False)
        self.assertNotIn('dx_alarm', CATEGORIES)
        self.assertIn('station_alarm', notify_schema.CATEGORY_TEXTS)
        self.assertIn('station_alarm', CATEGORY_TR)

    def test_takeover_of_dx_alarm(self):
        cfg = normalize_notify_cfg({'categories': {'dx_alarm': True},
                                    'targets': {'log': {'enabled': True, 'categories': {'dx_alarm': True}}}})
        self.assertTrue(cfg['categories']['station_alarm'])
        self.assertNotIn('dx_alarm', cfg['categories'])
        self.assertTrue(cfg['targets']['log']['categories']['station_alarm'])
        # an explicit new switch wins over the old one; an invalid old value is no takeover
        cfg = normalize_notify_cfg({'categories': {'dx_alarm': True, 'station_alarm': False}})
        self.assertFalse(cfg['categories']['station_alarm'])
        cfg = normalize_notify_cfg({'categories': {'dx_alarm': 'on'}})
        self.assertFalse(cfg['categories']['station_alarm'])
        # stays after a second load (stored without the old name)
        self.assertEqual(normalize_notify_cfg(normalize_notify_cfg({'categories': {'dx_alarm': True}}))
                         ['categories']['station_alarm'], True)


if __name__ == '__main__':
    unittest.main()
