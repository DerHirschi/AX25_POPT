"""Port statistic minute rows go to the database in their own thread (KOORDINATION>STATISTIK-42, U3 r42:
the insert of all ports' rows at the first frame of each minute held the core tasker 0.35-1.5 s)."""
import threading
import time
import unittest
from datetime import timedelta

import cli  # noqa: F401  (import order: avoids circular imports)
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


if __name__ == '__main__':
    unittest.main()
