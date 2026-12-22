"""
LOGS>CORE-6 L1 (R42): the core tasker's _mh_task must not block for seconds.
- the connection history is written by core/conn_hist_worker, not in mh_task
- mh_task handles frames within a time budget, the rest in the next round (never inside a frame)
- a slow round logs one throttled WARNING with its parts
"""
import contextlib
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_util import ax25MHList, ax25Statistics
from cfg.log_helpers import Throttle
from core import conn_hist_worker
from core.conn_hist_worker import ConnHistWorker, start_conn_hist_worker
from tests.log_assert import assert_no_logs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _frame(fm='MD1AAA', to='CQ', vias=()):
    return dict(from_call_str=fm, to_call_str=to, via_calls_str_c_bit=list(vias), ax25_raw=b'x' * 40,
                payload_len=20, ctl_flag='I', rx_time=datetime.now(), axip_add=('', 0), uid=f'{fm}:{to}')


class _UserDB:
    def get_entry(self, call, add_new=True):
        return SimpleNamespace(LOC='', Distance=0.0)

    def set_typ(self, **kwargs):
        pass

    def get_AXIP(self, call):
        return '', 0


class _SlowDB:
    """ conn_hist database whose write holds for `hold` seconds (busy shared DB lock) """
    def __init__(self, hold):
        self.hold, self.rows, self.db = hold, [], object()
        self.started = threading.Event()

    @contextlib.contextmanager
    def transaction(self):
        self.started.set()
        time.sleep(self.hold)
        yield

    def conn_hist_insert(self, ent):
        self.rows.append(ent)

    def conn_hist_delete_all(self):
        self.rows = []


class _MHCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, name, value in ((ax25MHList, 'CFG_mh_data_file', tmp.name + '/mh.popt'),
                                    (ax25MHList, 'USER_DB', _UserDB())):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.mh = ax25Statistics.MH(SimpleNamespace(api=SimpleNamespace(set_dxAlarm=lambda: None)))

    def _feed(self, n, port=0):
        for i in range(n):
            self.mh.mh_input(_frame(f'MD{i % 10}A{i % 500:03d}'), port, tx=False)

    def _pac_total(self):
        return sum(ent.pac_n for port_db in self.mh._MH_db.values() for ent in port_db.values())


class TestBudget(_MHCase):
    def test_rest_stays_for_the_next_round(self):
        self._feed(50)
        self.assertTrue(self.mh.mh_task(budget_s=0.0))      # budget used up: one frame, never none
        self.assertEqual(self._pac_total(), 1)
        self.assertEqual(self.mh._mh_inp_buffer.length, 49)
        rounds = 1
        while self.mh._mh_inp_buffer.length:
            self.mh.mh_task(budget_s=0.0)
            rounds += 1
        self.assertEqual(rounds, 50)
        self.assertEqual(self._pac_total(), 50)             # nothing lost, nothing twice

    def test_default_budget_takes_a_normal_burst_at_once(self):
        self._feed(200)
        self.mh.mh_task()
        self.assertEqual(self.mh._mh_inp_buffer.length, 0)
        self.assertEqual(self._pac_total(), 200)

    def test_round_time_is_bounded(self):
        slow = self.mh.process_frame

        def process(el, digi=''):
            time.sleep(0.01)
            return slow(el, digi)
        self._feed(100)
        with mock.patch.object(self.mh, 'process_frame', process):
            t = time.monotonic()
            self.mh.mh_task(budget_s=0.05)
            took = time.monotonic() - t
        self.assertLess(took, 0.5)                          # without budget: >= 1 s
        self.assertGreater(self.mh._mh_inp_buffer.length, 0)

    def test_lock_released_and_trim_runs(self):
        self._feed(5)
        with mock.patch.object(self.mh, 'mh_trim_task') as trim:
            self.mh.mh_task(budget_s=0.0)
        trim.assert_called_once()
        self.assertTrue(self.mh._lock.acquire(blocking=False))
        self.mh._lock.release()

    def test_locked_mh_skips_round(self):
        self._feed(3)
        self.mh._lock.acquire()
        try:
            self.assertFalse(self.mh.mh_task())
        finally:
            self.mh._lock.release()
        self.assertEqual(self.mh._mh_inp_buffer.length, 3)


