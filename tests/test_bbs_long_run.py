"""R38 long run: a sent mail must not stay in the forward queue (with its body) until restart.

Bare BBS (object.__new__) with a stub DB; invented calls MD<n>xxx.
"""
import logging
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


class TestStepsKeepRunning(unittest.TestCase):
    """ CLEANUP>BBS-7 H2: one failing step must not stop the later ones (forward standing still for days) """
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.box = object.__new__(BBS)
        self.box._logTag = 'test: '
        self.calls = []

    def _rec(self, name, fail=False):
        def fnc(*_a):
            self.calls.append(name)
            if fail:
                raise RuntimeError(name)
        return fnc

    def test_60sec_import_fails_forward_still_checked(self):
        box = self.box
        box._var_task_60sec = 0
        box._tasker_q_prio, box._tasker_q = [], []
        box._mail_import_task = self._rec('import', fail=True)
        box._check_msg2fwd = self._rec('check')
        box._status_counts_task = self._rec('counts')
        for name in ('_pn_balance_schedule', '_bl_group_warn_schedule', '_sysop_gate_flush', '_speed_store_flush'):
            setattr(box, name, self._rec(name))
        box._60sec_task()               # R73 F6: it queues its steps, the BBS task queue runs one per call
        self.assertEqual(self.calls, [])
        while box._tasker_queue():
            pass
        self.assertEqual(self.calls[:3], ['import', 'check', 'counts'])

    def test_main_cron_early_step_fails(self):
        box = self.box
        for name in ('_web_pn_task', '_sys_pn_task', '_l4_hint_task', '_mail_beacon_task', '_mail_beacon_rx_task',
                     '_passive_fwd_task', '_60sec_task'):
            setattr(box, name, self._rec(name))
        box._prune_dead_fwd_conns = self._rec('prune', fail=True)
        box._pms_cfg_hasChanged = True
        box._reinit = self._rec('reinit', fail=True)
        box.main_cron()
        self.assertEqual(self.calls[0], 'prune')
        self.assertIn('_passive_fwd_task', self.calls)
        self.assertEqual(self.calls[-2:], ['reinit', '_60sec_task'])

    def test_task_lock_released_after_error(self):
        box = self.box
        box._check_task_lock = False
        box._pms_cfg = dict(enable_fwd=True)
        box._in_msg_fwd_check = self._rec('in', fail=True)
        with self.assertRaises(RuntimeError):
            box._check_msg2fwd()
        self.assertFalse(box._check_task_lock)

    def test_failing_task_in_queue(self):
        box = self.box
        box._tasker_q_prio = ['_exec_fwdQ', '_build_new_fwd_Q']
        box._tasker_q = []
        box._exec_fwdQ_task = self._rec('exec', fail=True)
        box._build_new_fwd_Q_task = self._rec('build')
        self.assertTrue(box._tasker_queue())
        self.assertTrue(box._tasker_queue())
        self.assertEqual(self.calls, ['exec', 'build'])


class TestDeadConnTimeout(unittest.TestCase):
    """ KOORDINATION: t_o_dead_conn 0 switched the timeout off; now 0 / below 1 -> 5 min, at least 1 min """
    def test_rule(self):
        from bbs.bbs_cfg_check import dead_conn_minutes
        for value, minutes in ((0, 5), (-3, 5), ('x', 5), (None, 5), (1, 1), (3, 3), (30, 30), ('5', 5)):
            self.assertEqual(dead_conn_minutes(value), minutes, value)

    def test_fixed_on_load_and_written_back_once(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        box = object.__new__(BBS)
        box._logTag = 'test: '
        box._pms_cfg = dict(fwd_bbs_cfg={A: dict(t_o_dead_conn=0), B: dict(t_o_dead_conn=3), 'MD4BBS': {}})
        box._fwd_cfg = box._pms_cfg['fwd_bbs_cfg']
        with mock.patch('bbs.bbs_main.POPT_CFG') as cfg:
            self.assertEqual(box._fix_dead_conn_timeouts(), [A])
            cfg.set_BBS_cfg.assert_called_once()
            cfg.request_save.assert_called_once()
            self.assertEqual(cfg.set_BBS_cfg.call_args[0][0]['fwd_bbs_cfg'][A]['t_o_dead_conn'], 5)
            self.assertEqual(box._fwd_cfg[B]['t_o_dead_conn'], 3)
            cfg.reset_mock()
            self.assertEqual(box._fix_dead_conn_timeouts(), [])
            cfg.set_BBS_cfg.assert_not_called()

    def test_session_with_zero_times_out(self):
        """ a silent session with t_o_dead_conn 0 ends after 5 min (before: never) """
        from bbs.bbs_fwd_connection import BBSConnection
        conn = object.__new__(BBSConnection)
        conn._fwd_cfg = dict(t_o_dead_conn=0)
        conn._dest_bbs_call = A
        conn._state = 3
        conn._rx_total = 0
        conn.end_conn = mock.Mock()
        conn._timeout_reason = lambda: 'silent'
        conn._conn_to_timer = 0.0                     # last activity long ago
        conn._check_conn_timeout()
        conn.end_conn.assert_called_once()


if __name__ == '__main__':
    unittest.main()
