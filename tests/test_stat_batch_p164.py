import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 164 S3 (KOORDINATION>CORE-233/234): core/stat_batch.py - port statistics with the run time row and
peer_params in ONE transaction per flush, the connection history right before it with its own; every
cfg/sd_mode.effective('stat_flush_s') (60 s normal, 600 s SD). While the batch runs the old writers only collect.
M2: the WAL checkpointer's quiet time from the SD mode (600 s) or IDLE_S.
Counter-check: StatBatch.flush without db.transaction() - test_ten_minutes_of_five_ports_one_commit is red (50). """
import copy
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from cfg import sd_mode
from core import stat_batch
from core.stat_batch import StatBatch
from tests.log_assert import assert_no_logs


class FakeDB:
    """ transaction() as sql_db.db_base: nested blocks join, one commit at the end of the outer one """
    def __init__(self):
        self.depth = 0
        self.commits = 0
        self.calls = []

    class _Tx:
        def __init__(self, db):
            self.db = db

        def __enter__(self):
            self.db.depth += 1

        def __exit__(self, *exc):
            self.db.depth -= 1
            if not self.db.depth:
                self.db.commits += 1
            return False

    def transaction(self):
        return self._Tx(self)


class _SdState(unittest.TestCase):
    def setUp(self):
        saved = copy.deepcopy(sd_mode._state)
        self.addCleanup(lambda: sd_mode._state.update(saved))


class Batch(_SdState):
    def test_own_first_then_one_transaction(self):
        db = FakeDB()
        b = StatBatch(lambda: db, interval=60)
        b.register('hist', lambda: db.calls.append(('hist', db.depth)) or 2, own_tx=True)
        b.register('port', lambda: db.calls.append(('port', db.depth)) or 3)
        b.register('peer', lambda: db.calls.append(('peer', db.depth)) or 1)
        self.assertEqual(b.flush(), 6)
        self.assertEqual(db.calls, [('hist', 0), ('port', 1), ('peer', 1)])
        self.assertEqual(db.commits, 1)
        self.assertEqual(b.sources(), ('hist', 'port', 'peer'))

    def test_a_failing_source_stops_nobody(self):
        db = FakeDB()
        b = StatBatch(lambda: db, interval=60)
        b.register('bad', mock.Mock(side_effect=RuntimeError('x')))
        b.register('good', lambda: 4)
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(b.flush(), 4)
        self.assertEqual(db.commits, 1)

    def test_no_database_no_transaction(self):
        b = StatBatch(lambda: None, interval=60)
        inner = mock.Mock(return_value=1)
        b.register('port', inner)
        b.register('hist', lambda: 2, own_tx=True)
        self.assertEqual(b.flush(), 2)
        inner.assert_not_called()

    def test_due_by_the_interval(self):
        now = [100.0]
        b = StatBatch(lambda: None, clock=lambda: now[0], interval=600)
        self.assertFalse(b.due())
        now[0] += 599
        self.assertFalse(b.due())
        now[0] += 1
        self.assertTrue(b.due())
        b.flush()
        self.assertFalse(b.due())

    def test_interval_from_the_sd_mode(self):
        sd_mode.init({'mode': 'on', 'stat_flush_s': 900}, '/')
        self.assertEqual(stat_batch.flush_interval(), 900.0)
        sd_mode.init({'mode': 'off'}, '/')
        self.assertEqual(stat_batch.flush_interval(), 60.0)


class Holding(_SdState):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(stat_batch, 'POLL_S', 0.02)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(stat_batch.stop, 2.0)
        self.flushes = []
        sd_mode.init({'mode': 'on', 'stat_flush_s': 3600}, '/')

    def _start(self):
        b = stat_batch.start(lambda: None, (('mark', lambda: self.flushes.append(1) or 0, True),))
        self.assertIsNotNone(b)
        self.assertTrue(stat_batch.holding())
        return b

    def test_stop_flushes_once_and_releases(self):
        self._start()
        self.assertEqual(self.flushes, [])
        self.assertTrue(stat_batch.stop(2.0))
        self.assertEqual(self.flushes, [1])
        self.assertFalse(stat_batch.holding())
        self.assertIsNone(stat_batch.current())

    def test_port_statistic_writer_waits(self):
        from ax25.ax25_util.ax25PortStatistic import PortStatistic
        ps = PortStatistic()
        ps._db = FakeDB()
        self._start()
        ps._kick_writer()
        self.assertIsNone(ps._writer)
        stat_batch.stop(2.0)
        ps._kick_writer()
        self.assertIsNotNone(ps._writer)
        ps.stop_writer(2.0)

    def test_peer_params_writer_waits(self):
        from ax25.ax25_l3 import peer_params
        self.addCleanup(peer_params.drain, None, 10 ** 6, 10.0)
        peer_params.submit({'call': 'MD1ABC', 'port': 0})
        w = peer_params.PeerParamsWriter(lambda: None)
        self._start()
        self.assertEqual(w.round(), 0)
        self.assertEqual(peer_params.pending(), 1)
        stat_batch.stop(2.0)
        self.assertEqual(w.round(), 1)

    def test_conn_hist_worker_waits(self):
        from core.conn_hist_worker import ConnHistWorker
        mh = mock.Mock()
        w = ConnHistWorker(mh, interval=0.01)
        self._start()
        self.assertTrue(w.start())
        self.addCleanup(w.stop, 2.0)
        time.sleep(0.1)
        mh.conn_hist_task.assert_not_called()
        stat_batch.stop(2.0)
        deadline = time.monotonic() + 2.0
        while not mh.conn_hist_task.called and time.monotonic() < deadline:
            time.sleep(0.01)
        mh.conn_hist_task.assert_called()

    def test_core_tasker_waits(self):
        from ax25.ax25_l3 import peer_params
        from core.core_tasker import PoPTCoreTasker as CoreTasker
        self.addCleanup(peer_params.drain, None, 10 ** 6, 10.0)
        peer_params.drain(None, 10 ** 6, 10.0)  # records other tests left in the module outbox
        peer_params.submit({'call': 'MD1ABC', 'port': 0})
        before = peer_params.pending()
        tasker = CoreTasker.__new__(CoreTasker)
        tasker._popt_handler = mock.Mock()
        self._start()
        tasker._peer_params_task()
        tasker._popt_handler.get_peer_params.assert_not_called()
        self.assertEqual(peer_params.pending(), before)


class RealSqlite(_SdState):
    def setUp(self):
        super().setUp()
        from sql_db.db_statistic import stat_tables
        from tests.db_fixtures import make_memory_db
        self.db = make_memory_db(with_data=False)
        for ddl in stat_tables(False).values():
            self.db.db.conn.execute(ddl)
        self.db.db.conn.commit()
        self.commits = 0
        real = self.db.db.commit_query

        def counting():
            self.commits += 1
            return real()
        self.db.db.commit_query = counting

    def _port_stat_with_rows(self, ports=5, minutes=10):
        from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct
        ps = PortStatistic()
        ps._db = self.db
        start = datetime(2026, 12, 29, 10, 0)
        with ps._lock:
            for m in range(minutes):
                buf = {}
                for port in range(ports):
                    row = get_port_stat_struct(start + timedelta(minutes=m))
                    row['N_pack'] = 3
                    buf[port] = row
                ps._queue_rows(buf)
        return ps

    def _rows(self) -> int:
        return self.db.db.conn.execute('SELECT COUNT(*) FROM PortStatistic').fetchone()[0]

    def test_ten_minutes_of_five_ports_one_commit(self):
        ps = self._port_stat_with_rows()
        b = StatBatch(lambda: self.db, interval=600)
        b.register('port_stat', ps.batch_flush)
        with assert_no_logs(self, 'PoPT', level='ERROR'):
            self.assertEqual(b.flush(), 50)
        self.assertEqual(self.commits, 1)           # 50 rows + the run time row
        self.assertEqual(self._rows(), 50)
        self.assertEqual(self.db.db.conn.execute('SELECT COUNT(*) FROM StatUptime').fetchone()[0], 1)

    def test_without_the_batch_a_commit_per_row(self):
        """ the contrast (today's writer): every minute row of every port is a commit """
        ps = self._port_stat_with_rows()
        self.assertEqual(ps.flush_pending(), 50)
        self.assertEqual(self.commits, 50)

    def test_peer_params_and_port_stat_share_the_commit(self):
        ps = self._port_stat_with_rows(ports=2, minutes=1)
        b = StatBatch(lambda: self.db, interval=600)
        b.register('port_stat', ps.batch_flush)
        b.register('other', lambda: self.db._insert('INSERT INTO StatUptime (start, last_seen) VALUES (%s, %s);',
                                                    ('2026-12-29 10:00:00', '2026-12-29 10:00:00')) and 1)
        b.flush()
        self.assertEqual(self.commits, 1)


class Checkpoint(_SdState):
    def test_idle_from_the_sd_mode(self):
        from sql_db import db_checkpoint
        sd_mode.init({'mode': 'on'}, '/')
        self.assertEqual(db_checkpoint.idle_s(), 600.0)
        sd_mode.init({'mode': 'on', 'checkpoint_idle_s': 120}, '/')
        self.assertEqual(db_checkpoint.idle_s(), 120.0)
        sd_mode.init({'mode': 'off'}, '/')
        self.assertEqual(db_checkpoint.idle_s(), db_checkpoint.IDLE_S)


class CoreWiring(unittest.TestCase):
    def test_sources_of_the_core(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core._mh = mock.Mock()
        core.get_database = lambda: None
        core.get_peer_params = lambda: None
        with mock.patch.object(stat_batch, 'start', return_value='b') as start:
            self.assertEqual(core._start_stat_batch(), 'b')
        sources = start.call_args[0][1]
        self.assertEqual([(n, own) for n, _f, own in sources],
                         [('conn_hist', True), ('port_stat', False), ('peer_params', False), ('aprs_wx', False)])

    def test_the_core_start_never_stops_on_it(self):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)
        core._mh = None
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(core._start_stat_batch())

    def test_thread_name(self):
        b = StatBatch(lambda: None, interval=3600)
        b.start()
        try:
            self.assertIn('StatBatch', [t.name for t in threading.enumerate()])
        finally:
            b.stop(2.0)


if __name__ == '__main__':
    unittest.main()
