""" R46 (KOORDINATION>BBS-71, DEV-GUI review): the BBS forward queue window read the whole table pms_fwd_q every
second and filtered in the GUI. Now the DB filters by flag (active: F, S=, SW, $; all: everything but DL), the BBS
passes the filter through, and the window reads every FWD_Q_POLL_S seconds (a filter change at once).
In-memory SQLite, invented calls (db_fixtures). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db

FLAGS = ('F', 'S=', 'SW', '$', 'S+', 'S-', 'DL', 'H')


class TestDbFilter(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db()

    def fill(self):
        """ one row per flag (the fixture rows are replaced) """
        self.db._commit_query("DELETE FROM pms_fwd_q;")
        for i, flag in enumerate(FLAGS):
            self.db._commit_query(
                "INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, "
                "to_bbs_call, fwd_bbs_call, size, subject, type, flag) "
                f"VALUES ('Q{i}-MD1BBS', 'Q{i}', {100 + i}, 'MD2ABC', 'MD2BBS.EU', 'MD2BBS', 'MD3ABC', 'MD3BBS.EU', "
                f"'MD3BBS', 'MD1BBS', 10, 'Test', 'P', '{flag}');")
        self.assertEqual(len(self.db.pms_get_active_fwd_q_for_GUI()), len(FLAGS))

    @staticmethod
    def flags(rows):
        return sorted(str(r[10]) for r in rows)

    def test_active_only(self):
        self.fill()
        self.assertEqual(self.flags(self.db.pms_get_fwd_q_for_GUI(active_only=True)), sorted(('F', 'S=', 'SW', '$')))

    def test_all_but_deleted(self):
        self.fill()
        self.assertEqual(self.flags(self.db.pms_get_fwd_q_for_GUI(active_only=False)),
                         sorted(f for f in FLAGS if f != 'DL'))

    def test_same_columns_as_before(self):
        self.fill()
        self.assertEqual([tuple(r) for r in self.db.pms_get_fwd_q_for_GUI(active_only=False)],
                         [tuple(r) for r in self.db.pms_get_active_fwd_q_for_GUI() if r[10] != 'DL'])


class TestBbsPassesFilter(unittest.TestCase):

    def test_filter_reaches_the_db(self):
        from bbs.bbs_main import BBS
        obj = BBS.__new__(BBS)
        obj._db = mock.MagicMock()
        obj.get_active_fwd_q_tab(active_only=True)
        obj._db.pms_get_fwd_q_for_GUI.assert_called_once_with(active_only=True)
        obj._db.pms_get_active_fwd_q_for_GUI.assert_not_called()
        obj.get_active_fwd_q_tab()
        obj._db.pms_get_active_fwd_q_for_GUI.assert_called_once_with()      # web sysop page and old callers


if __name__ == '__main__':
    unittest.main()
