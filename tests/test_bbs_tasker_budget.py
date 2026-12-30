"""R48 (KOORDINATION>BBS-73): BBS.tasker / main_cron took up to 2.6 s of the core tasker (U3 long run, live start).
- the forward check of incoming mails routes them in turns of TASK_BUDGET_S (the DB hands all over at once and
  marks them), the rest waits in memory, the task queues itself again; at the end of the split check the queue
  build and the call follow at once; at close the rest is routed (or logged with its IDs);
- main_cron stops after TASK_BUDGET_S and goes on with the next step in the next call, none skipped;
- a step slower than STEP_SLOW_S is logged with its name.
Bare BBS (object.__new__), fake clock; invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS
from tests.log_assert import assert_no_logs


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def box(rows=()):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._db = mock.Mock()
    b._db.bbs_get_msg_fwd_check.side_effect = [list(rows), []]
    b._tasker_q_prio, b._tasker_q = [], []
    b.done = []
    return b


class TestForwardCheckInTurns(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        p = mock.patch.object(bbs_main.time, 'monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)

    def route(self, b, cost):
        def one(raw, _tag):
            self.clock.now += cost
            b.done.append(raw[0])
        b._fwd_check_one = one

    def test_split_by_budget_none_lost_in_order(self):
        b = box([(i,) for i in range(40)])
        self.route(b, 0.05)                             # 40 mails x 0.05 s = 2 s in one go before
        turns = 0
        while True:
            self.clock.now += 10
            start = self.clock.now
            b._in_msg_fwd_check_task()
            turns += 1
            self.assertLessEqual(self.clock.now - start, BBS.TASK_BUDGET_S + 0.05 + 1e-9)
            if '_in_msg_fwd_check' not in b._tasker_q_prio:
                break
            b._tasker_q_prio.remove('_in_msg_fwd_check')
        self.assertEqual(b.done, list(range(40)))
        self.assertGreater(turns, 5)
        b._db.bbs_get_msg_fwd_check.assert_called_once()              # no new fetch while a backlog waits
        for task in ('_build_new_fwd_Q', '_check_new_port_tasks', '_exec_fwdQ'):
            self.assertIn(task, b._tasker_q_prio)                     # the call follows at once

    def test_fast_mails_in_one_turn(self):
        b = box([(i,) for i in range(10)])
        self.route(b, 0.001)
        b._in_msg_fwd_check_task()
        self.assertEqual(b.done, list(range(10)))
        self.assertEqual(b._tasker_q_prio, [])                        # as before: _check_msg2fwd queues the rest

    def test_one_broken_mail_does_not_drop_the_rest(self):
        b = box([(1,), (2,), (3,)])

        def one(raw, _tag):
            if raw[0] == 2:
                raise ValueError('bad header')
            b.done.append(raw[0])
        b._fwd_check_one = one
        with self.assertLogs('PoPT', 'ERROR'):
            b._in_msg_fwd_check_task()
        self.assertEqual(b.done, [1, 3])

    def test_close_routes_the_rest(self):
        b = box([(i,) for i in range(20)])
        self.route(b, 0.05)
        b._in_msg_fwd_check_task()
        self.assertTrue(b._fwd_check_backlog)
        self.assertEqual(b._finish_fwd_check_backlog(), 0)
        self.assertEqual(b.done, list(range(20)))

    def test_close_logs_what_is_left(self):
        b = box([(i,) for i in range(200)])
        self.route(b, 0.05)
        b._in_msg_fwd_check_task()
        with self.assertLogs('PoPT', 'ERROR') as logs:
            left = b._finish_fwd_check_backlog()
        self.assertGreater(left, 0)
        self.assertIn('not routed for forward', ''.join(logs.output))


class TestMainCronBudget(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        p = mock.patch.object(bbs_main.time, 'monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)

    def test_steps_spread_over_calls_none_skipped(self):
        b = box()
        ran = []

        def step(name, cost):
            def fnc():
                self.clock.now += cost
                ran.append(name)
            return name, fnc
        steps = tuple(step(f's{i}', 0.2) for i in range(9))
        b._main_cron_steps = lambda: steps
        b._pms_cfg_hasChanged = False
        b._60sec_task = mock.Mock()
        for _ in range(5):
            start = self.clock.now
            b.main_cron()
            self.assertLessEqual(self.clock.now - start, BBS.TASK_BUDGET_S + 0.2 + 1e-9)
        self.assertEqual(ran[:9], [f's{i}' for i in range(9)])
        self.assertEqual(b._60sec_task.call_count, 1)                # after the full round only

    def test_fast_steps_one_call(self):
        b = box()
        ran = []
        b._main_cron_steps = lambda: tuple((f's{i}', lambda i=i: ran.append(i)) for i in range(9))
        b._pms_cfg_hasChanged = False
        b._60sec_task = mock.Mock()
        b.main_cron()
        self.assertEqual(ran, list(range(9)))
        b._60sec_task.assert_called_once()

    def test_real_step_list(self):
        b = box()
        names = [name for name, _ in BBS._main_cron_steps(b)]
        self.assertEqual(names, ['prune_dead_fwd', 'web_pn', 'sys_pn', 'l4_hint', 'mail_beacon', 'mail_beacon_rx',
                                 'passive_fwd', 'service_mail', 'wp_out', 'netx_send', 'netx_auto', 'fwd_reach', 'themes',
                                 'net_data', 'status_reader', 'user_msg', 'self_loop', 'partner_events',
                                 'fwd_reroute_prune', 'wp_ask', 'noroute'])


class TestSlowStepLogged(unittest.TestCase):
    def test_slow_step_named(self):
        clock = Clock()
        b = box()

        def slow():
            clock.now += 1.5
        with mock.patch.object(bbs_main.time, 'monotonic', clock), self.assertLogs('PoPT', 'WARNING') as logs:
            b._step('build_q_test', slow)
        self.assertIn('build_q_test took 1.50 s', ''.join(logs.output))

    def test_fast_step_quiet(self):
        b = box()
        with assert_no_logs(self, 'PoPT', level=logging.WARNING):
            b._step('quick', lambda: None)


if __name__ == '__main__':
    unittest.main()
