"""
Data plan S7: neutral export / import (sql_db/db_export.py) on SQLite; the MySQL side runs live in
test_db_mysql_live (TestExportLive, skipped without a test server). Invented data only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock

from sql_db import db_export
from sql_db.db_main import popt_schema
from sql_db.db_export import (MANIFEST, _ddl_guard, check_mysql, export_neutral, import_neutral, list_exports,
                              verify_export)
from test_db_maint_all_groups import T0, dump, fill, open_db

NOW = datetime(2026, 12, 22, 3, 30)
EXTRA = (
    "CREATE TABLE t_auto (id INTEGER PRIMARY KEY AUTOINCREMENT, v BLOB, f REAL, s TEXT);",
    "CREATE TABLE t_norowid (a TEXT, b INTEGER, c TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;",
    "CREATE TABLE t_nopk (x TEXT, y INTEGER);",
    "CREATE INDEX idx_t_nopk_y ON t_nopk (y);",
)


def extra_schema():
    """ PoPT's tables plus the extra test tables (an import creates only tables of its schema) """
    return dict(popt_schema(False), t_auto=[EXTRA[0]], t_norowid=[EXTRA[1]], t_nopk=[EXTRA[2], EXTRA[3]])


def connect(path):
    return sqlite3.connect(path, check_same_thread=False, timeout=10)


def add_extra(path):
    """ tables PoPT does not have: AUTOINCREMENT with a gap at the top, WITHOUT ROWID, no primary key """
    conn = connect(path)
    try:
        for stmt in EXTRA:
            conn.execute(stmt)
        for n in range(1, 21):
            conn.execute("INSERT INTO t_auto (v, f, s) VALUES (?, ?, ?);",
                         (bytes(range(n)) + b'\x00\xff', n / 3, 'Grüße ' * n if n % 4 else None))
        conn.execute("DELETE FROM t_auto WHERE id > 17;")          # sqlite_sequence 20, highest id 17
        conn.executemany("INSERT INTO t_norowid VALUES (?, ?, ?);",
                         [(f'MD{n % 3}AB', n, 'x' * n) for n in range(30)])
        conn.executemany("INSERT INTO t_nopk VALUES (?, ?);", [('dup', 1)] * 3 + [(None, n) for n in range(25)])
        conn.commit()
    finally:
        conn.close()


def seq(path, table):
    conn = connect(path)
    try:
        row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?;", (table,)).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


