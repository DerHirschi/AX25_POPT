"""
R43 (BBS sysop web B3, decision F2): incoming mails to the trash and back (sql_db/db_bbs_hold.bbs_trash_apply and
bbs/bbs_trash.BBSMailTrash). Only moves, no row is deleted; the flag before is kept in the 'trash' log entry and
'untrash' puts it back. Held mails stay with the hold actions. Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from db_fixtures import make_memory_db, make_mysql_db
from tests.test_db_bbs_hold import flags, mail
from bbs import bbs_trash as tr

A, B, C = 'A00001MD1BBS', 'A00002MD1BBS', 'A00003MD1BBS'


class TrashSQLite(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')
        mail(self.db, A, flag='N')
        mail(self.db, B, flag='$')
        mail(self.db, C, flag='H')

    def count(self):
        return self.db._send_query("SELECT COUNT(*) FROM pms_in_msg;")[0][0]

    def test_trash_keeps_row_and_old_flag(self):
        self.assertEqual(self.db.bbs_trash_apply([A, B, C, 'NOPE'], 'trash', 'md1abc', 'web'), [A, B])
        self.assertEqual(flags(self.db), {A: 'DL', B: 'DL', C: 'H'})       # held mail left out
        self.assertEqual(self.count(), 3)
        log = [r for r in self.db.bbs_hold_log_list() if r[3] == 'trash']
        self.assertEqual({(r[1], r[4], r[5], r[6]) for r in log},
                         {(A, 'N', 'MD1ABC', 'WEB'), (B, '$', 'MD1ABC', 'WEB')})

    def test_untrash_puts_flag_back(self):
        self.db.bbs_trash_apply([A, B], 'trash', 'MD1ABC', 'WEB')
        self.assertEqual(self.db.bbs_trash_apply([B, A], 'untrash', 'MD1ABC', 'GUI'), [B, A])
        self.assertEqual(flags(self.db), {A: 'N', B: '$', C: 'H'})
        self.assertEqual(self.db.bbs_hold_log_list()[0][3:5], ('untrash', 'N'))

    def test_twice_changes_nothing(self):
        self.assertEqual(self.db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'WEB'), [A])
        self.assertEqual(self.db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'WEB'), [])
        self.assertEqual(self.db.bbs_trash_apply([A], 'untrash', 'MD1ABC', 'WEB'), [A])
        self.assertEqual(self.db.bbs_trash_apply([A], 'untrash', 'MD1ABC', 'WEB'), [])

    def test_untrash_only_what_trash_moved(self):
        self.db.bbs_hold_apply([C], 'discard', 'MD1ABC', 'GUI')               # DL through hold
        self.db.bbs_del_in_msg_by_BID(A)                                    # DL by the old delete, no log
        self.assertEqual(self.db.bbs_trash_apply([A, C], 'untrash', 'MD1ABC', 'WEB'), [])
        self.assertEqual(flags(self.db), {A: 'DL', B: '$', C: 'DL'})
        # and hold's restore does not take back a trashed mail
        self.db.bbs_trash_apply([B], 'trash', 'MD1ABC', 'WEB')
        self.assertEqual(self.db.bbs_hold_apply([B], 'restore', 'MD1ABC', 'WEB'), [])

    def test_untrash_needs_trash_as_last_entry(self):
        self.db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'WEB')
        self.db.bbs_trash_apply([A], 'untrash', 'MD1ABC', 'WEB')
        self.db.bbs_del_in_msg_by_BID(A)                                    # later deleted the old way
        self.assertEqual(self.db.bbs_trash_apply([A], 'untrash', 'MD1ABC', 'WEB'), [])
        self.assertEqual(flags(self.db)[A], 'DL')

    def test_wrong_call_is_an_error(self):
        with self.assertRaises(ValueError):
            self.db.bbs_trash_apply([A], 'delete')
        with self.assertRaises(ValueError):
            self.db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'MAIL')

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'WEB'), [])


class TrashMySQL(unittest.TestCase):
    def test_placeholders(self):
        db, fake = make_mysql_db(case=self, result=[])
        db._hold_ready = True
        self.assertEqual(db.bbs_trash_apply([A], 'trash', 'MD1ABC', 'WEB'), [])
        self.assertEqual(db.bbs_trash_apply([A], 'untrash', 'MD1ABC', 'WEB'), [])
        self.assertTrue(fake.queries)
        for query, _data in fake.queries:
            self.assertNotIn(A, query)
            self.assertNotIn('MD1ABC', query)


class Facade(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.bbs_trash_apply.side_effect = lambda bids, action, by, via: list(bids)
        self.t = tr.BBSMailTrash(lambda: self.db)

    def test_passes_through(self):
        self.assertEqual(self.t.apply([A, A, '', B], tr.ACT_TRASH, 'md1abc-1', tr.VIA_WEB), [A, B])
        self.db.bbs_trash_apply.assert_called_once_with([A, B], 'trash', 'md1abc-1', 'WEB')   # the DB uppers

    def test_refusals(self):
        for args in (([A], 'delete', 'X', tr.VIA_WEB), ([A], tr.ACT_TRASH, 'X', 'MAIL'),
                     ([f'B{i}' for i in range(tr.APPLY_MAX + 1)], tr.ACT_TRASH, 'X', tr.VIA_WEB)):
            with self.assertRaises(ValueError):
                self.t.apply(*args)
        self.db.bbs_trash_apply.assert_not_called()
        self.assertEqual(self.t.apply([], tr.ACT_TRASH, 'X', tr.VIA_WEB), [])

    def test_no_final_delete_anywhere(self):
        import inspect
        from sql_db import db_bbs_hold
        src = inspect.getsource(tr) + inspect.getsource(db_bbs_hold.BbsHoldMixin.bbs_trash_apply)
        self.assertNotIn('DELETE', src.upper().replace('DELETES', ''))


if __name__ == '__main__':
    unittest.main()
