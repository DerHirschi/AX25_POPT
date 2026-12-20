import cli  # noqa: F401  (import order: avoids circular imports)
"""WX retention (PRIO 23 F2): 365 days factory value, 0 = never; deleting via the DB's batch delete."""
import unittest
from datetime import datetime

from ax25aprs.aprs_wx import WX_KEEP_DAYS_DEFAULT, wx_keep_days, wx_purge_cutoff, wx_purge_old
from cfg.default_config import getNew_APRS_ais_cfg

NOW = datetime(2026, 6, 1, 12, 0, 0)


class FakeDB:
    def __init__(self):
        self.calls = []

    def aprsWX_delete_older(self, before, batch=2000, should_stop=None):
        self.calls.append(before)
        return 7


class TestWxRetention(unittest.TestCase):

    def test_factory_value(self):
        self.assertEqual(getNew_APRS_ais_cfg()['aprs_wx_keep_days'], 365)
        self.assertEqual(wx_keep_days(getNew_APRS_ais_cfg()), 365)
        self.assertEqual(wx_keep_days({}), WX_KEEP_DAYS_DEFAULT)
        self.assertEqual(wx_keep_days({'aprs_wx_keep_days': 'x'}), WX_KEEP_DAYS_DEFAULT)
        self.assertEqual(wx_keep_days({'aprs_wx_keep_days': -3}), 0)

    def test_cutoff(self):
        self.assertEqual(wx_purge_cutoff(10, NOW), datetime(2026, 5, 22, 12, 0, 0))
        self.assertIsNone(wx_purge_cutoff(0, NOW))

    def test_purge(self):
        db = FakeDB()
        self.assertEqual(wx_purge_old(db, 365, NOW), 7)
        self.assertEqual(db.calls, [datetime(2025, 6, 1, 12, 0, 0)])
        self.assertEqual(wx_purge_old(db, 0, NOW), 0)          # never: no DB call
        self.assertEqual(len(db.calls), 1)
        self.assertEqual(wx_purge_old(object(), 365, NOW), 0)  # DB without the delete


if __name__ == '__main__':
    unittest.main()