class ExportBase(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_export_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.out = os.path.join(self.dir, 'export')
        self.db = open_db(self.path)
        self.addCleanup(self.db.close_db)
        fill(self.db)

    def export(self, path=None, **kw):
        conn = connect(path or self.path)
        try:
            kw.setdefault('now', NOW)
            return export_neutral(conn, False, self.out, **kw)
        finally:
            conn.close()

    def import_into(self, target, src, mode='create', **kw):
        conn = connect(target)
        try:
            return import_neutral(conn, False, src, mode, **kw)
        finally:
            conn.close()

    def new_target(self):
        target = os.path.join(self.dir, f'target_{len(os.listdir(self.dir))}')
        connect(target).close()
        return target


class TestRoundTrip(ExportBase):

    def test_round_trip_identical(self):
        add_extra(self.path)
        res = self.export(chunk=7)                  # many portions per table
        self.assertTrue(res.ok, res)
        self.assertEqual(os.path.basename(res.file), 'popt_db_export_20261222-033000')
        target = self.new_target()
        self.assertEqual(self.import_into(target, res.file).reason, 'unknown_tables')     # not PoPT's tables
        self.assertEqual(dump(target), {})
        back = self.import_into(target, res.file, chunk=5, schema=extra_schema())
        self.assertTrue(back.ok, back)
        self.assertTrue(back.details['checksum'])
        self.assertEqual(dump(target), dump(self.path))
        self.assertEqual(seq(target, 't_auto'), 20)         # counter kept above the highest id (BID!)
        self.assertEqual(seq(target, 'pms_in_msg'), seq(self.path, 'pms_in_msg'))
        conn = connect(target)
        try:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index';")}
            self.assertIn('idx_t_nopk_y', names)
            self.assertIn('idx_pmsin_flag', names)
            self.assertEqual(conn.execute("PRAGMA integrity_check;").fetchone()[0], 'ok')
        finally:
            conn.close()

    def test_popt_runs_on_the_imported_file(self):
        res = self.export()
        target = self.new_target()
        self.assertTrue(self.import_into(target, res.file).ok)
        db = open_db(target)
        self.addCleanup(db.close_db)
        self.assertEqual(db.bbs_hold_counts()[0], 19)
        self.assertEqual(db.bbs_hold_log_list(1)[0][3], 'discard')
        self.assertEqual(len(db.net_station_get([f'MD{n % 9}N{n:02d}' for n in range(50)])), 50)
        before = db._send_query("SELECT MAX(MSGID) FROM pms_in_msg;")[0][0]
        db.bbs_insert_msg_fm_fwd({
            'bid_mid': 'C00001MD1BBS', 'sender': 'MD1ABC', 'sender_bbs': 'MD1BBS', 'flag': '$', 'message_type': 'P',
            'recipient_bbs': 'MD3BBS', 'receiver': 'MD3XYZ', 'subject': 's', 'path': [], 'msg': b'x', 'header': b'',
            'message_size': 1, 'time': '2026-12-22 02:00:00', 'fwd_path': []})
        self.assertEqual(db._send_query("SELECT MAX(MSGID) FROM pms_in_msg;")[0][0], before + 1)

    def test_snapshot_while_popt_writes(self):
        stop, written = threading.Event(), [0]

        def writer():
            conn = connect(self.path)
            try:
                while not stop.is_set():
                    conn.execute("INSERT INTO net_seen_day (day, callsign, src, port_id, n, first_ts, last_ts) "
                                 "VALUES ('2026-12-23', 'MD1W', 'MH', ?, 1, ?, ?);", (written[0], T0, T0))
                    written[0] += 1     # counted before the commit: a row the snapshot sees is always counted
                    conn.commit()
            finally:
                conn.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            first = []                              # rows written when the export asked the first time
            res = self.export(chunk=3, pause=0.002, should_stop=lambda: first.append(written[0]) or False)
        finally:
            stop.set()
            t.join(30)
        self.assertTrue(res.ok, res)
        self.assertGreater(written[0], 0)
        with open(os.path.join(res.file, MANIFEST)) as f:
            manifest = json.load(f)
        rows = manifest['tables']['net_seen_day']['rows']
        self.assertLessEqual(rows, 50 + first[0])   # rows written after the snapshot are not in the export
        self.assertGreater(written[0], first[0])
        target = self.new_target()
        back = self.import_into(target, res.file)
        self.assertTrue(back.ok, back)
        conn = connect(target)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM net_seen_day;").fetchone()[0], rows)
        finally:
            conn.close()

    def test_into_tables_popt_created(self):
        """ mode 'existing': the move between backends (target tables created by PoPT, empty) """
        res = self.export()
        target = os.path.join(self.dir, 'popt_new')
        open_db(target).close_db()
        back = self.import_into(target, res.file, 'existing')
        self.assertTrue(back.ok, back)
        self.assertEqual(dump(target), dump(self.path))
        again = self.import_into(target, res.file, 'existing')
        self.assertEqual((again.ok, again.reason), (False, 'not_empty'))
        self.assertIn('pms_in_msg', again.details['tables'])

    def test_files_private(self):
        res = self.export()
        self.assertEqual(stat.S_IMODE(os.stat(res.file).st_mode), 0o700)
        for name in os.listdir(res.file):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(res.file, name)).st_mode), 0o600, name)


