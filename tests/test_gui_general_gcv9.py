"""GCV-9 (Testwache 30.12., data loss class B): the settings window's OK wrote the guestbook settings of the node CLI
back to the factory values in the remote GUI when its page had never been shown.

Two causes, both fixed:
- cfg/cfg_remote_copy.DATA_AREAS named 'guestbook' a large data area: never read at the login, a window got an empty
  copy (normalized: the factory values) that was not marked as such (GUI-42 FactoryBased did not refuse the write).
  It is a config area of four values now, read at the login like the others.
- Settings > General compared what its form gives with the config as it is at OK, not with the form it was built
  with: a part the user never touched was written when the config had changed meanwhile. Now only parts whose
  fields changed in the form are written.
Values off the factory defaults, no network, no file of the user (TmpDataDir)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from test_cfg_general_settings import TabTest

SEEDED = {'on': True, 'flood_interval_min': 7, 'flood_per_day': 3, 'keep': 444}


class TestGeneralWritesOnlyTouchedParts(TabTest):
    def test_untouched_guestbook_is_not_written_back(self):
        """ the page was built with the factory values, the station's came later: OK keeps the station's """
        self.cfg.set_guestbook_cfg(dict(SEEDED))
        self.tab.save_config()
        self.assertEqual(self.cfg.get_guestbook_cfg(), SEEDED)

    def test_a_touched_guestbook_is_written(self):
        self.tab._vars['gb_keep'].set('321')
        self.tab.save_config()
        self.assertEqual(self.cfg.get_guestbook_cfg()['keep'], 321)

    def test_untouched_log_and_units_stay(self):
        log = dict(self.cfg.get_logging_cfg())
        unit = dict(self.cfg.get_unit_cfg())
        self.tab.save_config()
        self.assertEqual(self.cfg.get_logging_cfg(), log)
        self.assertEqual(self.cfg.get_unit_cfg(), unit)


class TestGuestbookIsAConfigArea(unittest.TestCase):
    def test_not_a_data_area(self):
        from cfg import cfg_remote_copy as R
        self.assertNotIn('guestbook', R.DATA_AREAS)
        self.assertIn('conn_history', R.DATA_AREAS)


if __name__ == '__main__':
    unittest.main()
