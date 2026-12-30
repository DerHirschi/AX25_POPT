"""
R82 (KOORDINATION>DB-52, user wish): guestbook entries kept for good. Column cli_guestbook.pinned with migration
(backup first), the trim spares pinned entries and keep counts only the others, at most GB_PIN_MAX pinned,
gb_pin / gb_list_ex / gb_pinned_total, gb_add for a pinned sysop entry; way back: the frozen 2.127.99 guestbook
code reads and writes a table with the column (its trim also deletes pinned ones - documented, tested here).
The same pin cases run live on MySQL (test_db_mysql_live). All calls and texts are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import importlib.util
import os
import unittest
from unittest import mock

from sql_db.db_guestbook import GB_PIN_MAX
from db_fixtures import _bare_database, make_memory_db, make_mysql_db, make_sqlite_backend
from test_db_guestbook import ts

_OLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'old_db', 'v2_127_99', 'db_guestbook_2127_99.py')


def _old():
    spec = importlib.util.spec_from_file_location('db_guestbook_2127_99', _OLD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def texts(db):
    return [r[3] for r in db.gb_list_ex(500)]


class PinCases:
    """ Needs self.db (SQL_Database) without the table cli_guestbook. """

    def test_pin_unpin_and_list_ex(self):
        a = self.db.gb_add('MD1ABC', 'a', ts(0))
        b = self.db.gb_add('MD2ABC', 'b', ts(1))
        self.assertEqual(self.db.gb_list_ex(5), [(b, '2026-12-21 10:01:00', 'MD2ABC', 'b', False),
                                                 (a, '2026-12-21 10:00:00', 'MD1ABC', 'a', False)])
        self.assertTrue(self.db.gb_pin(a, True))
        self.assertTrue(self.db.gb_pin(a, True))                       # again: still True, nothing else
        self.assertEqual([r[4] for r in self.db.gb_list_ex(5)], [False, True])
        self.assertEqual(self.db.gb_pinned_total(), 1)
        self.assertEqual(len(self.db.gb_list(5)[0]), 4)                # gb_list keeps its 4-tuple
        self.assertTrue(self.db.gb_pin(a, False))
        self.assertEqual(self.db.gb_pinned_total(), 0)
        self.assertFalse(self.db.gb_pin(a + b + 100, True))           # unknown id

    def test_trim_spares_pinned_and_keep_counts_the_others(self):
        old = self.db.gb_add('MD1ABC', 'old', ts(0))
        self.assertTrue(self.db.gb_pin(old, True))
        for n in range(1, 8):
            self.db.gb_add('MD1ABC', f'm{n}', ts(n), keep=3)
        self.assertEqual(texts(self.db), ['m7', 'm6', 'm5', 'old'])     # 3 running + the pinned one
        self.assertEqual(self.db.gb_total(), 4)
        self.assertTrue(self.db.gb_pin(old, False))                    # counter test: unpinned, trimmed next time
        self.db.gb_add('MD1ABC', 'm8', ts(8), keep=3)
        self.assertEqual(texts(self.db), ['m8', 'm7', 'm6'])

    def test_pin_limit(self):
        ids = [self.db.gb_add('MD1ABC', f'p{n}', ts(n), keep=0) for n in range(GB_PIN_MAX + 1)]
        for i in ids[:GB_PIN_MAX]:
            self.assertTrue(self.db.gb_pin(i, True))
        self.assertFalse(self.db.gb_pin(ids[-1], True))               # the 51st
        self.assertEqual(self.db.gb_pinned_total(), GB_PIN_MAX)
        with self.assertRaises(ValueError):
            self.db.gb_add('MD9SYS', 'sysop', ts(99), pinned=True)
        self.assertEqual(self.db.gb_total(), GB_PIN_MAX + 1)          # nothing written
        self.assertTrue(self.db.gb_pin(ids[0], False))
        self.assertTrue(self.db.gb_pin(ids[-1], True))                # room again

    def test_sysop_entry_pinned_at_once(self):
        new = self.db.gb_add('md9sys', 'welcome', ts(0), pinned=True)
        for n in range(1, 5):
            self.db.gb_add('MD1ABC', f'm{n}', ts(n), keep=2)
        self.assertEqual(texts(self.db), ['m4', 'm3', 'welcome'])
        self.assertEqual(self.db.gb_list_ex(5)[-1][:3:2] + self.db.gb_list_ex(5)[-1][4:], (new, 'MD9SYS', True))

    def test_delete_pinned(self):
        a = self.db.gb_add('MD1ABC', 'a', ts(0), pinned=True)
        self.assertTrue(self.db.gb_delete(a))
        self.assertEqual(self.db.gb_pinned_total(), 0)


class TestPinSQLite(PinCases, unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)


def old_table_db():
    backend = make_sqlite_backend(with_tables=False)
    backend.conn.execute(_old().SQLITE_CREATE_GUESTBOOK_TAB)
    backend.conn.execute("INSERT INTO cli_guestbook (ts, `call`, text) VALUES ('2026-12-01 10:00:00', 'MD1ABC', 'x');")
    backend.conn.commit()
    return backend, _bare_database(backend, mysql=False)


class TestMigration(unittest.TestCase):

    def test_old_table_gets_the_column_after_the_backup(self):
        backend, db = old_table_db()
        with mock.patch.object(db, '_before_migration', wraps=db._before_migration) as spy, \
                self.assertLogs('PoPT', 'INFO'):
            self.assertEqual(db.gb_total(), 1)                         # first use migrates
        spy.assert_called_once_with('cli_guestbook.pinned')
        cols = [r[1] for r in backend.conn.execute("PRAGMA table_info(cli_guestbook);")]
        self.assertEqual(cols, ['id', 'ts', 'call', 'text', 'pinned'])
        self.assertEqual(db.gb_list_ex(5)[0][3:], ('x', False))       # old row: DEFAULT 0
        self.assertEqual(db.gb_migrate_columns(), [])                  # second call: nothing
        self.assertTrue(db.gb_pin(db.gb_list_ex(5)[0][0], True))

    def test_no_backup_no_column_guestbook_works_on(self):
        backend, db = old_table_db()
        with mock.patch.object(db, '_before_migration', return_value=False), self.assertLogs('PoPT', 'INFO'):
            self.assertEqual(db.gb_total(), 1)
        cols = [r[1] for r in backend.conn.execute("PRAGMA table_info(cli_guestbook);")]
        self.assertNotIn('pinned', cols)
        for n in range(4):
            db.gb_add('MD1ABC', f'm{n}', ts(n), keep=2)
        self.assertEqual(texts(db), ['m3', 'm2'])
        self.assertEqual([r[4] for r in db.gb_list_ex(5)], [False, False])
        self.assertFalse(db.gb_pin(db.gb_list_ex(5)[0][0], True))
        self.assertEqual(db.gb_pinned_total(), 0)
        with self.assertRaises(ValueError):
            db.gb_add('MD9SYS', 'x', ts(9), pinned=True)


class TestDowngrade_2_127_99(unittest.TestCase):
    """ A table written now (with pinned entries) used by the frozen 2.127.99 guestbook code. """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.keep = self.db.gb_add('MD9SYS', 'kept', ts(0), pinned=True)
        for n in range(1, 4):
            self.db.gb_add('MD1ABC', f'm{n}', ts(n))
        self.old = _old().GuestbookDBMixin

    def test_old_code_reads_and_writes(self):
        rows = self.old.gb_list(self.db, 10)
        self.assertEqual([r[3] for r in rows], ['m3', 'm2', 'm1', 'kept'])
        self.assertTrue(all(len(r) == 4 for r in rows))
        new = self.old.gb_add(self.db, 'MD2ABC', 'from old', ts(5), 0)
        self.assertTrue(new)
        self.assertEqual(self.old.gb_total(self.db), 5)
        self.assertEqual(self.old.gb_count(self.db, 'MD2ABC', ts(0)), 1)
        self.assertTrue(self.old.gb_delete(self.db, new))
        self.assertEqual(self.db.gb_list_ex(10)[-1][3:], ('kept', True))  # back in the new code: pin kept

    def test_old_trim_deletes_pinned_documented(self):
        self.old.gb_add(self.db, 'MD2ABC', 'm4', ts(4), 2)
        self.assertEqual(texts(self.db), ['m4', 'm3'])                 # 2.127.99 counts and trims the pinned one


class TestPinMySQLPlaceholders(unittest.TestCase):

    def test_placeholders(self):
        db, fake = make_mysql_db(case=self, result=[(1, '2026-12-21 10:00:00', 'MD1ABC', 'x', 1)])
        db._gb_ready = True
        db._gb_pin_have = True
        db.gb_pin(1, False)
        db.gb_list_ex(3)
        for query, data in fake.queries:
            self.assertNotIn('MD1ABC', query)
            self.assertNotIn("'1'", query)


class TestPinDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertFalse(db.gb_pin(1, True))
        self.assertEqual(db.gb_list_ex(5), [])
        self.assertIsNone(db.gb_pinned_total())
        self.assertIsNone(db.gb_add('MD1ABC', 'x', ts(0), pinned=True))


if __name__ == '__main__':
    unittest.main()
