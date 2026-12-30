"""
PRIO 185 G (BBS>DB-37, KOORDINATION): auto path only from PN. fwdPaths.lastPN (varchar(30) NULL, last column) with
migration (backup first); _fwd_paths_insert(path, typ) sets it for a PN and never moves it back, a bulletin leaves
it; bbs_get_fwdPaths_lowHop / _mostCurrent with pn_since give only the PN ways (without pn_since as before);
bbs_get_fwdPaths keeps its 11 columns. Way back: the frozen 2.127.99 code (tests/old_db) reads and writes a table
with the column. The same cases run live on MySQL (test_db_mysql_live). Invented calls only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib.util
import os
import unittest
from datetime import datetime
from unittest import mock

from db_fixtures import _bare_database, make_memory_db, make_mysql_db, make_sqlite_backend

_OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_db', 'v2_127_99', 'db_fwdpaths_2127_99.py')
T1 = datetime(2026, 12, 1, 10, 0, 0).timestamp()
T2 = datetime(2026, 12, 10, 10, 0, 0).timestamp()
T3 = datetime(2026, 12, 20, 10, 0, 0).timestamp()
DEST = 'MD5DST'
WAY_A = [('MD2AAA.#TST.DEU.EU', None), ('MD5DST.#TST.DEU.EU', None)]                    # 2 hops
WAY_B = [('MD3BBB.#TST.DEU.EU', None), ('MD4MID.#TST.DEU.EU', None), ('MD5DST.#TST.DEU.EU', None)]


def at(way, ts):
    return [(way[0][0], ts)] + list(way[1:])


def _old():
    spec = importlib.util.spec_from_file_location('db_fwdpaths_2127_99', _OLD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LastPnCases:
    """ Needs self.db (SQL_Database) with the bbs tables, no ways. """

    def last_pn(self, start):
        rows = self.db._send_query_bin("SELECT lastPN FROM fwdPaths WHERE `path` LIKE %s;", (start + '%',))
        return rows[0][0] if rows else 'missing'

    def test_pn_sets_bulletin_not(self):
        self.assertTrue(self.db._fwd_paths_insert(at(WAY_A, T1), 'P'))
        self.assertTrue(self.db._fwd_paths_insert(at(WAY_B, T1), 'B'))
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-01 10:00:00')
        self.assertIsNone(self.last_pn('MD3BBB'))
        self.assertTrue(self.db._fwd_paths_insert(at(WAY_B, T2), ''))         # no type: like a bulletin
        self.assertIsNone(self.last_pn('MD3BBB'))

    def test_bulletin_after_pn_keeps_it_older_pn_never_back(self):
        self.db._fwd_paths_insert(at(WAY_A, T2), 'P')
        self.db._fwd_paths_insert(at(WAY_A, T3), 'B')
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-10 10:00:00')
        self.db._fwd_paths_insert(at(WAY_A, T1), 'p')                         # older PN: lastPN stays
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-10 10:00:00')
        self.db._fwd_paths_insert(at(WAY_A, T3), 'P')                         # counter test: a newer one moves it
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-20 10:00:00')
        lu = self.db._send_query("SELECT lastUpdate FROM fwdPaths;")[0][0]
        self.assertEqual(lu, '2026-12-20 10:00:00')                           # lastUpdate as before

    def test_pn_after_bulletin_sets_it(self):
        self.db._fwd_paths_insert(at(WAY_A, T3), 'B')
        self.db._fwd_paths_insert(at(WAY_A, T1), 'P')
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-01 10:00:00')        # NULL -> the PN time

    def test_filters(self):
        self.db._fwd_paths_insert(at(WAY_A, T1), 'P')                         # PN, old
        self.db._fwd_paths_insert(at(WAY_B, T3), 'P')                         # PN, new
        self.db._fwd_paths_insert([('MD6BUL.#TST.DEU.EU', T3), ('MD5DST.#TST.DEU.EU', None)], 'B')
        paths = lambda rows: [r[2].split('>')[0] for r in rows]               # noqa: E731
        self.assertEqual(paths(self.db.bbs_get_fwdPaths_lowHop(DEST)), ['MD2AAA', 'MD6BUL', 'MD3BBB'])
        self.assertEqual(sorted(paths(self.db.bbs_get_fwdPaths_mostCurrent(DEST))), ['MD2AAA', 'MD3BBB', 'MD6BUL'])
        self.assertEqual(paths(self.db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2026-11-01 00:00:00')),
                         ['MD2AAA', 'MD3BBB'])
        self.assertEqual(paths(self.db.bbs_get_fwdPaths_mostCurrent(DEST, pn_since=datetime(2026, 11, 1))),
                         ['MD3BBB', 'MD2AAA'])                                 # newest PN first
        self.assertEqual(paths(self.db.bbs_get_fwdPaths_lowHop(DEST, pn_since=datetime(2026, 12, 5))), ['MD3BBB'])
        self.assertEqual(self.db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2027-01-01 00:00:00'), [])
        self.assertEqual(self.db.bbs_get_fwdPaths_lowHop('md5dst', pn_since=datetime(2026, 11, 1))[0][2].split('>')[0],
                         'MD2AAA')

    def test_all_ways_keep_eleven_columns(self):
        self.db._fwd_paths_insert(at(WAY_A, T1), 'P')
        (row,) = self.db.bbs_get_fwdPaths()
        self.assertEqual(len(row), 11)
        self.assertEqual(row[10], '2026-12-01 10:00:00')


class TestLastPnSQLite(LastPnCases, unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_insert_from_the_mail(self):
        msg = {'bid_mid': 'P00001MD2AAA', 'sender': 'MD1ABC', 'sender_bbs': 'MD2AAA.#TST.DEU.EU', 'flag': '$',
               'message_type': 'P', 'recipient_bbs': 'MD9OWN.#TST.DEU.EU', 'receiver': 'MD3XYZ', 'subject': 's',
               'path': [], 'msg': b'x\r\n', 'header': b'', 'message_size': 1, 'time': '2026-12-22 01:00:00',
               'fwd_path': at(WAY_A, T1)}
        self.assertTrue(self.db.bbs_insert_msg_fm_fwd(msg))
        self.assertEqual(self.last_pn('MD2AAA'), '2026-12-01 10:00:00')
        self.assertTrue(self.db.bbs_insert_msg_fm_fwd(dict(msg, bid_mid='B00001MD2AAA', message_type='B',
                                                           receiver='TEST', fwd_path=at(WAY_B, T1))))
        self.assertIsNone(self.last_pn('MD3BBB'))


def old_table_db():
    """ fwdPaths as 2.127.99 created it (no lastPN), one way in it. """
    backend = make_sqlite_backend(with_tables=False)
    from db_schema_2_127_11 import SQLITE_TABLES_2_127_11
    backend.conn.execute(SQLITE_TABLES_2_127_11['fwdPaths'])
    backend.conn.execute("INSERT INTO fwdPaths (path, destBBS, fromBBS, hops, lastUpdate) "
                         "VALUES ('MD2AAA>MD5DST', 'MD5DST', 'MD2AAA', 2, '2026-12-01 10:00:00');")
    backend.conn.commit()
    return backend, _bare_database(backend, mysql=False)


def cols(backend):
    return [r[1] for r in backend.conn.execute("PRAGMA table_info(fwdPaths);")]


class TestMigration(unittest.TestCase):

    def test_old_table_gets_the_column_after_the_backup(self):
        backend, db = old_table_db()
        old_cols = cols(backend)
        with mock.patch.object(db, '_before_migration', wraps=db._before_migration) as spy, \
                self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
        spy.assert_called_once_with('fwdPaths.lastPN')
        self.assertEqual(cols(backend), old_cols + ['lastPN'])
        self.assertIsNone(db._send_query("SELECT lastPN FROM fwdPaths;")[0][0])     # old row: no PN seen
        self.assertEqual(db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2026-01-01 00:00:00'), [])
        self.assertEqual(len(db.bbs_get_fwdPaths_lowHop(DEST)), 1)
        self.assertEqual(db.fwd_paths_migrate_columns(), [])                         # second call: nothing
        db._fwd_paths_insert(at(WAY_A, T2), 'P')
        self.assertEqual(len(db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2026-01-01 00:00:00')), 1)

    def test_no_backup_no_column_ways_work_on(self):
        backend, db = old_table_db()
        with mock.patch.object(db, '_before_migration', return_value=False), self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
        self.assertNotIn('lastPN', cols(backend))
        self.assertTrue(db._fwd_paths_insert(at(WAY_B, T2), 'P'))                    # stored, without lastPN
        self.assertEqual(len(db.bbs_get_fwdPaths_lowHop(DEST)), 2)
        self.assertEqual(db.bbs_get_fwdPaths_mostCurrent(DEST, pn_since='2026-01-01 00:00:00'), [])
        self.assertEqual(len(db.bbs_get_fwdPaths()[0]), 11)


class TestDowngrade_2_127_99(unittest.TestCase):
    """ A table written now (with lastPN) used by the frozen 2.127.99 code. """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db._fwd_paths_insert(at(WAY_A, T2), 'P')
        old = _old()
        self.old = old.FwdPaths2127_99
        self.old_mod = old

    def test_old_code_reads_and_writes(self):
        rows = self.old.bbs_get_fwdPaths(self.db)                    # SELECT *: one column more at the end
        self.assertEqual(len(rows[0]), 12)
        self.assertEqual(rows[0][10], '2026-12-10 10:00:00')          # lastUpdate where 2.127.99 reads it
        self.assertTrue(self.old._fwd_paths_insert(self.db, at(WAY_A, T3)))           # update of the row
        self.assertTrue(self.old._fwd_paths_insert(self.db, at(WAY_B, T1)))           # a new row
        got = self.old.bbs_get_fwdPaths_lowHop(self.db, DEST)
        self.assertEqual([r[2].split('>')[0] for r in got], ['MD2AAA', 'MD3BBB'])
        self.assertEqual(len(self.old.bbs_get_fwdPaths_mostCurrent(self.db, DEST)), 2)
        # back in the new code: lastPN of the PN way kept, the way 2.127.99 learned has none
        pn = self.db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2026-01-01 00:00:00')
        self.assertEqual([r[2].split('>')[0] for r in pn], ['MD2AAA'])

    def test_old_readers_by_position(self):
        """ The 2.127.99 BBS readers of bbs_get_fwdPaths take columns 0..10 by position; a 12th does not hurt. """
        row = tuple(self.old.bbs_get_fwdPaths(self.db)[0])
        self.assertEqual(row[:4], ('MD2AAA>MD5DST', 'MD5DST', 'MD2AAA', 2))
        self.assertEqual(row[11], '2026-12-10 10:00:00')


class TestPlaceholders(unittest.TestCase):

    def test_mysql(self):
        db, fake = make_mysql_db(case=self, result=[])
        db.__dict__['_fwd_pn_have'] = True
        db._fwd_paths_insert(at(WAY_A, T1), 'P')
        db.bbs_get_fwdPaths_lowHop(DEST, pn_since='2026-11-01 00:00:00')
        db.bbs_get_fwdPaths_mostCurrent(DEST, pn_since=datetime(2026, 11, 1))
        joined = ' '.join(q for q, _d in fake.queries)
        self.assertIn('GREATEST(COALESCE(`lastPN`, %s), %s)', joined)
        for query, _data in fake.queries:
            self.assertNotIn('MD2AAA', query)
            self.assertNotIn('2026-11-01', query)


if __name__ == '__main__':
    unittest.main()
