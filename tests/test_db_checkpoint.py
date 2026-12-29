"""
WAL checkpoints outside the commits (sql_db/db_checkpoint.py, DB>CORE-9): checkpoint(), the thread WalCheckpointer
and its use in SQL_Database (start, wal_checkpoint for the night job, stop in close_db). Invented data only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest import mock

from db_fixtures import _bare_database
from sql_db import db_checkpoint
from sql_db.db_checkpoint import DEFAULT_AUTOCHECKPOINT, WalCheckpointer, checkpoint, restart_due, wal_bytes
from sql_db.db_maint import MaintResult
from sql_db.sqlite import SQL_DB


def connect(path):
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def write(conn, n=200, size=4000):
    for _ in range(n):
        conn.execute("INSERT INTO t (v) VALUES (?);", (os.urandom(size),))
        conn.commit()


def wal_frames(conn):
    """ frames in the WAL right now (PASSIVE checkpoint that copies nothing new is cheap, but we only read) """
    return conn.execute("PRAGMA wal_checkpoint(PASSIVE);").fetchone()[1]


class Base(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_ckpt_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v BLOB);")
        self.conn.commit()


class TestCheckpoint(Base):

    def test_passive_and_truncate(self):
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn)
        self.assertGreater(wal_bytes(self.path), 500_000)
        res = checkpoint(self.path, 'PASSIVE')
        self.assertTrue(res.ok, res)
        self.assertEqual(res.details['busy'], 0)
        self.assertEqual(res.details['done_pages'], res.details['wal_pages'])
        self.assertGreater(res.details['wal_pages'], 200)
        res = checkpoint(self.path, 'TRUNCATE')
        self.assertTrue(res.ok, res)
        self.assertEqual(wal_bytes(self.path), 0)

    def test_reader_in_the_way(self):
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 20)
        reader = connect(self.path)
        self.addCleanup(reader.close)
        reader.execute("BEGIN;")
        reader.execute("SELECT COUNT(*) FROM t;").fetchone()      # snapshot: these frames stay needed
        write(self.conn, 20)
        res = checkpoint(self.path, 'PASSIVE')
        self.assertTrue(res.ok, res)                                # PASSIVE: partial is fine
        self.assertLess(res.details['done_pages'], res.details['wal_pages'])
        res = checkpoint(self.path, 'TRUNCATE', busy_timeout_ms=50)
        self.assertEqual((res.ok, res.reason, res.level), (False, 'busy', 'info'))   # a night job event, no fault
        reader.execute("COMMIT;")
        self.assertTrue(checkpoint(self.path, 'TRUNCATE').ok)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            checkpoint(self.path, 'NOW')
        self.assertEqual(checkpoint(os.path.join(self.dir, 'missing'), 'PASSIVE').reason, 'not_found')
        with open(os.path.join(self.dir, 'junk'), 'wb') as f:
            f.write(b'not a database' * 100)
        self.assertEqual(checkpoint(os.path.join(self.dir, 'junk'), 'PASSIVE').reason, 'error')


class TestRestartDue(unittest.TestCase):
    """ RESTART blocks every writer until it has copied what is left: only when that is little (bug hunt DB
        maintenance 22.12., pi1: a RESTART copied for 38 s, writers gave up with 'database is locked'), but never
        so rarely that the WAL only grows (first fix: 17 GB WAL on pi1) """

    def due(self, log, done):
        return restart_due({'wal_pages': log, 'done_pages': done}, 4096, restart_bytes=4096 * 1000, pinned_max=100)

    def test_cases(self):
        self.assertTrue(self.due(2000, 2000))
        self.assertTrue(self.due(2000, 1900))           # short readers keep the newest frames: normal under load
        self.assertFalse(self.due(999, 999))            # few frames in the WAL (the file may be large: not counted)
        self.assertFalse(self.due(2000, 1899))          # a long reader is in the way: RESTART would wait for it
        self.assertFalse(self.due(-1, -1))              # not in WAL mode
        self.assertFalse(restart_due({}, 4096))


def result(log, done, mode='PASSIVE', ok=True):
    return MaintResult(ok, 'checkpoint', '' if ok else 'busy', 0.01, 'db',
                       {'mode': mode, 'busy': 0 if ok else 1, 'wal_pages': log, 'done_pages': done})


class TestRound(unittest.TestCase):
    """ one round of the thread with scripted checkpoint results: which modes run """

    def run_round(self, passive, force_bytes=10 ** 12):
        calls, script = [], list(passive)

        def fake(path, mode='PASSIVE', conn=None, busy_timeout_ms=0):
            calls.append(mode)
            return script.pop(0) if mode == 'PASSIVE' else result(0, 0, mode)
        cp = WalCheckpointer('db', pages=10, restart_bytes=4096 * 1000, restart_left=1000, force_bytes=force_bytes,
                             catch_up_rounds=3, pinned_max=5000)
        with mock.patch.object(db_checkpoint, 'checkpoint', side_effect=fake):
            cp._one_round()
        return calls, cp

    def test_restart_after_catching_up(self):
        calls, cp = self.run_round([result(5000, 5000), result(9000, 9000), result(9400, 9400)])
        self.assertEqual(calls, ['PASSIVE', 'PASSIVE', 'PASSIVE', 'RESTART'])     # old code: RESTART at once
        self.assertEqual((cp.restarts, cp.forced, cp.rounds), (1, 0, 3))

    def test_behind_no_restart_below_the_force_limit(self):
        calls, cp = self.run_round([result(5000, 5000), result(9000, 9000), result(13000, 13000),
                                    result(17000, 17000)])
        self.assertEqual(calls, ['PASSIVE'] * 4)
        self.assertEqual((cp.restarts, cp.skipped), (0, 1))

    def test_behind_past_the_force_limit(self):
        """ the writers outpace the rounds: without RESTART the WAL only grows (17 GB on pi1) """
        calls, cp = self.run_round([result(5000, 5000), result(9000, 9000), result(13000, 13000),
                                    result(17000, 17000)], force_bytes=4096 * 15000)
        self.assertEqual(calls, ['PASSIVE'] * 4 + ['RESTART'])
        self.assertEqual((cp.restarts, cp.forced), (1, 1))

    def test_short_reader_does_not_stop_it(self):
        calls, _cp = self.run_round([result(9000, 6000), result(9400, 6500)])      # 3000 kept, but short
        self.assertEqual(calls, ['PASSIVE', 'PASSIVE', 'RESTART'])

    def test_reader_in_the_way_never_forced(self):
        calls, cp = self.run_round([result(5000, 5000), result(30000, 20000)], force_bytes=4096 * 1000)
        self.assertEqual(calls, ['PASSIVE', 'PASSIVE'])
        self.assertEqual((cp.restarts, cp.skipped), (0, 1))

    def test_wal_started_again_meanwhile(self):
        calls, _cp = self.run_round([result(5000, 5000), result(300, 300)])
        self.assertEqual(calls, ['PASSIVE', 'PASSIVE', 'RESTART'])


class ThreadBase(Base):

    def make(self, **kw):
        calls = []
        lock = threading.Lock()

        def set_auto(pages):
            with lock:
                self.conn.execute(f"PRAGMA wal_autocheckpoint={int(pages)};")
            calls.append(pages)

        kw.setdefault('pages', 50)
        kw.setdefault('min_gap', 0.0)
        kw.setdefault('poll', 0.01)
        cp = WalCheckpointer(self.path, set_autocheckpoint=set_auto, on_error=self.errors.append, **kw)
        self.addCleanup(cp.stop)
        return cp, calls

    def setUp(self):
        super().setUp()
        self.errors = []

    def wait(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False


class TestThread(ThreadBase):

    def test_commits_no_longer_checkpoint(self):
        """ without the thread the WAL of an autocheckpoint=0 connection only grows: the commit does nothing """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 400)
        self.assertGreater(wal_frames(self.conn), 400)

    def test_thread_keeps_the_wal_small(self):
        cp, calls = self.make()
        self.assertTrue(cp.start())
        self.assertEqual(calls, [0])
        self.assertEqual(self.conn.execute("PRAGMA wal_autocheckpoint;").fetchone()[0], 0)
        write(self.conn, 400)                       # about 500 pages
        self.assertTrue(self.wait(lambda: cp.rounds >= 2), cp.stats())
        self.assertTrue(self.wait(lambda: checkpoint(self.path, 'PASSIVE').details['wal_pages']
                                  - checkpoint(self.path, 'PASSIVE').details['done_pages'] == 0))
        self.assertTrue(cp.stop())
        self.assertEqual(calls, [0, DEFAULT_AUTOCHECKPOINT])
        self.assertEqual(self.conn.execute("PRAGMA wal_autocheckpoint;").fetchone()[0], DEFAULT_AUTOCHECKPOINT)
        self.assertFalse(cp.running)
        self.assertEqual(self.errors, [])

    def test_restart_bounds_the_wal_under_steady_writes(self):
        """ PASSIVE alone never catches up with a busy writer; RESTART lets SQLite reuse the WAL from the start """
        cp, _calls = self.make(pages=10, restart_bytes=300_000)
        cp.start()
        stop = threading.Event()
        peak = [0]

        def writer():
            conn = connect(self.path)
            try:
                while not stop.is_set():
                    conn.execute("INSERT INTO t (v) VALUES (?);", (os.urandom(3000),))
                    conn.commit()
                    peak[0] = max(peak[0], wal_bytes(self.path))
            finally:
                conn.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            self.assertTrue(self.wait(lambda: cp.restarts >= 3, 20.0), cp.stats())
            time.sleep(0.5)
        finally:
            stop.set()
            t.join(10)
        self.assertLess(peak[0], 8_000_000, cp.stats())
        self.assertEqual(self.errors, [])

    def test_no_restart_behind_a_reader(self):
        """ a long reader (online backup) keeps frames in the WAL: no RESTART, which would block the writers """
        reader = connect(self.path)
        self.addCleanup(reader.close)
        write(self.conn, 5)
        reader.execute("BEGIN;")
        reader.execute("SELECT COUNT(*) FROM t;").fetchone()
        write(self.conn, 150)                           # about 300 frames behind the snapshot (> restart_left)
        cp, _calls = self.make(pages=10, restart_bytes=200_000, pinned_max=50)
        cp.start()
        self.assertTrue(self.wait(lambda: cp.rounds >= 3), cp.stats())
        self.assertEqual(cp.restarts, 0, cp.stats())
        reader.execute("COMMIT;")
        self.assertTrue(self.wait(lambda: cp.restarts >= 1), cp.stats())    # reader gone: RESTART follows
        self.assertEqual(self.errors, [])

    def test_large_file_few_frames_no_restart(self):
        """ the WAL file keeps its size after a reset: its size is no reason for a RESTART """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 150)
        self.assertTrue(checkpoint(self.path, 'RESTART').ok)
        write(self.conn, 2)                             # the WAL starts from the beginning again, file stays
        self.assertGreater(wal_bytes(self.path), 300_000)
        cp, _calls = self.make(pages=1, restart_bytes=200_000)
        cp.start()
        self.assertTrue(self.wait(lambda: cp.rounds >= 1), cp.stats())
        write(self.conn, 2)                             # PRIO 164 S1: a round again only for new frames
        self.assertTrue(self.wait(lambda: cp.rounds >= 2), cp.stats())
        self.assertEqual(cp.restarts, 0, cp.stats())

    def test_frame_count_matches_sqlite(self):
        """ S1: wal_frame_count reads the frames of the current cycle as SQLite counts them (PASSIVE's log), also
        after a reset in a bigger file """
        from sql_db.db_checkpoint import wal_frame_count
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 120)
        salts, n = wal_frame_count(self.path)
        self.assertEqual(n, checkpoint(self.path, 'PASSIVE').details['wal_pages'])
        self.assertTrue(checkpoint(self.path, 'RESTART').ok)
        write(self.conn, 3)                             # a new cycle from the start of the same file
        salts2, n2 = wal_frame_count(self.path)
        self.assertNotEqual(salts, salts2)
        self.assertEqual(n2, checkpoint(self.path, 'PASSIVE').details['wal_pages'])
        self.assertLess(n2, n)
        with open(self.path + '-wal', 'r+b') as f:
            f.write(b'\0' * 8)                           # not a WAL header: None, the size decides then
        self.assertIsNone(wal_frame_count(self.path))

    def test_nothing_new_no_round(self):
        """ PRIO 164 S1: a WAL file over CHECKPOINT_PAGES (it never shrinks by itself) with nothing new in it - no
        round every MIN_GAP_S (measured x1: 3 400 rounds and 745 fsync per hour) """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 150)
        self.assertTrue(checkpoint(self.path, 'PASSIVE').ok)
        self.assertGreater(wal_bytes(self.path), 50 * 4096)
        cp, _calls = self.make(pages=50, idle=3600.0)
        cp.start()
        self.assertTrue(self.wait(lambda: cp.rounds >= 1), cp.stats())     # the first poll: not seen yet
        rounds = cp.rounds
        time.sleep(0.4)                                 # 40 polls, min_gap 0
        self.assertEqual(cp.rounds, rounds, cp.stats())
        self.assertGreater(cp.quiet, 10)

    def test_few_new_frames_wait_for_idle(self):
        """ S1: new frames below CHECKPOINT_PAGES in a big file - a round only after IDLE_S, not every MIN_GAP_S """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        write(self.conn, 150)
        self.assertTrue(checkpoint(self.path, 'RESTART').ok)
        cp, _calls = self.make(pages=50, idle=0.6)
        cp.start()
        self.assertTrue(self.wait(lambda: cp.rounds >= 1), cp.stats())
        rounds = cp.rounds
        end = time.monotonic() + 1.0
        while time.monotonic() < end:                   # a small commit every 50 ms: the file never grows
            write(self.conn, 1, size=100)
            time.sleep(0.05)
        self.assertLessEqual(cp.rounds - rounds, 3, cp.stats())        # ~1 s / idle 0.6 s, not 20

    def test_growth_starts_a_round_soon(self):
        """ S1: the file grew by CHECKPOINT_PAGES pages since the last round - a round after MIN_GAP_S """
        cp, _calls = self.make(pages=20, idle=3600.0)
        cp.start()
        write(self.conn, 5)
        time.sleep(0.2)
        rounds = cp.rounds
        write(self.conn, 100)                           # far more than 20 pages
        self.assertTrue(self.wait(lambda: cp.rounds > rounds, 3.0), cp.stats())

    def test_throttled_below_the_threshold(self):
        cp, _calls = self.make(pages=100_000, idle=3600.0)
        cp.start()
        write(self.conn, 20)
        time.sleep(0.3)
        self.assertEqual(cp.rounds, 0)              # small WAL, not idle long enough: no round

    def test_idle_round(self):
        cp, _calls = self.make(pages=100_000, idle=0.05)
        cp.start()
        write(self.conn, 5)
        self.assertTrue(self.wait(lambda: cp.rounds >= 1))

    def test_crash_gives_checkpoints_back(self):
        cp, calls = self.make()
        with mock.patch.object(db_checkpoint, 'wal_bytes', side_effect=RuntimeError('boom')):
            cp.start()
            self.assertTrue(self.wait(lambda: not cp.running))
        self.assertEqual(calls, [0, DEFAULT_AUTOCHECKPOINT])
        self.assertTrue(any('ended unexpectedly' in e for e in self.errors))

    def test_start_fails(self):
        cp, calls = self.make()
        cp.path = os.path.join(self.dir, 'no', 'such', 'dir', 'db')
        self.assertFalse(cp.start())
        self.assertEqual(calls, [])                 # the commits keep their checkpoints
        self.assertTrue(self.errors)


class TestPace(ThreadBase):
    """ R44 (KOORDINATION>DB-33): wal_pace between the portions of the night job's deletes. The thread here never
        starts a round by itself (gap, idle and pages far away): only the request of pace(). """
    QUIET = dict(pages=10 ** 6, min_gap=1000.0, idle=1000.0, restart_bytes=200_000)

    def test_small_wal_returns_at_once(self):
        cp, _calls = self.make(**self.QUIET)
        self.assertTrue(cp.start())
        write(self.conn, 5)
        self.assertEqual(cp.pace(10_000_000, 5.0), 0.0)
        self.assertEqual((cp.paced, cp.rounds), (0, 0))

    def test_waits_until_the_wal_starts_again(self):
        cp, _calls = self.make(**self.QUIET)
        self.assertTrue(cp.start())
        write(self.conn, 200)
        self.assertGreater(wal_bytes(self.path), 500_000)
        waited = cp.pace(300_000, 10.0)
        self.assertLess(waited, 10.0)
        self.assertEqual((cp.paced, cp.pace_timeouts), (1, 0))
        self.assertGreaterEqual(cp.restarts, 1)
        self.assertEqual(cp.wal_frames, 0)
        write(self.conn, 2)
        self.assertLess(wal_frames(self.conn), 20)                     # the next commit started the WAL again
        self.assertEqual(self.errors, [])

    def test_gives_up_behind_a_long_reader(self):
        """ a reader keeps the frames (online backup): pace waits max_s, then the delete goes on """
        cp, _calls = self.make(pinned_max=10, **self.QUIET)
        self.assertTrue(cp.start())
        reader = connect(self.path)
        self.addCleanup(reader.close)
        write(self.conn, 5)
        reader.execute("BEGIN;")
        reader.execute("SELECT COUNT(*) FROM t;").fetchone()
        write(self.conn, 200)
        start = time.monotonic()
        waited = cp.pace(300_000, 0.5)
        self.assertGreaterEqual(waited, 0.5)
        self.assertLess(time.monotonic() - start, 5.0)
        self.assertEqual((cp.paced, cp.pace_timeouts, cp.restarts), (1, 1, 0))
        rounds = self.quiet_rounds(cp)      # R78 flake: a round asked by the last wait could still run after it
        cp.pace(300_000, 5.0, should_stop=lambda: True)                # stop request: after one round
        self.assertEqual((cp.paced, cp.pace_timeouts, cp.rounds), (2, 1, rounds + 1))
        reader.execute("COMMIT;")

    @staticmethod
    def quiet_rounds(cp, still_s: float = 0.3, max_s: float = 5.0) -> int:
        """ cp.rounds once no round came for still_s (the thread starts none by itself here: QUIET) """
        end = time.monotonic() + max_s
        last, since = cp.rounds, time.monotonic()
        while time.monotonic() < end:
            time.sleep(0.02)
            if cp.rounds != last:
                last, since = cp.rounds, time.monotonic()
            elif time.monotonic() - since >= still_s and not cp._kick.is_set():
                break
        return last

    def test_thread_gone(self):
        cp, _calls = self.make(**self.QUIET)
        write(self.conn, 200)
        start = time.monotonic()
        cp.pace(300_000, 5.0)                                          # never started: no waiting
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertTrue(cp.start())
        cp.stop()
        start = time.monotonic()
        cp.pace(300_000, 5.0)
        self.assertLess(time.monotonic() - start, 1.0)


class TestJournalSizeLimit(Base):

    def test_wal_file_shrinks_after_a_restart(self):
        """ R44: 594 MB of WAL stayed on the card until PoPT ended; with journal_size_limit the commit after a
            RESTART cuts the file down """
        self.conn.execute("PRAGMA wal_autocheckpoint=0;")
        self.conn.execute("PRAGMA journal_size_limit=100000;")
        write(self.conn, 300)
        self.assertGreater(wal_bytes(self.path), 1_000_000)
        self.assertTrue(checkpoint(self.path, 'RESTART').ok)
        self.assertGreater(wal_bytes(self.path), 1_000_000)            # RESTART alone keeps the file
        write(self.conn, 1)
        self.assertLessEqual(wal_bytes(self.path), 200_000)

    def test_set_on_the_connections(self):
        cp = WalCheckpointer(self.path)
        self.assertTrue(cp.start())
        self.addCleanup(cp.stop)
        self.assertEqual(cp._conn.execute("PRAGMA journal_size_limit;").fetchone()[0],
                         db_checkpoint.JOURNAL_SIZE_LIMIT)
        with mock.patch('sql_db.sqlite.CFG_data_path', self.dir + os.sep):
            backend = SQL_DB({'database': 'popt_db'})
        self.addCleanup(backend.close)
        self.assertEqual(backend.conn.execute("PRAGMA journal_size_limit;").fetchone()[0],
                         db_checkpoint.JOURNAL_SIZE_LIMIT)


class TestDatabase(Base):

    def database(self):
        backend = SQL_DB.__new__(SQL_DB)
        backend.database_name = self.path
        backend.path = self.path
        backend.conn = connect(self.path)
        db = _bare_database(backend, mysql=False)
        db.check_tables_exists('bbs')               # close_db cleans up the forward queue
        self.addCleanup(db.close_db)
        return db

    def test_start_night_job_close(self):
        db = self.database()
        self.assertTrue(db.start_checkpointer())
        self.assertFalse(db.start_checkpointer())   # only one
        self.assertEqual(db._send_query("PRAGMA wal_autocheckpoint;")[0][0], 0)
        self.assertTrue(db.wal_checkpoint_stats()['running'])
        for _ in range(300):
            db._commit_query_bin("INSERT INTO t (v) VALUES (%s);", (os.urandom(4000),))
        res = db.wal_checkpoint('TRUNCATE')
        self.assertTrue(res.ok, res)
        self.assertEqual(wal_bytes(self.path), 0)
        db.close_db()
        self.assertIsNone(db.wal_checkpoint_stats())
        self.assertIsNone(db.wal_checkpoint())      # closed

    def test_night_job_waits_for_a_round(self):
        """ TRUNCATE of the night job while the thread checkpoints: SQLite gives a second checkpoint 'busy' at once;
            wal_checkpoint waits for the round instead (pi1: 'DB checkpoint: FAILED (busy) in 0.0 s') """
        db = self.database()
        reader = connect(self.path)
        self.addCleanup(reader.close)
        with db.transaction():                          # more than CHECKPOINT_PAGES: the thread starts a round
            for _ in range(1300):
                db._commit_query_bin("INSERT INTO t (v) VALUES (%s);", (os.urandom(4000),))
        real, in_round = db_checkpoint.checkpoint, threading.Event()

        def slow_round(path, mode='PASSIVE', conn=None, busy_timeout_ms=2000):
            # a round of the thread that holds SQLite's checkpoint lock for a while: RESTART waiting for a reader
            if threading.current_thread().name == 'DB-Checkpoint' and not in_round.is_set():
                reader.execute("BEGIN;")
                reader.execute("SELECT COUNT(*) FROM t;").fetchone()
                db._commit_query_bin("INSERT INTO t (v) VALUES (%s);", (os.urandom(4000),))
                in_round.set()
                threading.Timer(0.6, reader.execute, ("COMMIT;",)).start()
                return real(path, 'RESTART', conn=conn, busy_timeout_ms=900)
            return real(path, mode, conn=conn, busy_timeout_ms=busy_timeout_ms)
        with mock.patch.object(db_checkpoint, 'checkpoint', side_effect=slow_round):
            self.assertTrue(db.start_checkpointer())
            self.assertTrue(in_round.wait(10))
            time.sleep(0.1)
            res = db.wal_checkpoint('TRUNCATE')
        self.assertTrue(res.ok, res)
        self.assertEqual(wal_bytes(self.path), 0)

    def test_wal_pace(self):
        db = self.database()
        self.assertEqual(db.wal_pace(), 0.0)                           # no thread: nothing to wait for
        self.assertTrue(db.start_checkpointer())
        with mock.patch.object(db._checkpointer, 'pace', return_value=1.5) as pace:
            stop = lambda: False                                       # noqa: E731
            self.assertEqual(db.wal_pace(stop), 1.5)
        pace.assert_called_once_with(db_checkpoint.PACE_BYTES, db_checkpoint.PACE_MAX_S, stop)

    def test_switch_and_mysql(self):
        db = self.database()
        db.checkpoint_thread = False
        self.assertFalse(db.start_checkpointer())
        self.assertEqual(db._send_query("PRAGMA wal_autocheckpoint;")[0][0], DEFAULT_AUTOCHECKPOINT)
        db.checkpoint_thread = True
        db.MYSQL = True
        self.assertFalse(db.start_checkpointer())
        self.assertIsNone(db.wal_checkpoint())

    def test_backend_without_path(self):
        db = self.database()
        del db.db.path
        self.assertFalse(db.start_checkpointer())   # e.g. ':memory:' fixtures: nothing to checkpoint


if __name__ == '__main__':
    unittest.main()
