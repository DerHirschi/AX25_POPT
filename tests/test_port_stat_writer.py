"""Port statistic minute rows go to the database in their own thread (KOORDINATION>STATISTIK-42, U3 r42:
the insert of all ports' rows at the first frame of each minute held the core tasker 0.35-1.5 s)."""
import threading
import time
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25PortStatistic
from ax25.ax25_util.ax25PortStatistic import PortStatistic

from log_assert import assert_no_logs

SLOW_S = 0.3


class SlowDB:
    def __init__(self, fail=False):
        self.rows = []
        self.threads = set()
        self.fail = fail
        self.deleted = 0

    def PortStat_insert_data(self, row):
        time.sleep(SLOW_S)
        self.threads.add(threading.current_thread().name)
        if self.fail:
            raise RuntimeError('database locked')
        self.rows.append(dict(row))

    def PortStat_delete_data(self):
        self.deleted += 1
        self.rows.clear()


def _frame(raw_len=20):
    return {'ax25_raw': b'x' * raw_len, 'ctl_flag': 'UI', 'payload_len': 5}


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class TestPortStatWriter(unittest.TestCase):

    def setUp(self):
        self.db = SlowDB()
        self.stat = PortStatistic()
        self.stat.set_DB(self.db)
        for port_id in range(4):
            self.stat.add_frame(port_id, _frame())

    def tearDown(self):
        self.assertTrue(self.stat.stop_writer())

    def new_minute(self):
        self.stat._stat_minute -= timedelta(minutes=1)

    def test_minute_change_does_not_wait_for_the_database(self):
        self.new_minute()
        t0 = time.monotonic()
        self.stat.add_frame(0, _frame())            # first frame of the new minute: 4 rows to write
        took = time.monotonic() - t0
        self.assertLess(took, SLOW_S / 3, f'add_frame took {took:.3f} s')
        self.assertTrue(_wait(lambda: len(self.db.rows) == 4))
        self.assertEqual(sorted(r['port_id'] for r in self.db.rows), [0, 1, 2, 3])
        self.assertEqual(self.db.threads, {'PortStat-Writer'})
        self.assertEqual(self.stat.pending_rows(), 0)

    def test_save_writes_everything_before_it_returns(self):
        self.new_minute()
        self.stat.add_frame(0, _frame())
        self.stat.save()                            # autosave / program end: queue + running minute
        self.assertEqual(self.stat.pending_rows(), 0)
        self.assertEqual(len(self.db.rows), 5)      # 4 rows of the old minute + port 0 of the running one
        self.assertEqual(sum(r['N_pack'] for r in self.db.rows), 5)

    def test_reset_drops_the_queue(self):
        self.new_minute()
        self.stat.add_frame(0, _frame())
        self.stat.reset()
        self.stat.flush_pending()
        self.assertEqual((self.db.deleted, self.stat.pending_rows()), (1, 0))
        self.assertEqual(self.db.rows, [])

    def test_database_error_is_logged_and_the_writer_lives_on(self):
        self.db.fail = True
        self.new_minute()
        with self.assertLogs('PoPT', 'ERROR'):
            self.stat.add_frame(0, _frame())
            self.assertTrue(_wait(lambda: self.stat.pending_rows() == 0 and len(self.db.threads) == 1))
            time.sleep(SLOW_S * 4 + 0.2)            # all four rows tried
        self.db.fail = False
        self.new_minute()
        self.stat.add_frame(2, _frame())
        self.assertTrue(_wait(lambda: len(self.db.rows) == 1))

    def test_without_database_nothing_queued(self):
        stat = PortStatistic()
        stat.add_frame(0, _frame())
        stat._stat_minute -= timedelta(minutes=1)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            stat.add_frame(0, _frame())
            stat.save()
        self.assertEqual(stat.pending_rows(), 0)


def _writers():
    return [t for t in threading.enumerate() if t.name == 'PortStat-Writer' and t.is_alive()]


class TestWriterEndsWhenIdle(unittest.TestCase):
    """ DEV-Core CORE-11: no writer thread per PortStatistic for ever """

    def setUp(self):
        patcher = patch.object(ax25PortStatistic, 'WRITER_IDLE_S', 0.1)
        patcher.start()
        self.addCleanup(patcher.stop)

    def wait_gone(self, stat, timeout=3.0):
        end = time.monotonic() + timeout
        while stat._writer is not None and time.monotonic() < end:
            time.sleep(0.02)
        return stat._writer is None

    def test_writer_ends_and_restarts(self):
        stat = PortStatistic()
        db = SlowDB()
        stat.set_DB(db)
        stat.add_frame(0, _frame())
        stat._stat_minute -= timedelta(minutes=1)
        stat.add_frame(0, _frame())                      # minute change: row queued, writer started
        self.assertIsNotNone(stat._writer)
        self.assertTrue(self.wait_gone(stat))
        self.assertEqual(stat.pending_rows(), 0)
        self.assertEqual(len(db.rows), 1)
        stat._stat_minute -= timedelta(minutes=1)
        stat.add_frame(0, _frame())                      # next minute: a new writer
        self.assertTrue(self.wait_gone(stat))
        self.assertEqual(len(db.rows), 2)

    def test_stop_writer(self):
        stat = PortStatistic()
        stat.set_DB(SlowDB())
        stat._kick_writer()
        self.assertTrue(stat.stop_writer())
        self.assertIsNone(stat._writer)

    def test_tick_only_when_heartbeat_due(self):
        stat = PortStatistic()
        with patch.object(stat, '_kick_writer') as kick:
            stat.tick()                                  # no DB
            stat._db = SimpleNamespace(stat_uptime_start=lambda: 1)
            stat._uptime_next = time.monotonic() + 60
            stat.tick()                                  # not due
            self.assertEqual(kick.call_count, 0)
            stat._uptime_next = 0.0
            stat.tick()
            self.assertEqual(kick.call_count, 1)

    def test_zz_no_writer_left(self):
        # guard: the tests of this module leave no writer thread behind (TK-GC1 pattern)
        end = time.monotonic() + 3.0
        while _writers() and time.monotonic() < end:
            time.sleep(0.05)
        self.assertEqual(_writers(), [])


if __name__ == '__main__':
    unittest.main()
