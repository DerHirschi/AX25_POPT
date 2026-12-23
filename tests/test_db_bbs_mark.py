"""Message center marks on pms_in_mark (sql_db/db_bbs_mark.py, PRIO 86, BBS>DB-27). Invented BIDs only.
MarkCases also run against a real server in test_db_mysql_live."""
import unittest

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from sql_db.db_bbs_mark import MARKS_FOR_MAX
from test_db_bbs_search import bids, put_in, put_out

HIDDEN = ('DL',)
STAR, ARCH = 'MC:I', 'MC:A'


def page_bids(db, **kw):
    return [r[1] for r in db.bbs_web_in_page('P', exclude_flags=HIDDEN, **kw)]


def out_flag(db, mid):
    return db._send_query_bin("SELECT flag FROM pms_out_msg WHERE MID = %s;", (mid,))[0][0]


class MarkCases:
    """ self.db: SQL_Database with the bbs tables, no mails. """

    def four(self):
        for bid in ('M1', 'M2', 'M3', 'M4'):
            put_in(self.db, bid)
        self.db.bbs_add_in_marks('M1', [STAR])
        self.db.bbs_add_in_marks('M2', [STAR, ARCH])
        self.db.bbs_add_in_marks('M3', [ARCH, 'PF_HEARD:MD5BBS'])

    def test_set_get_and_remove(self):
        self.four()
        self.assertEqual(self.db.bbs_mark_get(['M1', 'M2', 'M3', 'M4', 'X9']),
                         {'M1': [STAR], 'M2': [ARCH, STAR], 'M3': [ARCH], 'M4': [], 'X9': []})   # MC: only
        self.assertTrue(self.db.bbs_mark_set('M4', STAR))
        self.assertTrue(self.db.bbs_mark_set('M4', STAR))               # twice: one row
        self.assertEqual(self.db.bbs_mark_get(['M4']), {'M4': [STAR]})
        self.assertTrue(self.db.bbs_mark_set('M2', STAR, on=False))
        self.assertTrue(self.db.bbs_mark_set('M2', STAR, on=False))     # already gone: no error
        self.assertEqual(self.db.bbs_get_in_marks('M2'), [ARCH])
        self.assertFalse(self.db.bbs_mark_set('X9', STAR))              # no such mail
        self.assertTrue(lock_is_free(self.db))

    def test_only_center_marks(self):
        self.four()
        self.assertFalse(self.db.bbs_mark_set('M3', 'PF_HEARD:MD5BBS', on=False))
        self.assertFalse(self.db.bbs_mark_set('M3', 'I'))
        self.assertFalse(self.db.bbs_mark_set('M3', 'MC:'))
        self.assertFalse(self.db.bbs_mark_set('M3', 'MC:' + 'X' * 30))
        self.assertFalse(self.db.bbs_mark_set('', STAR))
        self.assertEqual(self.db.bbs_get_in_marks('M3'), [ARCH, 'PF_HEARD:MD5BBS'])

    def test_get_limit(self):
        self.assertEqual(self.db.bbs_mark_get([]), {})
        self.assertEqual(self.db.bbs_mark_get([f'B{n}' for n in range(MARKS_FOR_MAX)])['B0'], [])
        with self.assertRaises(ValueError):
            self.db.bbs_mark_get([f'B{n}' for n in range(MARKS_FOR_MAX + 1)])

    def test_pages_and_counts_by_mark(self):
        self.four()
        self.assertEqual(page_bids(self.db), ['M4', 'M3', 'M2', 'M1'])         # no argument: as before
        self.assertEqual(page_bids(self.db, marked=STAR), ['M2', 'M1'])
        self.assertEqual(page_bids(self.db, unmarked=ARCH), ['M4', 'M1'])
        self.assertEqual(page_bids(self.db, marked=STAR, unmarked=ARCH), ['M1'])
        self.assertEqual(page_bids(self.db, marked=ARCH, limit=1), ['M3'])
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN, marked=ARCH), 2)
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN, unmarked=ARCH, new_only=True), 2)
        self.assertEqual(self.db.bbs_web_in_count('P', exclude_flags=HIDDEN), 4)

    def test_search_by_mark(self):
        self.four()
        self.assertEqual(bids(self.db.bbs_search_in('', marked=STAR)), ['M2', 'M1'])
        self.assertEqual(bids(self.db.bbs_search_in('', unmarked=ARCH)), ['M4', 'M1'])
        self.assertEqual(bids(self.db.bbs_search_in('test', marked=STAR, unmarked=ARCH, fields=('subject', 'text'))),
                         ['M1'])
        res = self.db.bbs_search_in('', marked=ARCH, scan=2, limit=1)        # window stays 2 rows
        self.assertEqual((bids(res), res['scanned']), (['M3'], 2))

    def test_read_and_unread(self):
        put_in(self.db, 'M1')
        self.assertTrue(self.db.bbs_set_in_msg_new('M1', False))
        self.assertEqual(self.db.bbs_web_in_count('P', new_only=True), 0)
        self.assertTrue(self.db.bbs_set_in_msg_new('M1', True))
        self.assertEqual(self.db.bbs_web_in_count('P', new_only=True), 1)
        self.assertFalse(self.db.bbs_set_in_msg_new('', True))

    def test_out_flag_draft_and_template(self):
        put_out(self.db, 'O1', flag='E')
        put_out(self.db, 'O2', flag='S')
        mid1, mid2 = (self.db._send_query_bin("SELECT MID FROM pms_out_msg WHERE BID = %s;", (b,))[0][0]
                      for b in ('O1', 'O2'))
        self.assertTrue(self.db.bbs_set_out_flag_by_MID(mid1, 'VL'))
        self.assertEqual(out_flag(self.db, mid1), 'VL')
        self.assertTrue(self.db.bbs_set_out_flag_by_MID(mid1, 'E'))
        self.assertEqual(out_flag(self.db, mid1), 'E')
        self.assertFalse(self.db.bbs_set_out_flag_by_MID(mid1, 'S'))           # only E and VL
        self.assertFalse(self.db.bbs_set_out_flag_by_MID(mid2, 'VL'))          # mail in the forward: untouched
        self.assertEqual(out_flag(self.db, mid2), 'S')

    def test_hard_delete_removes_marks(self):
        self.four()
        msgid = self.db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", ('M2',))[0][0]
        self.assertTrue(self.db.bbs_trash_in_msg_by_MID([msgid]))
        self.assertEqual(self.db.bbs_mark_get(['M1', 'M2']), {'M1': [STAR], 'M2': []})


