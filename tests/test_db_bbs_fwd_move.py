"""
bbs_fwd_q_move (58d stage 2, BBS>DB-16): a waiting forward entry goes to another partner in ONE transaction -
old row gone and new row there, or nothing changed; never two rows, also with parallel callers; abort in the
middle rolls back. The same cases run live on MySQL (test_db_mysql_live). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db

BID = 'A0001KMD1BBS'
COLS = ('FWDID', 'BID', 'MID', 'from_call', 'from_bbs', 'from_bbs_call', 'to_call', 'to_bbs', 'to_bbs_call',
        'fwd_bbs_call', 'size', 'subject', 'type', 'flag', 'try', 'tx_time')


def add_row(db, partner='MD2BBS', flag='F', bid=BID, tries=3):
    row = (f'{bid}-{partner}', bid, 7, 'MD1ABC', 'MD1BBS.#TST.DEU.EU', 'MD1BBS', 'MD3XYZ', 'MD3BBS.#TST.DEU.EU',
           'MD3BBS', partner, 123, 'test', 'P', flag, tries, '2026-12-22 01:00:00')
    db._commit_query_bin(f"INSERT INTO pms_fwd_q ({', '.join(COLS)}) VALUES ({', '.join(['%s'] * len(COLS))});",
                         row)
    return row[0]


def rows(db):
    return {r[0]: dict(zip(COLS, r)) for r in
            db._send_query(f"SELECT {', '.join(COLS)} FROM pms_fwd_q ORDER BY FWDID;") or ()}


class FwdMoveCases:
    """ self.db: SQL_Database with the bbs tables, pms_fwd_q empty. """

    def test_move(self):
        old = add_row(self.db)
        before = rows(self.db)[old]
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'md4bbs'), f'{BID}-MD4BBS')
        got = rows(self.db)
        self.assertEqual(list(got), [f'{BID}-MD4BBS'])
        new = got[f'{BID}-MD4BBS']
        self.assertEqual((new['fwd_bbs_call'], new['flag'], new['try'], new['tx_time']), ('MD4BBS', 'F', 0, None))
        for col in COLS[1:9] + COLS[10:13]:                     # everything else kept
            self.assertEqual(new[col], before[col], col)
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD5BBS'), '')     # second call: the old row is gone
        self.assertEqual(list(rows(self.db)), [f'{BID}-MD4BBS'])
        self.assertTrue(lock_is_free(self.db))

    def test_only_waiting_rows(self):
        for flag in ('$', 'S+', 'S-', 'H', 'DL'):
            with self.subTest(flag=flag):
                old = add_row(self.db, partner='MD2BBS', flag=flag)
                self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS'), '')
                self.assertEqual(list(rows(self.db)), [old])
                self.db._commit_query("DELETE FROM pms_fwd_q;")
        self.assertEqual(self.db.bbs_fwd_q_move('NOPE-MD2BBS', 'MD4BBS'), '')

    def test_reserved_rows(self):
        # BBS>DB-18: '$' = loaded into the BBS queue; moved only with reserved=True, then flag 'F' again
        old = add_row(self.db, partner='MD2BBS', flag='$')
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS'), '')
        self.assertEqual(list(rows(self.db)), [old])
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS', reserved=True), f'{BID}-MD4BBS')
        new = rows(self.db)
        self.assertEqual(list(new), [f'{BID}-MD4BBS'])
        self.assertEqual(new[f'{BID}-MD4BBS']['flag'], 'F')
        self.db._commit_query("DELETE FROM pms_fwd_q;")
        for flag in ('S=', 'SW', 'S+', 'S-', 'H', 'DL'):
            with self.subTest(flag=flag):
                old = add_row(self.db, partner='MD2BBS', flag=flag)
                self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS', reserved=True), '')
                self.assertEqual(rows(self.db)[old]['flag'], flag)
                self.db._commit_query("DELETE FROM pms_fwd_q;")
        old = add_row(self.db, partner='MD2BBS', flag='F')
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS', reserved=True), f'{BID}-MD4BBS')

    def test_target_exists_or_same_partner(self):
        old = add_row(self.db, partner='MD2BBS')
        there = add_row(self.db, partner='MD4BBS', flag='S+')        # the partner has the mail already
        before = rows(self.db)
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS'), '')
        self.assertEqual(self.db.bbs_fwd_q_move(old, 'md2bbs'), '')
        self.assertEqual(rows(self.db), before)
        self.assertIn(there, before)

    def test_too_long_is_refused(self):
        old = add_row(self.db, partner='MD2BBS')
        with self.assertRaises(ValueError):
            self.db.bbs_fwd_q_move(old, 'MD4BBSXXXXX')                  # longer than fwd_bbs_call
        with self.assertRaises(ValueError):
            self.db.bbs_fwd_q_move(old, 'MD4BBS-15')                    # FWDID 22 > 20: never cut
        with self.assertRaises(ValueError):
            self.db.bbs_fwd_q_move(old, '')
        self.assertEqual(list(rows(self.db)), [old])
        self.assertTrue(lock_is_free(self.db))

    def test_abort_in_the_middle_rolls_back(self):
        old = add_row(self.db)
        before = rows(self.db)
        real = self.db._send_query_bin

        def failing(query, data):
            if query.startswith('SELECT FWDID FROM pms_fwd_q WHERE FWDID IN'):
                raise RuntimeError('connection lost')                   # after the UPDATE
            return real(query, data)
        with mock.patch.object(self.db, '_send_query_bin', side_effect=failing):
            with self.assertRaises(RuntimeError):
                self.db.bbs_fwd_q_move(old, 'MD4BBS')
        self.assertEqual(rows(self.db), before)                         # old row back, no new row
        self.assertTrue(lock_is_free(self.db))

        def wrong(query, data):
            if query.startswith('SELECT FWDID FROM pms_fwd_q WHERE FWDID IN'):
                return [(old,), (f'{BID}-MD4BBS',)]                     # check fails: two rows seen
            return real(query, data)
        with mock.patch.object(self.db, '_send_query_bin', side_effect=wrong):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertEqual(self.db.bbs_fwd_q_move(old, 'MD4BBS'), '')
        self.assertEqual(rows(self.db), before)
        self.assertTrue(lock_is_free(self.db))

    def test_parallel_callers(self):
        old = add_row(self.db)
        results, start = [], threading.Barrier(4)

        def move(target):
            start.wait()
            results.append(self.db.bbs_fwd_q_move(old, target))
        threads = [threading.Thread(target=move, args=(f'MD{n}BBS',)) for n in (4, 5, 6, 7)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        winners = [r for r in results if r]
        self.assertEqual(len(results), 4)
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(list(rows(self.db)), winners)                  # exactly one row, the winner's
        self.assertTrue(lock_is_free(self.db))

    def test_values_are_bound(self):
        evil = "X');DROP TABLE pms_fwd_q;--"
        self.assertEqual(self.db.bbs_fwd_q_move(evil, 'MD4BBS'), '')
        self.assertEqual(rows(self.db), {})


class TestFwdMoveSQLite(FwdMoveCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')


class TestFwdMoveDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db.bbs_fwd_q_move(f'{BID}-MD2BBS', 'MD4BBS'))


class TestFwdMoveMySQL(unittest.TestCase):

    def test_placeholders(self):
        db, fake = make_mysql_db(case=self, result=[])
        self.assertEqual(db.bbs_fwd_q_move(f'{BID}-MD2BBS', 'MD4BBS'), '')
        for query, data in fake.queries:
            self.assertNotIn('MD4BBS', query)
            self.assertNotIn(BID, query)


if __name__ == '__main__':
    unittest.main()
