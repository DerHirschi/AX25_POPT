"""
Guestbook of the node CLI (sql_db/db_guestbook.py, CLI>DB-1): table at the first use, add/trim, list order,
count for the flood limit, delete, DB off. The same cases run live on MySQL (test_db_mysql_live).
All calls and texts are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime, timedelta

from sql_db.db_guestbook import GB_TEXT_MAX
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db

T0 = datetime(2026, 12, 21, 10, 0, 0)


def ts(minutes):
    return T0 + timedelta(minutes=minutes)


class GuestbookCases:
    """ Needs self.db (SQL_Database) without the table cli_guestbook. """

    def test_table_at_first_use(self):
        self.assertEqual(self.db.gb_total(), 0)
        self.assertEqual(self.db.gb_list(5), [])

    def test_add_and_list_newest_first(self):
        ids = [self.db.gb_add('md1abc', f'hello {n}', ts(n)) for n in range(3)]
        self.assertTrue(all(isinstance(i, int) and i > 0 for i in ids))
        got = self.db.gb_list(10)
        self.assertEqual([r[0] for r in got], ids[::-1])
        self.assertEqual(got[0], (ids[2], '2026-12-21 10:02:00', 'MD1ABC', 'hello 2'))
        self.assertEqual(len(self.db.gb_list(2)), 2)
        self.assertEqual(self.db.gb_total(), 3)

    def test_same_second_by_id(self):
        first = self.db.gb_add('MD1ABC', 'a', ts(0))
        second = self.db.gb_add('MD2ABC', 'b', ts(0))
        self.assertEqual([r[0] for r in self.db.gb_list(5)], [second, first])

    def test_add_keeps_the_newest(self):
        for n in range(8):
            self.db.gb_add('MD1ABC', f'm{n}', ts(n), keep=5)
        self.assertEqual(self.db.gb_total(), 5)
        self.assertEqual([r[3] for r in self.db.gb_list(10)], ['m7', 'm6', 'm5', 'm4', 'm3'])
        self.db.gb_add('MD1ABC', 'old', ts(-10), keep=5)            # an older time is trimmed at once
        self.assertEqual([r[3] for r in self.db.gb_list(10)], ['m7', 'm6', 'm5', 'm4', 'm3'])
        self.assertTrue(lock_is_free(self.db))

    def test_count_for_the_flood_limit(self):
        for n, call in enumerate(('MD1ABC', 'MD1ABC', 'MD2ABC', 'MD1ABC')):
            self.db.gb_add(call, 'x', ts(n * 10))
        self.assertEqual(self.db.gb_count('md1abc', ts(10)), 2)
        self.assertEqual(self.db.gb_count('MD1ABC', '2026-12-21 10:00:00'), 3)
        self.assertEqual(self.db.gb_count('MD3ABC', ts(0)), 0)

    def test_delete(self):
        keep, gone = self.db.gb_add('MD1ABC', 'a', ts(0)), self.db.gb_add('MD1ABC', 'b', ts(1))
        self.assertTrue(self.db.gb_delete(gone))
        self.assertFalse(self.db.gb_delete(gone))
        self.assertEqual([r[0] for r in self.db.gb_list(5)], [keep])
        self.assertTrue(lock_is_free(self.db))

    def test_text_cut_and_unicode(self):
        text = 'Grüße aus Ößling – 73 ' + 'x' * 200
        self.db.gb_add('MD1ABC', text, ts(0))
        self.assertEqual(self.db.gb_list(1)[0][3], text[:GB_TEXT_MAX])

    def test_values_are_bound_not_inlined(self):
        evil = "x'); DROP TABLE cli_guestbook; --"
        self.db.gb_add('MD1ABC', evil, ts(0))
        self.assertEqual(self.db.gb_list(1)[0][3], evil)
        self.assertEqual(self.db.gb_total(), 1)

    def test_unreadable_time(self):
        with self.assertRaises(ValueError):
            self.db.gb_add('MD1ABC', 'x', 'yesterday')
        self.assertEqual(self.db.gb_total(), 0)


class TestGuestbookSQLite(GuestbookCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_indexes(self):
        self.db.gb_total()
        names = {r[0] for r in self.db.db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='cli_guestbook';")}
        self.assertTrue({'idx_gb_ts', 'idx_gb_call'} <= names, names)


class TestGuestbookDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db.gb_add('MD1ABC', 'x', T0))
        self.assertEqual(db.gb_list(5), [])
        self.assertIsNone(db.gb_total())
        self.assertIsNone(db.gb_count('MD1ABC', T0))
        self.assertFalse(db.gb_delete(1))


class TestGuestbookMySQLPlaceholders(unittest.TestCase):

    def test_mysql_style(self):
        db, fake = make_mysql_db(case=self, result=[(1, '2026-12-21 10:00:00', 'MD1ABC', 'x')])
        db.gb_add('MD1ABC', 'x', T0, keep=5)
        db.gb_count('MD1ABC', T0)
        db.gb_list(3)
        db.gb_delete(7)
        queries = [q for q, _d in fake.queries]
        self.assertTrue(any(q.startswith('CREATE TABLE IF NOT EXISTS cli_guestbook') and 'utf8mb4' in q
                            for q in queries))
        self.assertTrue(all('`call`' in q for q in queries if 'call' in q and 'cli_guestbook' in q))


if __name__ == '__main__':
    unittest.main()
