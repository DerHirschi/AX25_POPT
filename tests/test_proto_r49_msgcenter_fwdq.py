"""R49 tour: forward queue of the message center vs the BBS queue (pms_fwd_q). Invented calls MD<n>xxx."""
import unittest

from bbs import bbs_center_facade as cf
from bbs.bbs_center_write import BbsCenterWrite
from gui.msgcenter import write_model as wm, data_model as dm
from test_bbs_center_facade import FakeDB, make, q_row
from tests.log_assert import assert_no_logs


class FwdQueueTour(unittest.TestCase):
    def test_count_and_list_match_open_queue(self):
        db = FakeDB(queue=[q_row(1, 'MD2BBS'), q_row(2, 'MD2BBS', flag='DL'), q_row(3, 'MD4BBS', flag='$'),
                           q_row(4, 'MD4BBS', flag='S+')])
        face, _ = make(db)
        with assert_no_logs(self, 'PoPT'):
            tree = {f['id']: f for f in face.folders()}
            items = face.list('fwd_q')['items']
        self.assertEqual(tree['fwd_q']['count'], 2)
        self.assertEqual([i['fwd_id'] for i in items], [3, 1])
        rows = [dm.row_of(i) for i in items]
        self.assertEqual([r['fwd_id'] for r in rows], [3, 1])

    def test_open_entries_after_a_long_done_history(self):
        """ pms_fwd_q keeps done rows (S+/DL): the open ones must still be shown and counted """
        done = [q_row(i, 'MD2BBS', flag='S+') for i in range(1, cf.SCAN_MAX + 1)]
        db = FakeDB(queue=done + [q_row(cf.SCAN_MAX + 1, 'MD3BBS')])
        face, _ = make(db)
        tree = {f['id']: f for f in face.folders()}
        self.assertEqual(tree['fwd_q']['count'], 1)
        self.assertEqual([i['fwd_id'] for i in face.list('fwd_q')['items']], [cf.SCAN_MAX + 1])

    def test_dequeue_and_send_now_plan(self):
        calls = []
        bbs = type('B', (), {'del_fwd_q_by_FWD_ID': lambda s, ids: calls.append(('dq', ids)),
                             'fwd_now': lambda s, p: calls.append(('now', p)) or True})()
        wr = BbsCenterWrite(lambda: bbs, own_calls=lambda: ['MD1HST'])
        rows = [{'fwd_id': 7, 'bid': '7_MD1BBS', 'partner': 'MD2BBS'}, {'fwd_id': 9, 'bid': '9_MD1BBS'}]
        self.assertEqual(wm.run_plan(wr, wm.write_plan('dequeue', 'fwd_q', rows)), (True, ''))
        self.assertEqual(wm.run_plan(wr, wm.write_plan('send_now', 'partner:MD2BBS', rows[1:])), (True, ''))
        self.assertEqual(calls, [('dq', ['7', '9']), ('now', 'MD2BBS')])
        self.assertEqual(wr.dequeue([]), (False, 'no entry'))


if __name__ == '__main__':
    unittest.main()