class TestConnHistPlace(_MHCase):
    def test_tasker_writes_without_worker(self):
        with mock.patch.object(self.mh, 'conn_hist_task') as task:
            self.mh.mh_task()
        task.assert_called_once()

    def test_tasker_leaves_it_to_the_worker(self):
        self.mh.conn_hist_in_worker = True
        with mock.patch.object(self.mh, 'conn_hist_task') as task, \
                mock.patch.object(self.mh, 'dx_alarm_timeout_task') as dx:
            self._feed(2)
            self.mh.mh_task()
        task.assert_not_called()
        dx.assert_called_once()                             # station alarm tick stays in the tasker

    def test_slow_database_no_longer_blocks_mh_task(self):
        """ the U3 case: a write waits 0.6 s on the DB; before L1 mh_task waited with it """
        db = _SlowDB(hold=0.6)
        self.mh._conn_hist_db = db
        self.mh._conn_hist_pending = [{'time': datetime.now(), 'call': 'MD1AAA'}]
        worker = ConnHistWorker(self.mh, interval=0.01)
        self.assertTrue(worker.start())
        try:
            self.assertTrue(db.started.wait(2.0))
            self._feed(20)
            t = time.monotonic()
            self.mh.mh_task()
            took = time.monotonic() - t
        finally:
            worker.stop(timeout=3.0)
        self.assertLess(took, 0.3)
        self.assertEqual(self._pac_total(), 20)
        self.assertEqual(len(db.rows), 1)
        self.assertFalse(self.mh.conn_hist_in_worker)

    def test_before_l1_the_tasker_waited(self):
        """ measurement 'before': without the worker mh_task carries the whole DB wait """
        db = _SlowDB(hold=0.3)
        self.mh._conn_hist_db = db
        self.mh._conn_hist_pending = [{'time': datetime.now(), 'call': 'MD1AAA'}]
        t = time.monotonic()
        self.mh.mh_task()
        self.assertGreaterEqual(time.monotonic() - t, 0.3)


