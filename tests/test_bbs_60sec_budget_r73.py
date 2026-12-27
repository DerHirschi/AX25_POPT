"""R73 (DEV-BBS), KOORDINATION F6: overload of the core tasker, measured live (main_cron up to 1.67 s, speed store
1.66 s, status counts 0.89 s). main_cron runs every 2 s in the core tasker - the thread of the AX.25 timers; there
is no BBS worker thread. Its 60 s task ran its seven steps after TASK_BUDGET_S, one after the other, and the speed
store wrote its file with fsync in that thread.
- (c) the end of a round (reinit, 60 s task) is a step under the same budget, also when every round is over it;
- (a) the 60 s task only queues its seven steps; the BBS task queue runs one per tasker() call, in a fixed order;
  the plain queue gets its turn even while the prio queue fills itself again;
- (b) the speed store: the snapshot in the core tasker, the file in a daemon thread (through add_thread); close()
  waits for it and writes the rest: nothing is lost; a failed write is tried again.
Bare BBS (object.__new__), fake clock; invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order)
import logging
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from bbs import bbs_main
from bbs import bbs_speed_store as store
from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from cfg import log_helpers
from cfg.logger_config import logger, BBS_LOG
from tests.log_assert import assert_no_logs

NOW = 1_800_000_000.0
PLAIN = ('_mail_import_task', '_check_msg2fwd', '_status_counts_task', '_pn_balance_schedule',
         '_bl_group_warn_schedule', '_sysop_gate_flush', '_speed_store_flush')


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def box():
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._tasker_q_prio, b._tasker_q = [], []
    b._pms_cfg_hasChanged = False
    b.calls = []
    return b


def measured(st, call, bps, n=3, t0=NOW - 3600):
    for i in range(n):
        start = t0 + i * 100
        st.session_end(call, start, now=start + 30, rx=bps * 30, tx=0)


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        p = mock.patch.object(bbs_main.time, 'monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)
        log_helpers._THROTTLE.reset()
        self.box = box()

    def step(self, name, cost=0.0):
        def fnc(*_a):
            self.box.calls.append(name)
            self.clock.now += cost
        return fnc


class TestCronBudget(Base):
    def cron(self, cost, end_cost):
        b = self.box
        steps = tuple((f's{i}', self.step(f's{i}', cost)) for i in range(11))
        b._main_cron_steps = lambda: steps
        b._60sec_task = self.step('end', end_cost)

    def test_each_call_within_the_budget_and_the_end_is_a_step(self):
        self.cron(0.1, 0.1)
        per_call = []
        for _ in range(8):
            start, before = self.clock.now, len(self.box.calls)
            with assert_no_logs(self, logger, logging.WARNING):
                self.box.main_cron()
            per_call.append(len(self.box.calls) - before)
            self.assertLess(self.clock.now - start, BBS.TASK_BUDGET_S + 0.1 + 1e-9)
        self.assertEqual(max(per_call), 3)                           # 0.25 s budget, 0.1 s a step
        self.assertEqual(self.box.calls[:12], [f's{i}' for i in range(11)] + ['end'])

    def test_the_end_of_a_round_gets_its_turn_when_every_step_is_over_the_budget(self):
        """ before: the round end ran right after the last step, out of the budget """
        self.cron(0.3, 0.0)
        for _ in range(12):
            self.box.main_cron()
            self.assertLessEqual(len(self.box.calls), 12)
        self.assertEqual(self.box.calls[-1], 'end')
        self.assertEqual(self.box.calls.count('end'), 1)
        for _ in range(12):
            self.box.main_cron()
        self.assertEqual(self.box.calls.count('end'), 2)

    def test_reinit_then_the_60s_task(self):
        self.cron(0.0, 0.0)
        self.box._pms_cfg_hasChanged = True
        self.box._reinit = self.step('reinit')
        self.box.main_cron()
        self.assertEqual(self.box.calls[-2:], ['reinit', 'end'])


class TestSixtySecondSteps(Base):
    def setUp(self):
        super().setUp()
        for name in PLAIN:
            setattr(self.box, name, self.step(name, 0.2))
        self.box._var_task_60sec = 0

    def test_the_60s_task_only_queues(self):
        start = self.clock.now
        self.box._60sec_task()
        self.assertEqual(self.box.calls, [])
        self.assertEqual(self.clock.now, start)
        self.assertEqual(self.box._tasker_q, list(BBS.MIN_STEPS))
        self.box._60sec_task()                                      # not due again
        self.assertEqual(len(self.box._tasker_q), len(BBS.MIN_STEPS))

    def test_one_step_per_call_in_order(self):
        self.box._60sec_task()
        for n in range(1, len(PLAIN) + 1):
            self.assertTrue(self.box._tasker_queue())
            self.assertEqual(self.box.calls, list(PLAIN[:n]))
        self.assertFalse(self.box._tasker_queue())

    def test_none_starves_behind_a_prio_queue_that_fills_itself(self):
        b = self.box
        prio_runs = []

        def again():
            prio_runs.append(1)
            b._add_tasker_q('_in_msg_fwd_check')                    # the forward check with a backlog
        b._in_msg_fwd_check_task = again
        b._add_tasker_q('_in_msg_fwd_check')
        b._60sec_task()
        rounds = len(PLAIN) * (BBS.PRIO_STREAK_MAX + 1)
        for _ in range(rounds):
            b._tasker_queue()
        self.assertEqual(b.calls, list(PLAIN))
        self.assertEqual(len(prio_runs), rounds - len(PLAIN))       # the prio queue keeps its share

    def test_a_failing_step_does_not_stop_the_next(self):
        def broken():
            raise RuntimeError('db gone')
        self.box._status_counts_task = broken
        self.box._60sec_task()
        with self.assertLogs(logger, logging.ERROR):
            while self.box._tasker_queue():
                pass
        self.assertEqual(self.box.calls, [n for n in PLAIN if n != '_status_counts_task'])

    def test_a_slow_step_is_logged_once(self):
        self.box._sysop_gate_flush = self.step('_sysop_gate_flush', 0.5)
        slow = []
        for _ in range(2):
            self.box._var_task_60sec = 0
            self.box._60sec_task()
            with self.assertLogs(logger, logging.WARNING) as got:
                while self.box._tasker_queue():
                    pass
                logger.warning('round end')
            slow.append([line for line in got.output if ' took ' in line])
        self.assertEqual(len(slow[0]), 1, slow)
        self.assertIn('_sysop_gate took 0.50 s', slow[0][0])
        self.assertEqual(slow[1], [], 'throttled per step')


class TestSpeedStoreWriter(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_speed_r73_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.dir)
        p.start()
        self.addCleanup(p.stop)
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._status = BBSStatus()
        b._speed_store_on = True
        b._speed_saved = 0
        self.threads = []
        b._port_handler = mock.Mock(add_thread=lambda th: (self.threads.append(th), th.start()))
        self.box = b

    def test_written_in_a_daemon_thread_not_in_the_core_tasker(self):
        gate, entered = threading.Event(), threading.Event()
        real = store.save

        def slow_disk(folder, data):
            entered.set()
            gate.wait(5)
            return real(folder, data)
        measured(self.box._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', slow_disk):
            with assert_no_logs(self, logger, logging.WARNING):
                self.assertTrue(self.box._speed_store_flush())     # returns while the disk still waits
            self.assertTrue(entered.wait(5))
            th, = self.threads
            self.assertTrue(th.daemon and th.is_alive())
            self.assertEqual(th.name, BBS.SPEED_WRITER)
            self.assertIsNot(th, threading.current_thread())
            self.box._speed_saved = 0
            self.assertFalse(self.box._speed_store_flush())        # still writing: not a second writer
            gate.set()
            th.join(5)
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS'])

    def test_close_waits_and_writes_the_rest(self):
        gate = threading.Event()
        real = store.save
        measured(self.box._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', lambda f, d: gate.wait(5) and real(f, d)):
            self.assertTrue(self.box._speed_store_flush())
            measured(self.box._status, 'MD3BBS', 600)               # measured while the writer waits
            threading.Timer(0.2, gate.set).start()
            self.assertTrue(self.box._speed_store_flush(True))     # the stop: join, then the rest at once
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS', 'MD3BBS'])
        self.assertEqual(len(self.threads), 1)

    def test_close_without_changes_after_the_writer(self):
        measured(self.box._status, 'MD2BBS', 400)
        self.assertTrue(self.box._speed_store_flush())
        self.assertFalse(self.box._speed_store_flush(True))        # joined; nothing new to write
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS'])

    def test_failed_write_is_tried_again(self):
        measured(self.box._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', return_value=False):
            self.assertTrue(self.box._speed_store_flush())
            self.threads[0].join(5)
        self.box._speed_saved = 0
        self.assertTrue(self.box._speed_store_flush())
        self.threads[1].join(5)
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS'])

    def test_without_add_thread_a_plain_thread(self):
        del self.box._port_handler
        measured(self.box._status, 'MD2BBS', 400)
        self.assertTrue(self.box._speed_store_flush())
        self.box._speed_writer.join(5)
        self.assertTrue(os.path.exists(os.path.join(self.dir, store.FILE_NAME)))



class TestSpeedStoreRestart(unittest.TestCase):
    """ KOORDINATION F6 SOLL (from DEV-Core's reading): (1) a writer that add_thread does not start loses no
        snapshot; (2) an outdated snapshot never overwrites a newer one (writer of an old instance, close()) """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_speed_r73b_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch('cfg.constant.CFG_bbs_data_path', self.dir)
        p.start()
        self.addCleanup(p.stop)
        log_helpers._THROTTLE.reset()

    def bbs(self, add_thread=None):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._status = BBSStatus()
        b._speed_store_on = True
        b._speed_saved = 0
        if add_thread is not None:
            b._port_handler = mock.Mock(add_thread=add_thread)
        return b

    def test_writer_not_started_keeps_the_snapshot(self):
        """ the thread manager refuses a second live thread of the same name; popt_core.add_thread drops that """
        from core.thread_manager import ThreadManager
        with self.assertLogs(logger, logging.INFO):
            tm = ThreadManager(None)
        hold = threading.Event()
        self.addCleanup(hold.set)
        old = threading.Thread(target=hold.wait, args=(5,), name=BBS.SPEED_WRITER, daemon=True)
        tm.add_thread(old)                                           # the old instance's writer, still running
        b = self.bbs(add_thread=lambda th: None if tm.add_thread(th) else None)
        measured(b._status, 'MD2BBS', 400)
        with self.assertLogs(BBS_LOG, logging.WARNING) as got:
            self.assertFalse(b._speed_store_flush())
        self.assertIn('written at the next turn', ''.join(got.output))
        self.assertIsNotNone(b._status.export_speeds(only_changed=True), 'the snapshot is not lost')

    def test_late_writer_of_an_old_instance_does_not_overwrite(self):
        later = []
        old = self.bbs(add_thread=lambda th: later.append(th))      # starts later (busy machine)
        measured(old._status, 'MD2BBS', 400)
        old._speed_store_flush()
        th, = later
        new = self.bbs()
        measured(new._status, 'MD2BBS', 400)
        measured(new._status, 'MD3BBS', 600)
        self.assertTrue(new._speed_store_flush(True))               # the newer snapshot, written first
        th.start()
        th.join(5)
        self.assertEqual(sorted(store.load(self.dir)), ['MD2BBS', 'MD3BBS'])

    def slow_first(self, gate, entered, write=True):
        """ store.save: the first caller (the old writer) hangs until gate; any later one writes at once """
        real, first = store.save, []

        def save(folder, data):
            if not first:
                first.append(1)
                entered.set()
                gate.wait(5)
                return real(folder, data) if write else True
            return real(folder, data)
        return save

    def test_close_waits_for_the_lock_of_a_slow_writer(self):
        gate, entered = threading.Event(), threading.Event()
        old = self.bbs(add_thread=lambda th: th.start())
        measured(old._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', self.slow_first(gate, entered)):
            old._speed_store_flush()
            self.assertTrue(entered.wait(5))                       # the old writer is in the middle of its write
            new = self.bbs()
            measured(new._status, 'MD3BBS', 600)
            threading.Timer(0.2, gate.set).start()
            self.assertTrue(new._speed_store_flush(True))           # after the old write, not before it
            old._speed_writer.join(5)
        self.assertEqual(sorted(store.load(self.dir)), ['MD3BBS'])

    def test_close_gives_up_on_a_hanging_disk_and_keeps_the_data(self):
        gate, entered = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        old = self.bbs(add_thread=lambda th: th.start())
        measured(old._status, 'MD2BBS', 400)
        with mock.patch.object(store, 'save', self.slow_first(gate, entered, write=False)), \
                mock.patch.object(BBS, 'SPEED_JOIN_S', 0.1):
            old._speed_store_flush()
            self.assertTrue(entered.wait(5))
            new = self.bbs()
            measured(new._status, 'MD3BBS', 600)
            with self.assertLogs(BBS_LOG, logging.ERROR):
                self.assertFalse(new._speed_store_flush(True))
            gate.set()
            old._speed_writer.join(5)
        self.assertIsNotNone(new._status.export_speeds(only_changed=True), 'kept for the next try')

if __name__ == '__main__':
    unittest.main()
