"""R63 b (live log 2.127.71): a forward partner out of reach for hours - every scheduled try (5 min) wrote three
ERROR lines. Now one line per try, WARNING until the ERROR_AFTER-th failure in a row, the tries come further
apart (bbs/bbs_fwd_backoff.py), a start by hand always goes, a forward that comes off resets. MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_fwd_backoff as bo
from schedule.tasks import AutoConnTask as act
from tests.test_bbs_autoconn_script_fail_r49 import _light_init, make_task


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestBook(unittest.TestCase):
    def test_waits_grow_and_stop_at_max(self):
        self.assertEqual([bo.FwdBackoff.wait_s(k) for k in range(1, 8)],
                         [0, 600, 1200, 2400, 3600, 3600, 3600])

    def test_may_start_and_ok(self):
        clock = Clock()
        book = bo.FwdBackoff(clock)
        self.assertEqual(book.failed('md2bbs'), (1, 0.0, False))
        self.assertTrue(book.may_start('MD2BBS'))
        self.assertEqual(book.failed('MD2BBS'), (2, 600.0, False))
        self.assertFalse(book.may_start('MD2BBS'))
        self.assertTrue(book.may_start('MD3BBS'))
        clock.t += 600
        self.assertTrue(book.may_start('MD2BBS'))
        self.assertEqual(book.failed('MD2BBS')[2], True)                   # 3rd in a row: ERROR
        book.ok('MD2BBS')
        self.assertEqual((book.fails('MD2BBS'), book.may_start('MD2BBS')), (0, True))

    def test_bounded(self):
        book = bo.FwdBackoff()
        for i in range(bo.KEYS_MAX + 10):
            book.failed(f'MD{i}X')
        self.assertEqual(len(book._book), bo.KEYS_MAX)


class TestTaskLog(unittest.TestCase):
    def setUp(self):
        self.book = bo.FwdBackoff(Clock())
        for target, name, new in ((bo, 'BACKOFF', self.book), (act, 'logger', MagicMock()),
                                  (act.NoneCLI, '__init__', _light_init),
                                  (act.NoneCLI, 'cli_exec', lambda cli_self, inp=b'': None)):
            p = patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.log = MagicMock()
        p = patch.object(act, 'BBS_LOG', self.log)
        p.start()
        self.addCleanup(p.stop)

    def fail_once(self):
        task, conn, _bbs = make_task()
        task._conn_script_to = 0
        task.crone()
        self.assertEqual(conn.disco, 1)

    def test_one_warning_per_try_error_from_the_third(self):
        self.fail_once()
        self.assertEqual((self.log.warning.call_count, self.log.error.call_count), (1, 0))
        self.assertIn('failure 1 in a row', self.log.warning.call_args[0][0])
        self.fail_once()
        self.assertIn('next try not before 10 min', self.log.warning.call_args[0][0])
        self.fail_once()
        self.assertEqual((self.log.warning.call_count, self.log.error.call_count), (2, 1))
        self.assertIn('failure 3 in a row', self.log.error.call_args[0][0])

    def test_forward_start_resets(self):
        self.fail_once()
        self.fail_once()
        task, conn, _bbs = make_task()
        conn.cli.cli_exec(b'*** connected to MD2BBS\r')
        conn.to_call_str = 'MD2BBS'
        conn.bbsFwd_init = MagicMock(return_value=True)
        conn.rx_buf_rawData = b''
        conn.bbs_connection = MagicMock()
        task.crone()
        task.crone()
        self.assertEqual(self.book.fails('MD2BBS'), 0)


class TestScheduler(unittest.TestCase):
    def _tasker(self):
        from schedule.popt_sched_tasker import PoPTSchedule_Tasker
        tasker = PoPTSchedule_Tasker.__new__(PoPTSchedule_Tasker)
        tasker.auto_connections = {}
        tasker._port_handler = MagicMock()
        return tasker

    def test_planned_slot_skipped_by_hand_goes(self):
        book = bo.FwdBackoff(Clock())
        book.failed('MD2BBS')
        book.failed('MD2BBS')
        sched = MagicMock()
        sched.is_schedule.return_value = True
        tasker = self._tasker()
        with patch.object(bo, 'BACKOFF', book), \
                patch('schedule.popt_sched_tasker.AutoConnTask') as task_cls:
            task_cls.return_value.state_id, task_cls.return_value.e = 1, False
            conf = {'dest_call': 'MD2BBS-2'}
            self.assertIsNone(tasker._start_AutoConnTask(conf, sched))
            task_cls.assert_not_called()
            self.assertIsNotNone(tasker._start_AutoConnTask(conf))             # by hand
            tasker.auto_connections.clear()
            book.ok('MD2BBS')
            self.assertIsNotNone(tasker._start_AutoConnTask(conf, sched))


if __name__ == '__main__':
    unittest.main()