class TestMarkSqlite(MarkCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_db_off(self):
        self.db.db = None
        self.assertFalse(self.db.bbs_mark_set('M1', STAR))
        self.assertFalse(self.db.bbs_mark_set('M1', STAR, on=False))
        self.assertEqual(self.db.bbs_mark_get(['M1']), {})
        self.assertFalse(self.db.bbs_set_in_msg_new('M1', True))
        self.assertFalse(self.db.bbs_set_out_flag_by_MID(1, 'VL'))
        self.assertIsNone(self.db.bbs_search_in('', marked=STAR))

    def test_no_schema_change(self):
        cols = [r[1] for r in self.db.db.conn.execute("PRAGMA table_info(pms_in_msg);")]
        self.assertNotIn('user_flags', cols)
        tables = {r[0] for r in self.db.db.conn.execute("SELECT name FROM sqlite_master WHERE type='table';")}
        self.assertNotIn('pms_mark', tables)


class TestMarkMysqlQuery(unittest.TestCase):

    def test_placeholders_only(self):
        db, fake = make_mysql_db(self, result=[])
        db.bbs_web_in_page('P', marked="MC:I'", unmarked='MC:A', before_id=7, limit=5)
        query, data = fake.queries[-1]
        self.assertEqual(data, ('P', "MC:I'", 'MC:A', 7, 5))
        self.assertNotIn("MC:I'", query)
        self.assertIn("NOT EXISTS (SELECT 1 FROM pms_in_mark k WHERE k.MSGID = pms_in_msg.MSGID AND k.mark = %s)",
                      query)
        db.bbs_search_in('x', typ='P', marked='MC:I', fields=('text',), limit=3, scan=10)
        query, data = fake.queries[-1]
        self.assertEqual(data[:3], ('MC:I', 65536, 'P'))                        # select values come first
        self.assertEqual(data[-1], 10)


if __name__ == '__main__':
    unittest.main()