class TestRefusals(ExportBase):

    def test_create_refuses_existing_tables(self):
        res = self.export()
        before = dump(self.path)
        back = self.import_into(self.path, res.file)
        self.assertEqual((back.ok, back.reason), (False, 'not_empty'))
        self.assertEqual(dump(self.path), before)

    def test_existing_refuses_missing_table_and_column(self):
        add_extra(self.path)
        res = self.export()
        target = os.path.join(self.dir, 'popt_new')
        open_db(target).close_db()
        back = self.import_into(target, res.file, 'existing')
        self.assertEqual((back.ok, back.reason), (False, 'columns'))
        self.assertEqual(sorted(back.details['missing_tables']), ['t_auto', 't_nopk', 't_norowid'])
        conn = connect(target)
        conn.execute("CREATE TABLE t_auto (id INTEGER PRIMARY KEY AUTOINCREMENT, v BLOB);")  # no f, s
        conn.execute("CREATE TABLE t_norowid (a TEXT, b INTEGER, c TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;")
        conn.execute("CREATE TABLE t_nopk (x TEXT, y INTEGER);")
        conn.commit()
        conn.close()
        back = self.import_into(target, res.file, 'existing')
        self.assertEqual((back.ok, back.reason, back.details['columns']), (False, 'columns', ['f', 's']))
        self.assertEqual(connect(target).execute("SELECT COUNT(*) FROM pms_in_msg;").fetchone()[0], 0)

    def test_create_from_the_other_backend(self):
        """ mode create uses the target's own DDL: an export of the other backend works the same """
        res = self.export()
        path = os.path.join(res.file, MANIFEST)
        with open(path) as f:
            manifest = json.load(f)
        manifest['backend'] = 'mysql'
        with open(path, 'w') as f:
            json.dump(manifest, f)
        target = self.new_target()
        back = self.import_into(target, res.file)
        self.assertEqual((back.ok, back.details['checksum']), (True, False))
        self.assertEqual(dump(target), dump(self.path))

    def test_damaged_export_is_refused(self):
        res = self.export()
        self.assertTrue(verify_export(res.file).ok)
        path = os.path.join(res.file, 'pms_in_msg.jsonl.gz')
        with gzip.open(path, 'rb') as f:
            lines = f.readlines()
        with gzip.open(path, 'wb') as f:
            f.writelines(lines[:-1])                # one mail lost
        check = verify_export(res.file)
        self.assertFalse(check.ok)
        self.assertTrue(any(m.startswith('pms_in_msg:') for m in check.details['messages']))
        target = self.new_target()
        back = self.import_into(target, res.file)
        self.assertEqual((back.ok, back.reason), (False, 'check_failed'))
        self.assertNotIn('undone', back.details)    # refused before anything was written
        self.assertEqual(dump(target), {})          # nothing created
        with open(path, 'wb') as f:
            f.write(b'not gzip')
        self.assertFalse(verify_export(res.file).ok)
        os.remove(os.path.join(res.file, MANIFEST))
        self.assertEqual(verify_export(res.file).reason, 'check_failed')

    def test_stop_and_time_limit_leave_nothing(self):
        res = self.export(should_stop=lambda: True)
        self.assertEqual((res.ok, res.reason, res.level), (False, 'stopped', 'info'))
        self.assertEqual(os.listdir(self.out), [])
        res = self.export(max_seconds=1e-9)
        self.assertEqual((res.ok, res.reason, res.level), (False, 'too_long', 'warn'))
        self.assertEqual(os.listdir(self.out), [])

    def test_failed_import_is_undone(self):
        res = self.export()
        target = self.new_target()
        calls = []
        back = self.import_into(target, res.file, chunk=2, should_stop=lambda: calls.append(1) or len(calls) > 9)
        self.assertEqual((back.ok, back.reason, back.details['undone']), (False, 'stopped', True))
        self.assertEqual(dump(target), {})          # mode create: no table left
        target = os.path.join(self.dir, 'popt_new')
        open_db(target).close_db()
        calls.clear()
        back = self.import_into(target, res.file, 'existing', chunk=2,
                                should_stop=lambda: calls.append(1) or len(calls) > 9)
        self.assertEqual((back.ok, back.reason), (False, 'stopped'))
        self.assertEqual(seq(target, 'pms_in_msg'), None)
        conn = connect(target)
        try:
            self.assertEqual(sum(conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                                 for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
                                 .fetchall()), 0)
        finally:
            conn.close()

    def test_not_innodb_refused(self):
        with mock.patch.object(db_export._Dialect, 'engines', return_value={'a': 'InnoDB', 'b': 'MyISAM'}):
            res = self.export()
        self.assertEqual((res.ok, res.reason, res.details['tables']), (False, 'not_innodb', ['b']))
        self.assertEqual(os.listdir(self.out), [])

    def test_no_space(self):
        with mock.patch.object(db_export.shutil, 'disk_usage', return_value=mock.Mock(free=10)):
            res = self.export()
        self.assertEqual((res.ok, res.reason), (False, 'no_space'))

    def test_unknown_mode(self):
        res = self.export()
        with self.assertRaises(ValueError):
            self.import_into(self.new_target(), res.file, 'replace')