class TestSlowLog(_MHCase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(ax25Statistics, '_SLOW_THROTTLE', Throttle(interval=900))
        p.start()
        self.addCleanup(p.stop)

    def test_one_line_with_parts(self):
        # the throttle key is the slowest part; with the real clock a loaded host may make another part the slowest in
        # the second round (trim 0.03 s) and so log a second line. A stepping clock for the test thread keeps the
        # cause the same in both rounds (TESTWACHE 22.12., wobbly under load)
        real, me, now = time.monotonic, threading.current_thread(), [1000.0]

        def stepping():
            if threading.current_thread() is not me:
                return real()
            now[0] += 0.01
            return now[0]
        fake_time = mock.Mock(wraps=time, monotonic=stepping)
        with mock.patch.object(ax25Statistics, 'MH_TASK_SLOW_S', 0.0), \
                mock.patch.object(ax25Statistics, 'time', fake_time), \
                self.assertLogs(ax25Statistics.logger, 'WARNING') as cm:
            self._feed(3)
            self.mh.mh_task()
            self._feed(3)
            self.mh.mh_task()                               # same cause: throttled
        lines = [r.getMessage() for r in cm.records if 'MH: task took' in r.getMessage()]
        self.assertEqual(len(lines), 1, lines)
        for part in ('dx_alarm', 'conn_hist', 'frames', 'trim', '3 frames', 'still queued'):
            self.assertIn(part, lines[0])

    def test_quiet_when_fast(self):
        with assert_no_logs(self, ax25Statistics.logger, 'WARNING'):
            self._feed(3)
            self.mh.mh_task()

    def test_empty_buffer_slow_conn_hist_named(self):
        with mock.patch.object(ax25Statistics, 'MH_TASK_SLOW_S', 0.05), \
                mock.patch.object(self.mh, 'conn_hist_task', lambda: time.sleep(0.08)), \
                self.assertLogs(ax25Statistics.logger, 'WARNING') as cm:
            self.assertFalse(self.mh.mh_task())
        self.assertIn('mostly conn_hist', cm.output[-1])


class TestFlood(_MHCase):
    """ SECURITY>CORE-9 M1: a frame flood must not grow the queue without bound """

    def setUp(self):
        super().setUp()
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def test_queue_is_bounded_oldest_go(self):
        q = ax25Statistics.FrameQueue(maxlen=5)
        for i in range(12):
            q.buffer_write(i)
        self.assertEqual(q.length, 5)
        self.assertEqual(q.take_dropped(), 7)
        self.assertEqual(q.take_dropped(), 0)
        self.assertEqual([q.buffer_read for _ in range(6)], [7, 8, 9, 10, 11, None])
        self.assertTrue(q.is_empty)

    def test_flood_bounded_and_logged(self):
        with mock.patch.object(self.mh, '_mh_inp_buffer', ax25Statistics.FrameQueue(maxlen=300)), \
                mock.patch.object(ax25Statistics, 'MH_BACKLOG_WARN', 100), \
                mock.patch.object(ax25Statistics, 'MH_INP_MAX', 300):
            self._feed(1000)
            self.assertEqual(self.mh._mh_inp_buffer.length, 300)
            with self.assertLogs(ax25Statistics.logger, 'WARNING') as cm:
                self.mh.mh_task(budget_s=0.0)
                self._feed(50)
                self.mh.mh_task(budget_s=0.0)                  # throttled: no second line
        lines = [m for m in cm.output if 'frames waiting' in m]
        self.assertEqual(len(lines), 1, cm.output)
        self.assertIn('MH: 300 frames waiting, 700 oldest dropped (limit 300', lines[0])

    def test_backlog_gets_the_bigger_budget(self):
        seen = []
        real = self.mh._mh_frames

        def frames(clock, deadline):
            seen.append(deadline - clock())
            return real(clock, deadline)
        with mock.patch.object(ax25Statistics, 'MH_BACKLOG_WARN', 10), \
                mock.patch.object(self.mh, '_mh_frames', frames), \
                mock.patch.object(ax25Statistics.logger, 'warning'):
            self._feed(5)
            self.mh.mh_task()
            self._feed(20)
            self.mh.mh_task()
        self.assertLess(seen[0], 0.11)
        self.assertGreater(seen[1], 0.3)

    def test_no_line_without_backlog(self):
        with assert_no_logs(self, ax25Statistics.logger, 'WARNING'):
            self._feed(10)
            self.mh.mh_task()


class TestWorker(unittest.TestCase):
    def test_runs_and_stops(self):
        calls = []
        mh = SimpleNamespace(conn_hist_task=lambda: calls.append(1), conn_hist_in_worker=False)
        worker = ConnHistWorker(mh, interval=0.01)
        self.assertTrue(worker.start())
        self.assertTrue(mh.conn_hist_in_worker)
        self.assertFalse(worker.start())                    # once
        deadline = time.monotonic() + 2
        while len(calls) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        worker.stop()
        self.assertGreaterEqual(len(calls), 3)
        self.assertFalse(worker.running)
        self.assertFalse(mh.conn_hist_in_worker)            # the tasker / save_conn_hist write again
        n = len(calls)
        time.sleep(0.05)
        self.assertEqual(len(calls), n)

    def test_error_logged_and_goes_on(self):
        calls = []

        def task():
            calls.append(1)
            raise RuntimeError('db gone')
        mh = SimpleNamespace(conn_hist_task=task, conn_hist_in_worker=False)
        worker = ConnHistWorker(mh, interval=0.01)
        with self.assertLogs(conn_hist_worker.logger, 'ERROR'):
            worker.start()
            deadline = time.monotonic() + 2
            while len(calls) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            worker.stop()
        self.assertGreaterEqual(len(calls), 2)

    def test_unexpected_end_gives_writing_back(self):
        """ SECURITY>CORE-9 S1: a thread killed by a BaseException does not leave nobody writing """
        def task():
            raise SystemExit('gone')
        mh = SimpleNamespace(conn_hist_task=task, conn_hist_in_worker=False)
        worker = ConnHistWorker(mh, interval=0.01)
        with self.assertLogs(conn_hist_worker.logger, 'ERROR') as cm:
            worker.start()
            deadline = time.monotonic() + 2
            while worker.running and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertFalse(mh.conn_hist_in_worker)
        self.assertIn('ended unexpectedly', cm.output[-1])
        worker.stop()

    def test_old_or_missing_mh(self):
        self.assertIsNone(start_conn_hist_worker(None))
        self.assertIsNone(start_conn_hist_worker(SimpleNamespace()))

    def test_stop_without_start(self):
        mh = SimpleNamespace(conn_hist_task=lambda: None)
        ConnHistWorker(mh).stop()


class TestWiring(unittest.TestCase):
    def test_popt_core_starts_and_stops_before_saving(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn('self._conn_hist_worker = start_conn_hist_worker(self._mh)', src)
        close = src[src.index('def close_popt'):]
        stop = close.index('self._conn_hist_worker.stop')         # guarded steps since the storage bug hunt
        self.assertLess(stop, close.index("step('save', self.save_popt_data)"))
        self.assertLess(close.index('self._core_tasker.stop'), stop)


if __name__ == '__main__':
    unittest.main()
