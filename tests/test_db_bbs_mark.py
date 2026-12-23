"""User marks of the message center (sql_db/db_bbs_mark.py, PRIO 86, BBS>DB-25). Invented BIDs only.
MarkCases also run against a real server in test_db_mysql_live."""
import sqlite3
import unittest

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from sql_db.db_bbs_mark import MARK_GET_MAX
from sql_db.sql_str import SQL_CREATE_PMS_MARK_TAB
from test_db_bbs_search import put_in

HIDDEN = ('DL',)


def page_bids(db, **kw):
    return [r[1] for r in db.bbs_web_in_page('P', exclude_flags=HIDDEN, **kw)]


class MarkCases:
    """ self.db: SQL_Database with the bbs tables, no mails. """

    def test_set_get_and_remove(self):
        self.assertTrue(self.db.bbs_mark_set('M1', 'I'))
        self.assertTrue(self.db.bbs_mark_set('M1', 'I'))                # twice: one row
        self.assertTrue(self.db.bbs_mark_set('M1', 'A'))
        self.assertTrue(self.db.bbs_mark_set('M2', 'R'))
        self.assertEqual(self.db.bbs_mark_get(['M1', 'M2', 'M3']), {'M1': 'AI', 'M2': 'R', 'M3': ''})
        self.assertTrue(self.db.bbs_mark_set('M1', 'I', on=False))
        self.assertTrue(self.db.bbs_mark_set('M1', 'I', on=False))      # already gone: no error
        self.assertEqual(self.db.bbs_mark_get(['M1']), {'M1': 'A'})
        self.assertEqual(self.db._send_query("SELECT COUNT(*) FROM pms_mark;")[0][0], 2)
        self.assertTrue(lock_is_free(self.db))

    def test_bad_input(self):
        self.assertFalse(self.db.bbs_mark_set('', 'I'))
        self.assertFalse(self.db.bbs_mark_set('M1', ''))
        self.assertFalse(self.db.bbs_mark_set('M1', 'IA'))
        self.assertEqual(self.db.bbs_mark_get([]), {})
        self.assertEqual(self.db.bbs_mark_get([f'B{n}' for n in range(MARK_GET_MAX)])['B0'], '')
        with self.assertRaises(ValueError):
            self.db.bbs_mark_get([f'B{n}' for n in range(MARK_GET_MAX + 1)])

    def test_pages_and_counts_by_mark(self):
        for bid in ('M1', 'M2', 'M3', 'M4'):
            put_in(self.db, bid)
        self.db.bbs_mark_set('M1', 'I')
        self.db.bbs_mark_set('M2', 'I')
        self.db.bbs_mark_set('M2', 'A')
        self.db.bbs_mark_set('M3', 'A')
        self.assertEqual(page_bids(self.db), ['M4', 'M3', 'M2', 'M1'])         # no argument: as before
        self.assertEqual(page_bids(self.db, marked='I'), ['M2', 'M1'])
        self.assertEqual(page_bids(self.db, unmarked='A'), ['M4', 'M1'])
        self.assertEqual(page_bids(self.db, marked='I', unmarked='A'), ['M1'])
        self.assertEqual(page_bids(self.db, marked='A', limit=1), ['M3'])
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN, marked='A'), 2)
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN, unmarked='A', new_only=True), 2)
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN), 4)

    def test_read_and_unread(self):
        put_in(self.db, 'M1')
        self.assertTrue(self.db.bbs_set_in_msg_new('M1', False))
        self.assertEqual(self.db.bbs_web_in_count('P', new_only=True), 0)
        self.assertTrue(self.db.bbs_set_in_msg_new('M1', True))
        self.assertEqual(self.db.bbs_web_in_count('P', new_only=True), 1)
        self.assertFalse(self.db.bbs_set_in_msg_new('', True))

    def test_hard_delete_removes_marks(self):
        put_in(self.db, 'M1')
        put_in(self.db, 'M2')
        self.db.bbs_mark_set('M1', 'I')
        self.db.bbs_mark_set('M1', 'A')
        self.db.bbs_mark_set('M2', 'I')
        self.db.bbs_mark_set('X9', 'I')                                  # no mail: untouched
        msgid = self.db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", ('M1',))[0][0]
        self.assertTrue(self.db.bbs_trash_in_msg_by_MID([msgid]))
        self.assertEqual(self.db.bbs_mark_get(['M1', 'M2', 'X9']), {'M1': '', 'M2': 'I', 'X9': 'I'})


class TestMarkSqlite(MarkCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_db_off(self):
        self.db.db = None
        self.assertFalse(self.db.bbs_mark_set('M1', 'I'))
        self.assertEqual(self.db.bbs_mark_get(['M1']), {})
        self.assertFalse(self.db.bbs_set_in_msg_new('M1', True))

    def test_old_version_ignores_the_table(self):
        """ Going back: an old PoPT reads and writes pms_in_msg as before, pms_mark next to it changes nothing. """
        conn = sqlite3.connect(':memory:')
        conn.execute(SQL_CREATE_PMS_MARK_TAB)
        conn.execute(SQL_CREATE_PMS_MARK_TAB)                            # IF NOT EXISTS: repeatable
        self.assertEqual([r[1] for r in conn.execute("PRAGMA table_info(pms_mark);")], ['BID', 'mark', 'ts'])
        cols = [r[1] for r in self.db.db.conn.execute("PRAGMA table_info(pms_in_msg);")]
        self.assertNotIn('user_flags', cols)                             # pms_in_msg unchanged


class TestMarkMysqlQuery(unittest.TestCase):

    def test_placeholders_only(self):
        db, fake = make_mysql_db(self, result=[])
        db.bbs_web_in_page('P', marked="I'", unmarked='A', before_id=7, limit=5)
        query, data = fake.queries[-1]
        self.assertEqual(data, ('P', "I'", 'A', 7, 5))
        self.assertNotIn("I'", query)
        self.assertIn("NOT EXISTS (SELECT 1 FROM pms_mark k WHERE k.BID = pms_in_msg.BID AND k.mark = %s)", query)
        db.bbs_mark_set("B'1", 'I')
        query, data = fake.queries[-1]
        self.assertTrue(query.startswith("INSERT IGNORE INTO pms_mark"))
        self.assertEqual(data[:2], ("B'1", 'I'))


if __name__ == '__main__':
    unittest.main()
