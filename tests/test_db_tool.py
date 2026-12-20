"""Tests for tools/popt_dbtool.py (data plan S3): every command on a generated database, dry run by default,
restore/vacuum refused while the database is open, output without table content."""
import contextlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import popt_dbtool  # noqa: E402

from sql_db import db_maint  # noqa: E402
from tests.test_db_maint import make_db, rows  # noqa: E402


class TestDbTool(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_dbtool_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'popt_db')
        self.bak = os.path.join(self.dir, 'backup', 'db')
        make_db(self.path)

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = popt_dbtool.main(['--db', self.path] + list(argv))
        return code, out.getvalue()

    def open_like_popt(self):
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("SELECT COUNT(*) FROM UserDB").fetchone()
        self.addCleanup(conn.close)

    def test_info(self):
        code, out = self.run_tool('info')
        self.assertEqual(code, 0)
        self.assertRegex(out, r'PortStatistic\s+2000')
        self.assertRegex(out, r'UserDB\s+10')
        self.assertIn('in use        no', out)
        self.assertNotIn('MD1ABC', out)                     # names only, never content
        self.assertNotIn('Op1', out)
        self.assertIn('backups       0', out)
        self.assertRegex(self.run_tool('info', '--no-rows')[1], r'UserDB\s+-')

    def test_check(self):
        self.assertEqual(self.run_tool('check')[0], 0)
        code, out = self.run_tool('check', '--full')
        self.assertEqual(code, 0)
        self.assertIn('integrity_check: ok', out)

    def test_backup_dry_run_then_apply(self):
        code, out = self.run_tool('backup')
        self.assertEqual(code, 0)
        self.assertIn('dry run', out)
        self.assertFalse(os.path.exists(self.bak))
        self.open_like_popt()                               # online backup works while PoPT runs
        code, out = self.run_tool('backup', '--apply')
        self.assertEqual(code, 0, out)
        self.assertEqual(len(db_maint.list_backups(self.bak)), 1)
        self.assertIn('backup: ok', out)

    def test_restore_and_vacuum_refused_while_open(self):
        self.run_tool('backup', '--apply')
        source = db_maint.list_backups(self.bak)[0][1]
        self.open_like_popt()
        for argv in (('restore', source, '--apply'), ('vacuum', '--force', '--apply'), ('restore', source)):
            code, out = self.run_tool(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn('refused', out)
        self.assertEqual(db_maint.list_backups(self.bak, 'before_restore'), [])

    def test_restore(self):
        self.run_tool('backup', '--apply')
        source = db_maint.list_backups(self.bak)[0][1]
        conn = sqlite3.connect(self.path)
        conn.execute("DELETE FROM PortStatistic")
        conn.commit()
        conn.close()
        code, out = self.run_tool('restore', source)
        self.assertEqual(code, 0)
        self.assertIn('dry run', out)
        self.assertEqual(rows(self.path), 0)
        code, out = self.run_tool('restore', source, '--apply')
        self.assertEqual(code, 0, out)
        self.assertEqual(rows(self.path), 2000)
        self.assertIn('previous state kept', out)
        self.assertEqual(len(db_maint.list_backups(self.bak, 'before_restore')), 1)

    def test_vacuum(self):
        code, out = self.run_tool('vacuum', '--apply')
        self.assertEqual(code, 0)
        self.assertIn('not_needed', out)
        conn = sqlite3.connect(self.path)
        conn.execute("DELETE FROM PortStatistic WHERE port_id <> 0")
        conn.commit()
        conn.close()
        size = db_maint.db_size(self.path)
        code, out = self.run_tool('vacuum')
        self.assertIn('would run', out)
        self.assertEqual(db_maint.db_size(self.path), size)
        code, out = self.run_tool('vacuum', '--apply')
        self.assertEqual(code, 0, out)
        self.assertLess(db_maint.db_size(self.path), size)

    def test_missing_database_not_created(self):
        missing = os.path.join(self.dir, 'none')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(popt_dbtool.main(['--db', missing, 'info']), 2)
        self.assertFalse(os.path.exists(missing))

    def test_default_paths(self):
        args = popt_dbtool.build_parser().parse_args(['info'])
        self.assertIsNone(args.db)
        self.assertTrue(os.path.isabs(popt_dbtool._default_db()))
        self.assertTrue(popt_dbtool._default_db().startswith(popt_dbtool._ROOT))


if __name__ == '__main__':
    unittest.main()
