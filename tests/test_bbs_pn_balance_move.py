"""
PRIO 58d stage 2: a PN waiting for a partner with 'fwd_balance_pn' that is down for fwd_balance_fail_h hours
is handed to the best other partner with the switch. It stays in exactly one queue (memory and DB), no double
forward, no loss: the entry leaves the memory queue first, a running session of the old partner stops it, a
DB that does not move it puts it back. Calls invented (MD<n>xxx).
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs.bbs_main import BBS

A, B, C = 'MD2BBS', 'MD3BBS', 'MD4BBS'
NOW = 1_800_000_000.0
TARGET = 'MD5BBS.#SAW.SAA.DEU.EU'


class FakeQ:
    """ pms_fwd_q as bbs_fwd_q_move (DB>BBS-17 + reserved) sees it: FWDID -> [BID, call, flag] """

    def __init__(self):
        self.rows = {}

    def add(self, bid, call, flag='$'):
        self.rows[f'{bid}-{call}'] = [bid, call, flag]

    def move(self, fwd_id, new_call, reserved=False):
        row = self.rows.get(fwd_id)
        if not row or row[2] not in (('F', '$') if reserved else ('F',)):
            return ''
        new_id = f'{row[0]}-{new_call.upper()}'
        if row[1] == new_call or new_id in self.rows:
            return ''
        del self.rows[fwd_id]
        self.rows[new_id] = [row[0], new_call.upper(), 'F']
        return new_id

    def queues_of(self, bid):
        return sorted(r[1] for r in self.rows.values() if r[0] == bid)


def entry(bid, typ='P', flag='F', to_bbs=TARGET, stamps=(b'R:261222/1000Z @:MD9BBS.#X.DEU.EU #:1 $:' ,)):
    text = b'Subject\r\n' + b'\r\n'.join(s + bid.encode() for s in stamps) + b'\r\n\r\nHello\r\n\x1a\r'
    return dict(fwd_id=f'{bid}-{A}', bid=bid, mid=1, to_call='MD6USR', to_bbs=to_bbs,
                to_bbs_call=to_bbs.split('.')[0], typ=typ, flag=flag, text_msg=text, fwd_bbs_call=A)


class Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('time.time', return_value=NOW)
        p.start()
        self.addCleanup(p.stop)
        self.q = FakeQ()
        self.box = self.make({c: {'pn_fwd_h_out': ['#SAW'], 'fwd_balance_pn': True} for c in (A, B, C)})

    def make(self, cfg):
        box = BBS.__new__(BBS)
        box._logTag = 't: '
        box._pms_cfg = {'pn_auto_path': 0}
        box._fwd_cfg = cfg
        box._fwd_connections = []
        box._tasker_q_prio, box._tasker_q = [], []
        box._db = mock.Mock()
        box._db.bbs_get_in_marks.return_value = []
        box._db.bbs_fwd_q_move.side_effect = self.q.move
        box._fwd_BBS_q = {c: {'bbs_fwd_q': {}, 'bbs_fwd_next_q': []} for c in cfg}
        return box

    def queue(self, bid, **kw):
        e = entry(bid, **kw)
        self.box._fwd_BBS_q[A]['bbs_fwd_q'][bid] = e
        self.box._fwd_BBS_q[A]['bbs_fwd_next_q'].append(bid)
        self.q.add(bid, A)
        return e

    def down(self, call, hours=7):
        self.box._st().note_error(call, 'connect', now=NOW - hours * 3600)

    def in_mem(self, call, bid):
        return bid in self.box._fwd_BBS_q[call]['bbs_fwd_q']


class TestMove(Base):

    def test_moved_after_outage_one_queue(self):
        self.queue('BID1')
        self.down(A)
        self.assertEqual(self.box._pn_balance_move_task(), 1)
        self.box._db.bbs_fwd_q_move.assert_called_once_with(f'BID1-{A}', B, reserved=True)
        self.assertFalse(self.in_mem(A, 'BID1'))
        self.assertNotIn('BID1', self.box._fwd_BBS_q[A]['bbs_fwd_next_q'])
        self.assertEqual(self.q.queues_of('BID1'), [B])                 # exactly one queue
        self.assertIn('_build_new_fwd_Q', self.box._tasker_q_prio)       # the new partner loads it
        self.assertEqual(self.box._pn_balance_move_task(), 0)            # second run: nothing twice

    def test_not_before_the_hours(self):
        self.queue('BID1')
        self.down(A, hours=5)
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.box._pms_cfg['fwd_balance_fail_h'] = 4
        self.assertEqual(self.box._pn_balance_move_task(), 1)

    def test_fastest_other_partner(self):
        self.queue('BID1')
        self.down(A)
        self.box._st().session_end(C, started=NOW - 100, now=NOW - 90, rx=9000)
        self.box._pn_balance_move_task()
        self.assertEqual(self.q.queues_of('BID1'), [C])


class TestNoLossNoDouble(Base):

    def check_back(self, bid='BID1'):
        self.assertTrue(self.in_mem(A, bid))
        self.assertIn(bid, self.box._fwd_BBS_q[A]['bbs_fwd_next_q'])
        self.assertEqual(self.q.queues_of(bid), [A])

    def test_db_refuses_entry_back(self):
        self.queue('BID1')
        self.q.rows[f'BID1-{A}'][2] = 'S='                                # not waiting any more
        self.down(A)
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.check_back()

    def test_db_without_reserved_entry_back(self):
        self.queue('BID1')
        self.box._db.bbs_fwd_q_move.side_effect = lambda fwd_id, new: self.q.move(fwd_id, new)
        self.down(A)
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.check_back()

    def test_value_error_entry_back(self):
        self.queue('BID1')
        self.box._db.bbs_fwd_q_move.side_effect = ValueError('FWDID too long')
        self.down(A)
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.check_back()

    def test_running_session_of_the_old_partner(self):
        self.queue('BID1')
        self.down(A)
        conn = mock.Mock()
        conn.get_dest_bbs_call.return_value = A
        self.box._fwd_connections = [conn]
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.box._db.bbs_fwd_q_move.assert_not_called()
        self.check_back()

    def test_session_starts_while_moving(self):
        self.queue('BID1')
        self.down(A)
        conn = mock.Mock()
        conn.get_dest_bbs_call.return_value = A
        calls = iter(([], [conn]))
        with mock.patch.object(self.box, '_get_fwd_conns', side_effect=lambda **kw: next(calls)):
            self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.box._db.bbs_fwd_q_move.assert_not_called()
        self.check_back()


class TestNotMoved(Base):

    def test_cases(self):
        self.down(A)
        self.queue('BL1', typ='B')
        self.queue('SW1', flag='SW')
        self.queue('DIR', to_bbs='MD2BBS.#SAW.SAA.DEU.EU')                # A is the target itself
        self.queue('LOOP', stamps=(b'R:261222/1000Z @:MD3BBS.#SAW.DEU.EU #:1 $:',
                                   b'R:261222/0900Z @:MD4BBS.#SAW.DEU.EU #:1 $:'))
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        for bid in ('BL1', 'SW1', 'DIR', 'LOOP'):
            self.assertEqual(self.q.queues_of(bid), [A], bid)
            self.assertTrue(self.in_mem(A, bid), bid)

    def test_others_down_or_without_switch(self):
        self.queue('BID1')
        self.down(A)
        self.down(B)
        self.box._fwd_cfg[C]['fwd_balance_pn'] = False
        self.assertEqual(self.box._pn_balance_move_task(), 0)
        self.assertEqual(self.q.queues_of('BID1'), [A])

    def test_old_partner_without_switch(self):
        self.queue('BID1')
        self.down(A)
        self.box._fwd_cfg[A]['fwd_balance_pn'] = False
        self.assertEqual(self.box._pn_balance_move_task(), 0)

    def test_bounded_per_run(self):
        self.down(A)
        for i in range(25):
            self.queue(f'B{i}')
        self.assertEqual(self.box._pn_balance_move_task(), BBS.BALANCE_MOVE_MAX)

    def test_scheduled_only_with_a_switch(self):
        box = self.make({A: {}, B: {}})
        box._var_task_60sec = 0
        for name in ('_mail_import_task', '_check_msg2fwd', '_status_counts_task', '_bl_group_warn_schedule',
                     '_sysop_gate_flush', '_speed_store_flush'):
            setattr(box, name, mock.Mock())

        def minute():                   # R73 F6: the 60 s task queues its steps, the plain queue runs them
            box._var_task_60sec = 0
            box._60sec_task()
            while box._tasker_q:
                name = box._tasker_q.pop(0)
                box._plain_tasks()[name]()
        minute()
        self.assertNotIn('_pn_balance_move', box._tasker_q_prio)
        box._fwd_cfg[B]['fwd_balance_pn'] = True
        minute()
        self.assertIn('_pn_balance_move', box._tasker_q_prio)


class TestWithTheRealDbFunction(Base):
    """ the same move against bbs_fwd_q_move on SQLite (DEV-DB fb2cb85b/36ed52fd): row '$' -> new partner 'F' """

    def test_end_to_end(self):
        from db_fixtures import make_memory_db
        from test_db_bbs_fwd_move import add_row, rows
        db = make_memory_db()
        old_id = add_row(db, partner=A, flag='$', bid='BID1')
        self.box._db = db
        db.bbs_get_in_marks = lambda bid: []
        e = entry('BID1')
        self.box._fwd_BBS_q[A]['bbs_fwd_q']['BID1'] = e
        self.down(A)
        self.assertEqual(self.box._pn_balance_move_task(), 1)
        got = {k: v for k, v in rows(db).items() if v['BID'] == 'BID1'}     # the fixture has rows of its own
        self.assertEqual(list(got), [f'BID1-{B}'])
        self.assertEqual((got[f'BID1-{B}']['fwd_bbs_call'], got[f'BID1-{B}']['flag']), (B, 'F'))
        self.assertNotIn(old_id, got)
        self.assertFalse(self.in_mem(A, 'BID1'))
        self.assertEqual(self.box._pn_balance_move_task(), 0)


if __name__ == '__main__':
    unittest.main()
