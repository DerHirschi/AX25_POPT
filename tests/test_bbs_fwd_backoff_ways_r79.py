"""KOORDINATION>BBS-204 (live log 2.127.93): the forward backoff of R63 b did not hold. The log said 'failure N in a
row, next try not before 60 min', but a new try came about every 5 min: with mail in the queue the forward queue
(_exec_fwdQ_task) started a connect after every BBS timeout past the backoff; the MAIL beacon and the planner's
catch-up did the same. Now every automatic way asks BACKOFF.held; only a start by hand goes. Fake clock, MD<n>xxx."""
import unittest
from unittest import mock
from unittest.mock import MagicMock, patch

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_backoff as bo
from cfg.string_tab_planner import STR_TABLE_PLANNER
from schedule import plan_view
from tests import test_bbs_status as ts
from tests.log_assert import assert_no_logs

A = ts.A


class Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


def failed(book, call, n):
    for _ in range(n):
        book.failed(call)


class Book(unittest.TestCase):
    def test_no_start_before_wait_of_failure_n(self):
        """ after failure N an automatic start waits wait_s(N) - checked minute by minute """
        for n in range(1, 8):
            clock = Clock()
            book = bo.FwdBackoff(clock)
            failed(book, A, n)
            wait = bo.FwdBackoff.wait_s(n)
            for minute in range(0, 70):
                clock.t = 5000.0 + minute * 60
                self.assertEqual(book.held(A + '-2'), minute * 60 < wait, (n, minute))
            self.assertEqual(book.left_s(A), 0.0)

    def test_failure_1_waits_for_the_plan_only(self):
        """ wanted (bbs_fwd_backoff docstring): the 1st failure gives no extra wait, the log shows no 'next try' """
        book = bo.FwdBackoff(Clock())
        self.assertEqual(book.failed(A), (1, 0.0, False))
        self.assertFalse(book.held(A))


class Ways(unittest.TestCase):
    """ every automatic way of the BBS holds while the backoff holds; the sysop's start goes """

    def setUp(self):
        self.clock = Clock()
        self.book = bo.FwdBackoff(self.clock)
        for p in (patch.object(bo, 'BACKOFF', self.book), mock.patch('bbs.bbs_main.BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)

    def box(self):
        box = ts.bare_bbs()
        tasker = MagicMock(auto_connections={})
        box._port_handler = MagicMock(get_scheduled_tasker=lambda: tasker)
        box._port_handler.start_SchedTask_man.return_value = object()
        box.set_bbs_timeout = mock.Mock()
        box._check_msg2fwd = mock.Mock()
        box.note_fwd_error = mock.Mock()
        box.count_opt_statistic = mock.Mock()
        box.outgoing_calls_on = lambda: True
        return box

    def test_queue_holds_without_error_then_starts(self):
        box = self.box()
        failed(self.book, A, 5)                                         # 60 min
        with mock.patch('bbs.bbs_main.fwd_window.conn_open', return_value=True):
            for minute in range(0, 60, 5):                              # the BBS timeout came every 5 min
                self.clock.t = 5000.0 + minute * 60
                box._fwd_BBS_q[A]['bbs_fwd_timeout'] = 0
                box._exec_fwdQ_task()
            box._port_handler.start_SchedTask_man.assert_not_called()
            box.note_fwd_error.assert_not_called()
            box.count_opt_statistic.assert_not_called()
            self.clock.t = 5000.0 + 3600
            box._exec_fwdQ_task()
        box._port_handler.start_SchedTask_man.assert_called_once()

    def test_start_auto_fwd_holds_force_goes(self):
        box = self.box()
        failed(self.book, A, 3)
        with mock.patch('bbs.bbs_main.fwd_window.conn_open', return_value=True):
            self.assertIsNone(box.start_autoFwd(A))
            box._port_handler.start_SchedTask_man.assert_not_called()
            self.assertIsNotNone(box.start_autoFwd(A, force=True))      # fwd_now / 'start forward' by hand

    def test_mail_beacon_names_the_backoff(self):
        box = self.box()
        box._fwd_cfg[A]['fwd_on_beacon'] = True
        box.is_fwd_enabled = lambda: True
        box.is_fwd_stopping = lambda port_id: False
        box._is_block_limit = lambda port_id: False
        box._port_cfg = lambda port_id: {}
        failed(self.book, A, 2)
        with mock.patch('bbs.bbs_main.fwd_window.conn_open', return_value=True):
            self.assertEqual(box._beacon_fwd_blocker(A), 'connect script failed, waiting (backoff)')
            self.clock.t += 600
            self.assertNotEqual(box._beacon_fwd_blocker(A), 'connect script failed, waiting (backoff)')

    def test_queue_untouched_without_failures(self):
        box = self.box()
        with assert_no_logs(self, 'PoPT', 'ERROR'), \
                mock.patch('bbs.bbs_main.fwd_window.conn_open', return_value=True):
            box._exec_fwdQ_task()
        box._port_handler.start_SchedTask_man.assert_called_once()


class Planner(unittest.TestCase):
    def setUp(self):
        from schedule.popt_sched_tasker import PoPTSchedule_Tasker
        self.book = bo.FwdBackoff(Clock())
        p = patch.object(bo, 'BACKOFF', self.book)
        p.start()
        self.addCleanup(p.stop)
        self.tasker = PoPTSchedule_Tasker.__new__(PoPTSchedule_Tasker)
        self.tasker.auto_connections = {}
        self.tasker._port_handler = MagicMock()
        self.started = []

    def task(self):
        from cfg.constant import TASK_TYP_FWD
        self.tasker._scheduled_tasks = {TASK_TYP_FWD: lambda conf, sched=None: self.started.append(conf) or object()}
        return MagicMock(), {'task_typ': TASK_TYP_FWD, 'dest_call': A + '-1'}

    def test_catch_up_holds_by_hand_goes(self):
        from schedule.planner import SKIPPED
        failed(self.book, A, 4)
        task = self.task()
        self.assertEqual(self.tasker._manual_task(task, restart=False), (SKIPPED, 'backoff'))
        self.assertEqual(self.started, [])
        self.tasker._manual_task(task, restart=True)                    # trigger_now: by hand
        self.assertEqual(len(self.started), 1)

    def test_catch_up_without_failures_starts(self):
        self.tasker._manual_task(self.task(), restart=False)
        self.assertEqual(len(self.started), 1)

    def test_reason_has_a_text_in_all_languages(self):
        self.assertIn('backoff', plan_view.REASONS)
        row = STR_TABLE_PLANNER['pl_rs_backoff']
        self.assertEqual(len(row), 11)
        self.assertNotIn(row[1], (row[0],) + tuple(row[2:]))


if __name__ == '__main__':
    unittest.main()
