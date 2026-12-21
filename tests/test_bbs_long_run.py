"""R38 long run: a sent mail must not stay in the forward queue (with its body) until restart.

Bare BBS (object.__new__) with a stub DB; invented calls MD<n>xxx.
"""
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus

A, B = 'MD2BBS', 'MD3BBS'


def _entry(flag, typ='B'):
    return dict(flag=flag, typ=typ, comp_msg=b'x' * 1000, text_msg=b'y' * 1000)


def _box(queues, next_q=None):
    box = object.__new__(BBS)
    box._db = mock.Mock()
    box._fwd_BBS_q = {call: dict(bbs_fwd_q=q, bbs_fwd_next_q=list((next_q or {}).get(call, [])),
                                 bbs_fwd_timeout=0, bbs_fwd_error_c=0)
                      for call, q in queues.items()}
    return box


class TestPruneAfterAck(unittest.TestCase):
    def test_sent_mail_leaves_the_queue(self):
        box = _box({A: {'1': _entry('S+'), '2': _entry('S-'), '3': _entry('F')}})
        box.ack_fwd_q()
        self.assertEqual(list(box._fwd_BBS_q[A]['bbs_fwd_q']), ['3'])
        self.assertEqual(box._fwd_BBS_q[A]['bbs_fwd_done_c'], 2)
        acked = {c.args for c in box._db.bbs_ack_outMsg_by_BID.call_args_list}
        self.assertEqual(acked, {('1', 'S+'), ('2', 'S-')})

    def test_second_ack_writes_nothing_again(self):
        """ before: every block wrote all mails sent since start again """
        box = _box({A: {'1': _entry('S+')}})
        box.ack_fwd_q()
        box._db.reset_mock()
        box.ack_fwd_q()
        box._db.bbs_ack_outMsg_by_BID.assert_not_called()

    def test_kept_while_another_partner_has_it_open(self):
        """ S+ at A must still win when B later answers S- (ack_fwd_q prefers S+) """
        box = _box({A: {'1': _entry('S+')}, B: {'1': _entry('$')}}, next_q={B: ['1']})
        box.ack_fwd_q()
        self.assertIn('1', box._fwd_BBS_q[A]['bbs_fwd_q'])
        box._fwd_BBS_q[B]['bbs_fwd_q']['1']['flag'] = 'S-'
        box._fwd_BBS_q[B]['bbs_fwd_next_q'] = []
        box._db.reset_mock()
        box.ack_fwd_q()
        box._db.bbs_ack_outMsg_by_BID.assert_called_once_with('1', 'S+')
        self.assertEqual(box._fwd_BBS_q[A]['bbs_fwd_q'], {})
        self.assertEqual(box._fwd_BBS_q[B]['bbs_fwd_q'], {})

    def test_waiting_and_internal_error_stay(self):
        box = _box({A: {'1': _entry('SW'), '2': _entry('S='), '3': _entry('IE')}})
        box.ack_fwd_q()
        self.assertEqual(sorted(box._fwd_BBS_q[A]['bbs_fwd_q']), ['1', '2', '3'])

    def test_many_blocks_bounded(self):
        box = _box({A: {}})
        q = box._fwd_BBS_q[A]['bbs_fwd_q']
        for i in range(500):
            q[str(i)] = _entry('S+')
            box.ack_fwd_q()
        self.assertEqual(q, {})
        self.assertEqual(box._fwd_BBS_q[A]['bbs_fwd_done_c'], 500)


class TestStatusCountsOpenOnly(unittest.TestCase):
    def test_done_entries_not_counted(self):
        queue = {'1': _entry('S+', 'P'), '2': _entry('F', 'P'), '3': _entry('$', 'B'), '4': _entry('R', 'B')}
        bbs = mock.Mock()
        bbs.get_pms_cfg.return_value = dict(user='MD1BBS', enable_fwd=True)
        bbs.get_bbsQ_vars.return_value = {A: dict(bbs_fwd_q=queue, bbs_fwd_timeout=0, bbs_fwd_error_c=0)}
        bbs.get_fwd_connections.return_value = []
        bbs.get_fwdCfg.return_value = {}
        snap = BBSStatus().snapshot(bbs, now=1000.0)
        part = [p for p in snap['partners'] if p['call'] == A][0]
        self.assertEqual((part['q_pn'], part['q_bl']), (1, 1))


if __name__ == '__main__':
    unittest.main()
