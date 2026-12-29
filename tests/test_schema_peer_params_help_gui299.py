"""GUI-299 (DEV-Handbuch): the schema help of 'Measure peer parameters' (db_maint_cfg.peer_params) said the kept
values could be deleted in the station info - the view is read only. Now it says where they show (user DB, tab
Stations, read only) and that the nightly job deletes them, as the help file data/help/*/topics/db_maint.txt."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg.schema import db


def entry(path):
    return next(e for e in db.ENTRIES if e['path'] == path)


class TestPeerParamsHelp(unittest.TestCase):
    def test_no_delete_in_the_station_info(self):
        de, en = entry('db_maint_cfg.peer_params')['help']
        self.assertNotIn('Stationsinfo', de)
        self.assertNotIn('station info', en.lower())
        self.assertIn('User-DB', de)
        self.assertIn('user DB', en)
        self.assertIn('nur lesen', de)
        self.assertIn('read only', en)
        self.assertIn('365', de)
        self.assertIn('365', en)


if __name__ == '__main__':
    unittest.main()
