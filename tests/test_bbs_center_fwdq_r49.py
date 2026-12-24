"""Testwache R49-MC-2 (KOORDINATION>BBS-81): the forward queue of the message center filters the open entries
BEFORE it limits them; with the R46 DB call (pms_get_fwd_q_for_GUI) the DB filters already. Invented calls."""
import unittest

from bbs import bbs_center_facade as cf
from tests.log_assert import assert_no_logs
from tests.test_bbs_center_facade import FakeDB, make, q_row


class FilteringDB(FakeDB):
    """ like sql_db pms_get_fwd_q_for_GUI: active_only gives F, S=, SW, $ only """
    def __init__(self, **kw):
        super().__init__(**kw)
        self.calls = []

    def pms_get_fwd_q_for_GUI(self, active_only=True):
        self.calls.append(active_only)
        rows = list(self.queue)
        return [r for r in rows if r[10] in ('F', 'S=', 'SW', '$')] if active_only else rows

    def pms_get_active_fwd_q_for_GUI(self):
        raise AssertionError('the whole table is not read when the DB can filter')


class TestFilterBeforeLimit(unittest.TestCase):
    def test_db_filters_open_only(self):
        done = [q_row(i, 'MD2BBS', flag='S+') for i in range(1, cf.SCAN_MAX + 5)]
        db = FilteringDB(queue=done + [q_row(cf.SCAN_MAX + 9, 'MD3BBS', flag='SW')])
        face, _ = make(db)
        with assert_no_logs(self, 'PoPT'):
            tree = {f['id']: f for f in face.folders()}
            items = face.list('fwd_q')['items']
        self.assertEqual(tree['fwd_q']['count'], 1)
        self.assertEqual([i['fwd_id'] for i in items], [cf.SCAN_MAX + 9])
        self.assertTrue(db.calls and all(db.calls))

    def test_limit_counts_open_rows(self):
        """ the limit applies to the open rows, the newest first """
        rows = [q_row(i, 'MD2BBS', flag='S+' if i % 2 else 'F') for i in range(1, 2 * cf.SCAN_MAX + 7)]
        face, _ = make(FakeDB(queue=rows))
        with assert_no_logs(self, 'PoPT'):
            got = face._queue_rows(face._db())
        self.assertEqual(len(got), cf.SCAN_MAX)
        self.assertTrue(all(r['flag'] == 'F' for r in got))
        self.assertEqual(got[0]['fwd_id'], 2 * cf.SCAN_MAX + 6)         # the newest open entry is shown


if __name__ == '__main__':
    unittest.main()