class TestDdlGuard(unittest.TestCase):
    """ The guard of mode create leaves the connection usable (Python 3.8 took set_authorizer(None) as the
        authorizer: every import of mode create failed with "not authorized"). """

    def check(self):
        conn = sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        with _ddl_guard(conn, False):
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("CREATE VIEW v AS SELECT 1;")
            conn.execute("CREATE TABLE t (a INTEGER);")
        conn.execute("INSERT INTO t VALUES (1);")
        conn.execute("CREATE VIEW v AS SELECT a FROM t;")                # allowed again after the guard
        self.assertEqual(conn.execute("SELECT * FROM v;").fetchall(), [(1,)])

    def test_connection_usable_after_the_guard(self):
        self.check()

    def test_older_python_branch(self):
        with mock.patch('sql_db.db_export.sys') as fake:
            fake.version_info = (3, 8, 10)
            self.check()

    def test_python_3_8_gets_an_allow_all_authorizer_not_none(self):
        conn = mock.Mock()
        with mock.patch('sql_db.db_export.sys') as fake:
            fake.version_info = (3, 8, 10)
            with _ddl_guard(conn, False):
                pass
        last = conn.set_authorizer.call_args[0][0]
        self.assertTrue(callable(last))
        self.assertEqual(last(sqlite3.SQLITE_INSERT, 't', None, 'main', None), sqlite3.SQLITE_OK)


