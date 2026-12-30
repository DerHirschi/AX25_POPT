"""
Upgrade of a SQLite database from PoPT 2.127.11 to the current version (KOORDINATION>DB-6, live system on SQLite).

A file database is built with the frozen 2.127.11 schema (db_schema_2_127_11.py) and invented data, then opened
with the current SQL_Database and the start sequence of core/popt_core.py. Checks: old rows unchanged, new tables
added, all read methods give the same rows as on a fresh database, writes work, a second start changes nothing,
and the old tables keep exactly the old columns (way back: 2.127.11 reads rows by position).

No real data: temporary directory, calls MD<n>xxx, invented texts.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

from sql_db import sqlite as sqlite_backend
from sql_db.db_main import SQL_Database
from db_fixtures import DEST_BBS, seed, seed_states
from db_schema_2_127_11 import SQLITE_TABLES_2_127_11
from test_db_characterization import FWD_MSG, ROW_SHAPES
from tests.log_assert import assert_no_logs

DB_NAME = 'popt_db'
BID_COUNTER = 500
NEW_TABLES = ['pms_in_mark', 'pms_fwd_reroute', 'pms_in_hk', 'pms_in_hold', 'pms_hold_log', 'popt_schema', 'PortStatHour', 'PortStatDay', 'PortStatTx',
              'StatUptime', 'StatStationDay']


def build_old_db(path):
    """ SQLite file as PoPT 2.127.11 leaves it: old DDL, WAL, data in all mail states, BID counter, one WX row. """
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL;")
    for ddl in SQLITE_TABLES_2_127_11.values():
        conn.execute(ddl)
    conn.commit()
    seed(conn)
    seed_states(conn)
    conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name='pms_out_msg'", (BID_COUNTER,))
    conn.execute("INSERT INTO APRSwx (from_call, to_call, via, path, port_id, symbol, symbol_table, locator, "
                 "distance, latitude, longitude, raw_timestamp, rx_time, comment, temperature) "
                 "VALUES ('MD1WX','APRS','','[]',1,'_','/','JO00aa00',3.0,50.0,10.0,'191200z',"
                 "'2026-12-18 12:00:00','wx',2.5)")
    conn.commit()
    conn.close()


# Columns a later state appends to an old table (ALTER TABLE ADD COLUMN, at the end, NULL/DEFAULT): 2.127.11 reads
# these tables by index only (fwdPaths: the path plot el[0..2]), so a column more at the end is no break. Every
# entry needs that check and the user's/coordination's order; nothing else may change an old table.
APPENDED = {
    'fwdPaths': [('lastPN', 'varchar(30)', 0, 0)],      # PRIO 185 G, BBS>DB-37 (KOORDINATION 30.12.)
}


def old_columns(tab) -> list:
    fresh = sqlite3.connect(':memory:')
    try:
        fresh.execute(SQLITE_TABLES_2_127_11[tab])
        return [r[1] for r in fresh.execute(f"PRAGMA table_info(`{tab}`)")]
    finally:
        fresh.close()


def dump(path) -> dict:
    """ All rows of all old tables in their 2.127.11 columns, read directly (independent of the code under test). """
    conn = sqlite3.connect(path)
    try:
        return {tab: sorted(conn.execute(f"SELECT {', '.join(f'`{c}`' for c in old_columns(tab))} "
                                         f"FROM `{tab}`").fetchall(), key=repr)
                for tab in SQLITE_TABLES_2_127_11}
    finally:
        conn.close()


def columns(conn, tab) -> list:
    return [(r[1], r[2], r[3], r[5]) for r in conn.execute(f"PRAGMA table_info(`{tab}`)")]


class TestUpgradeFrom_2_127_11(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_db_upgrade_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, DB_NAME)
        build_old_db(self.path)
        patcher = mock.patch.object(sqlite_backend, 'CFG_data_path', self.tmp + os.sep)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self) -> SQL_Database:
        """ Same steps as PoPT_Core at start (core/popt_core.py). """
        db = SQL_Database(None)
        self.assertFalse(db.error)
        db.check_tables_exists('bbs')
        db.check_tables_exists('aprs')
        db.check_tables_exists('port_stat')
        db.update_db_tables()
        self.assertFalse(db.error)
        return db

    def test_first_start_keeps_data_and_adds_tables(self):
        before = dump(self.path)
        with self.assertLogs('PoPT', 'INFO') as logs:
            db = self.start()
        created = [r for r in logs.records if 'Table ' in r.getMessage() and 'missing, creating it' in r.getMessage()]
        self.assertEqual(len(created), len(NEW_TABLES))
        # LOGS>DB-1: expected new tables after an update are INFO, not WARNING
        self.assertEqual({r.levelname for r in created}, {'INFO'})
        self.assertFalse([r for r in logs.records if r.levelno >= 30 and 'Table' in r.getMessage()])
        self.assertEqual(dump(self.path), before)
        tables = [r[0] for r in db.db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for tab in NEW_TABLES:
            self.assertIn(tab, tables)
        self.assertEqual(db.pms_get_bid(), BID_COUNTER)
        self.assertEqual(db.db.conn.execute("PRAGMA integrity_check").fetchone()[0], 'ok')
        self.assertEqual(db.db.conn.execute("PRAGMA journal_mode").fetchone()[0], 'wal')
        db.close_db()

    def test_reads_after_upgrade(self):
        with self.assertLogs('PoPT', 'INFO'):
            db = self.start()
        for name, args, count, length, first in ROW_SHAPES:
            with self.subTest(name):
                rows = getattr(db, name)(*args)
                self.assertEqual(len(rows), count)
                self.assertEqual({len(r) for r in rows}, {length})
                self.assertEqual([r[0] for r in rows], first)
        self.assertEqual(len(db.aprsWX_get_data_f_call('MD1WX')), 1)
        db.close_db()

    def test_writes_after_upgrade(self):
        with self.assertLogs('PoPT', 'INFO'):
            db = self.start()
        self.assertTrue(db.bbs_insert_msg_fm_fwd(dict(FWD_MSG)))
        self.assertTrue(db.bbs_check_mid_exists('F1'))
        db.bbs_ack_fwdQ_by_FWD_ID('O1-' + DEST_BBS, 'S+')
        db.pms_set_bid(BID_COUNTER + 10)
        self.assertEqual(db.pms_get_bid(), BID_COUNTER + 9)
        db.bbs_trash_in_msg_by_MID([6])
        db.close_db()
        conn = sqlite3.connect(self.path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM pms_in_msg WHERE BID='F1'").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT flag FROM pms_fwd_q WHERE BID='O1'").fetchone()[0], 'S+')
        conn.close()

    def test_second_start_changes_nothing(self):
        with self.assertLogs('PoPT', 'INFO'):
            self.start().close_db()
        after_first = dump(self.path)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            db = self.start()
        self.assertEqual(dump(self.path), after_first)
        db.close_db()

    def test_old_tables_keep_old_columns(self):
        """ Way back: 2.127.11 reads SELECT * by position, so every old table keeps its columns in their place;
            only the APPENDED ones come after them. """
        with self.assertLogs('PoPT', 'INFO'):
            db = self.start()
        db.bbs_insert_msg_fm_fwd(dict(FWD_MSG))
        db.close_db()
        fresh = sqlite3.connect(':memory:')
        for ddl in SQLITE_TABLES_2_127_11.values():
            fresh.execute(ddl)
        upgraded = sqlite3.connect(self.path)
        for tab in SQLITE_TABLES_2_127_11:
            self.assertEqual(columns(upgraded, tab), columns(fresh, tab) + APPENDED.get(tab, []), tab)
        upgraded.close()


class _nothing:
    """ Python < 3.10 has no assertNoLogs. """
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


if __name__ == '__main__':
    unittest.main()