class TestHostileExport(ExportBase):
    """ SECURITY>DB-1: an export from elsewhere must not run or read anything but its own tables """

    def setUp(self):
        super().setUp()
        res = self.export()
        self.src = res.file
        self.mpath = os.path.join(self.src, MANIFEST)
        with open(self.mpath) as f:
            self.manifest = json.load(f)
        self.evil = os.path.join(self.dir, 'evil.db')

    def save(self):
        with open(self.mpath, 'w') as f:
            json.dump(self.manifest, f)

    def refused(self, text_part=''):
        check = verify_export(self.src)
        self.assertEqual((check.ok, check.reason), (False, 'check_failed'))
        if text_part:
            self.assertIn(text_part, ' '.join(check.details['messages']))
        target = self.new_target()
        back = self.import_into(target, self.src)
        self.assertEqual((back.ok, back.reason), (False, 'check_failed'))
        self.assertEqual(dump(target), {})
        self.assertFalse(os.path.exists(self.evil))

    def set_ddl(self, *stmts, table='gb_dummy'):
        spec = self.manifest['tables']['cli_guestbook']
        spec['ddl'] = list(stmts)
        self.save()

    def test_attach_trigger_and_more_refused(self):
        evil = self.evil.replace("'", "''")
        create = self.manifest['tables']['cli_guestbook']['ddl'][0]
        for stmts, word in (
                ([f"ATTACH DATABASE '{evil}' AS x;"], 'ATTACH'),
                ([create, f"ATTACH DATABASE '{evil}' AS x;"], 'ATTACH'),
                ([create.rstrip(';') + f"; ATTACH DATABASE '{evil}' AS x;"], 'more than one statement'),
                ([create, "CREATE TRIGGER tr AFTER INSERT ON cli_guestbook BEGIN DELETE FROM pms_in_msg; END;"],
                 'more than one statement'),
                ([create, "CREATE TRIGGER tr AFTER INSERT ON cli_guestbook BEGIN SELECT 1 END"], 'TRIGGER'),
                (["CREATE TABLE cli_guestbook2 (x INTEGER);"], 'CREATE TABLE'),
                ([create, "CREATE INDEX i ON pms_in_msg (BID);"], 'CREATE INDEX'),
                (["CREATE TABLE pms_in_msg (x INTEGER);"], 'CREATE TABLE'),
                (["CREATE TEMP TABLE cli_guestbook (x INTEGER);"], 'CREATE TABLE'),
                (["CREATE TABLE cli_guestbook (x INTEGER) -- c"], 'comment'),
                (["CREATE TABLE cli_guestbook AS SELECT * FROM pms_in_msg;"], 'SELECT'),
                (["CREATE VIEW cli_guestbook AS SELECT 1;"], 'VIEW')):
            with self.subTest(stmts=stmts):
                self.set_ddl(*stmts)
                self.refused(word)

    def test_names_and_types_refused(self):
        spec = self.manifest['tables'].pop('cli_guestbook')
        for name in ('../../etc/x', '/abs', 'a b', 'x' * 65):
            with self.subTest(name=name):
                self.manifest['tables'][name] = spec
                self.save()
                self.refused('table name')
                del self.manifest['tables'][name]
        self.manifest['tables']['cli_guestbook'] = spec
        for key, value in (('columns', ['ok', 'x;y']), ('columns', []), ('rows', -1), ('rows', True),
                           ('sha256', 'abc'), ('primary_key', ['nope']), ('auto_increment', 'x'), ('ddl', 'x')):
            with self.subTest(key=key, value=value):
                old = spec[key]
                spec[key] = value
                self.save()
                self.refused()
                spec[key] = old

    def test_broken_manifest_is_a_result(self):
        for content in (b'{', b'[]', b'\xff\xfe', b'{"format": "popt-neutral-1"}'):
            with self.subTest(content=content):
                with open(self.mpath, 'wb') as f:
                    f.write(content)
                self.refused()

    def test_size_limits(self):
        with mock.patch.object(db_export, 'MANIFEST_MAX_BYTES', 100):
            self.refused('manifest too large')
        with mock.patch.object(db_export, 'LINE_MAX_BYTES', 50):
            self.refused('line longer')

    def test_manifest_ddl_is_never_run(self):
        """ even if _check_ddl let it through, the import creates tables with PoPT's own DDL only """
        evil = self.evil.replace("'", "''")
        create = self.manifest['tables']['cli_guestbook']['ddl'][0]
        self.set_ddl(create, f"ATTACH DATABASE '{evil}' AS x;")
        target = self.new_target()
        with mock.patch.object(db_export, '_check_ddl'):
            self.assertTrue(verify_export(self.src).ok)
            back = self.import_into(target, self.src)
        self.assertTrue(back.ok, back)
        self.assertFalse(os.path.exists(self.evil))

    def test_authorizer_behind_the_schema(self):
        """ second line: SQLite refuses ATTACH, triggers and views while the import creates tables """
        evil = self.evil.replace("'", "''")
        for bad in (f"ATTACH DATABASE '{evil}' AS x;",
                    "CREATE TRIGGER tr AFTER INSERT ON cli_guestbook BEGIN DELETE FROM pms_in_msg; END;",
                    "CREATE VIEW v AS SELECT 1;", "PRAGMA writable_schema=1;"):
            with self.subTest(bad=bad):
                schema = popt_schema(False)
                schema['cli_guestbook'] = schema['cli_guestbook'] + [bad]
                target = self.new_target()
                back = self.import_into(target, self.src, schema=schema)
                self.assertEqual((back.ok, back.reason, back.details['undone']), (False, 'error', True))
                self.assertFalse(os.path.exists(self.evil))
                self.assertEqual(dump(target), {})

    def test_unknown_table_refused(self):
        add_extra(self.path)
        res = self.export(now=datetime(2026, 12, 22, 4, 0))
        target = self.new_target()
        back = self.import_into(target, res.file)
        self.assertEqual((back.ok, back.reason, sorted(back.details['tables'])),
                         (False, 'unknown_tables', ['t_auto', 't_nopk', 't_norowid']))
        self.assertEqual(dump(target), {})

    def test_row_not_fitting_the_columns(self):
        path = os.path.join(self.src, 'cli_guestbook.jsonl.gz')
        line = b'[1]\n'
        with gzip.open(path, 'wb') as f:
            f.write(line)
        spec = self.manifest['tables']['cli_guestbook']
        spec['rows'], spec['sha256'] = 1, hashlib.sha256(line).hexdigest()
        self.save()
        target = self.new_target()
        back = self.import_into(target, self.src)
        self.assertEqual((back.ok, back.reason, back.details['undone']), (False, 'error', True))
        self.assertEqual(dump(target), {})

    def test_ddl_of_popt_accepted(self):
        db_export._check_ddl("CREATE TABLE `t` (`a` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
                             "`drop` TEXT DEFAULT 'select; drop', KEY `k` (`a`) USING BTREE) ENGINE=InnoDB "
                             "DEFAULT CHARSET=utf8mb4;", 't', True, True)
        db_export._check_ddl('CREATE UNIQUE INDEX IF NOT EXISTS idx_t ON t (a);', 't', False, False)
        with self.assertRaises(db_export._CheckError):
            db_export._check_ddl("CREATE TABLE t (a INT) ENGINE=MyISAM;", 't', True, True)
        with self.assertRaises(db_export._CheckError):
            db_export._check_ddl("CREATE TABLE t (a INT) DATA DIRECTORY='/tmp';", 't', True, True)

    def test_export_target_not_usable_is_a_result(self):
        blocker = os.path.join(self.dir, 'a_file')
        open(blocker, 'w').close()
        conn = connect(self.path)
        try:
            res = export_neutral(conn, False, blocker, now=NOW)
        finally:
            conn.close()
        self.assertEqual((res.ok, res.reason), (False, 'error'))


class TestRotation(ExportBase):

    def test_rotation_and_leftovers(self):
        os.makedirs(os.path.join(self.out, 'popt_db_export_20261201-033000.part'))
        os.makedirs(os.path.join(self.out, 'other'))
        for day in range(15, 23):
            res = self.export(now=datetime(2026, 12, day, 3, 30), keep_daily=3, keep_weekly=0)
            self.assertTrue(res.ok, res)
        self.assertEqual([p.strftime('%d') for p, _ in list_exports(self.out)], ['22', '21', '20'])
        self.assertEqual(sorted(os.listdir(self.out)), ['other', 'popt_db_export_20261220-033000',
                                                        'popt_db_export_20261221-033000',
                                                        'popt_db_export_20261222-033000'])


    def test_export_that_cannot_be_removed_is_a_warning(self):
        """ CLEANUP>CORE-11 for the exports: the folder stays, reported with count and reason, level warn. """
        first = self.export(now=datetime(2026, 12, 20, 3, 30))
        real = shutil.rmtree

        def rmtree(path, *a, **kw):
            if path == first.file:
                exc = PermissionError(13, 'Permission denied', path)
                if 'onexc' in kw:
                    kw['onexc'](os.unlink, path, exc)
                else:
                    kw['onerror'](os.unlink, path, (PermissionError, exc, None))
                return
            real(path, *a, **kw)
        with mock.patch('sql_db.db_export.shutil.rmtree', side_effect=rmtree):
            res = self.export(now=datetime(2026, 12, 22, 3, 30), keep_daily=1, keep_weekly=0)
        self.assertTrue(res.ok, res)
        self.assertEqual(res.details['removed'], [])
        self.assertEqual((res.details['rotate_failed'], res.level), (1, 'warn'))
        self.assertEqual(res.details['rotate_error'], os.path.basename(first.file) + ': Permission denied')
        self.assertTrue(os.path.isdir(first.file))

class TestMysqlMaintMixin(ExportBase):

    def test_sqlite_gives_none(self):
        self.assertIsNone(self.db.mysql_export(self.out))
        self.assertIsNone(self.db.mysql_check())
        self.assertFalse(os.path.exists(self.out))

    def test_failure_inside_is_a_result(self):
        self.db.MYSQL = True
        with mock.patch.object(type(self.db), '_mysql_maint_connection', return_value=mock.Mock()), \
                mock.patch.object(db_export, 'export_neutral', side_effect=OSError('disk gone')):
            res = self.db.mysql_export(self.out)
        self.assertEqual((res.ok, res.reason), (False, 'error'))

    def test_connection_failure_is_a_result(self):
        self.db.MYSQL = True
        with mock.patch.object(type(self.db), '_mysql_maint_connection', side_effect=OSError('refused')):
            res = self.db.mysql_export(self.out)
            self.assertEqual((res.ok, res.action, res.reason), (False, 'export', 'error'))
            self.assertEqual(self.db.mysql_check().reason, 'error')


class FakeCursor:
    def __init__(self, rows):
        self.rows, self.query = rows, None

    def execute(self, query, data=None):
        self.query = query

    def fetchall(self):
        if self.query.startswith('SHOW FULL TABLES'):
            return [(t,) for t in sorted(self.rows)]
        return self.rows[self.query.split('`')[1]]

    def close(self):
        pass


class TestCheckMysql(unittest.TestCase):

    def conn(self, rows):
        fake = mock.Mock()
        fake.cursor.side_effect = lambda: FakeCursor(rows)
        return fake

    def test_ok_and_damage(self):
        ok = [('popt_db.a', 'check', 'status', 'OK')]
        res = check_mysql(self.conn({'a': ok, 'b': ok}))
        self.assertTrue(res.ok, res)
        bad = [('popt_db.b', 'check', 'warning', 'Table is marked as crashed'),
               ('popt_db.b', 'check', 'status', 'Operation failed')]
        res = check_mysql(self.conn({'a': ok, 'b': bad}))
        self.assertEqual((res.ok, res.reason, res.level), (False, 'check_failed', 'alarm'))
        self.assertEqual(len(res.details['messages']), 2)

    def test_error(self):
        fake = mock.Mock()
        fake.cursor.side_effect = OSError('gone')
        self.assertEqual(check_mysql(fake).reason, 'error')


if __name__ == '__main__':
    unittest.main()
