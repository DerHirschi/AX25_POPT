"""
BID table and counter of the BBS (sql_db/db_bbs_bid.py, PRIO 58a, BBS>DB-9): atomic allocation, known BIDs
skipped, first_value, abort rolls back, parallel callers, foreign BIDs, msg_ref/status, backfill from the
pms tables (idempotent), DB off. The same cases run live on MySQL (test_db_mysql_live). Calls are invented;
fmt() is a stand-in for the format of DEV-BBS (base 36, first digit A-Z, width 12 - len(call)).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

from sql_db import db_bbs_bid
from sql_db.db_bbs_bid import BID_MAX
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db

CALL = 'MD3BBS'
DIGITS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def fmt(n, call=CALL):
    width = 12 - len(call)
    digits = ''
    while n:
        n, r = divmod(n, 36)
        digits = DIGITS[r] + digits
    digits = digits.rjust(width - 1, '0')
    if len(digits) > width - 1:
        raise OverflowError(n)
    return 'A' + digits + call


class BidCases:
    """ Needs self.db (SQL_Database) without the BID tables; the pms tables exist (group 'bbs'). """

    def test_first_numbers(self):
        self.assertEqual(self.db.bbs_bid_counter(), 0)
        self.assertEqual(self.db.bbs_bid_allocate(fmt), 'A00001MD3BBS')
        self.assertEqual(self.db.bbs_bid_allocate(fmt), 'A00002MD3BBS')
        self.assertEqual(self.db.bbs_bid_counter(), 2)
        row = self.db.bbs_bid_get('a00001md3bbs')
        self.assertEqual((row[0], row[1], row[3], row[4]), ('A00001MD3BBS', 'O', None, 'S'))
        self.assertRegex(row[2], r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$')
        self.assertTrue(lock_is_free(self.db))

    def test_first_value(self):
        self.assertEqual(self.db.bbs_bid_allocate(fmt, first_value=500), fmt(500))
        self.assertEqual(self.db.bbs_bid_allocate(fmt, first_value=10), fmt(501))      # counter is higher
        self.assertEqual(self.db.bbs_bid_allocate(fmt, first_value=900), fmt(900))     # restored: never back

    def test_known_bids_are_skipped(self):
        self.assertTrue(self.db.bbs_bid_add_foreign(fmt(1)))
        self.assertTrue(self.db.bbs_bid_add_foreign(fmt(2), status='R'))
        self.assertEqual(self.db.bbs_bid_allocate(fmt), fmt(3))
        self.assertEqual(self.db.bbs_bid_get(fmt(1))[1], 'F')                          # not taken over
        self.assertEqual(self.db.bbs_bid_counter(), 3)

    def test_too_many_known_bids(self):
        with mock.patch.object(db_bbs_bid, 'BID_MAX_TRIES', 3):
            for n in (1, 2, 3):
                self.db.bbs_bid_add_foreign(fmt(n))
            with self.assertLogs('PoPT', 'ERROR'):
                self.assertIsNone(self.db.bbs_bid_allocate(fmt))
        self.assertEqual(self.db.bbs_bid_counter(), 0)
        self.assertTrue(lock_is_free(self.db))

    def test_abort_rolls_back(self):
        self.db.bbs_bid_allocate(fmt)

        def broken(n):
            raise OverflowError(n)
        with self.assertRaises(OverflowError):
            self.db.bbs_bid_allocate(broken)
        self.assertEqual(self.db.bbs_bid_counter(), 1)
        self.assertTrue(lock_is_free(self.db))
        self.assertEqual(self.db.bbs_bid_allocate(fmt), fmt(2))                        # never handed out before

    def test_abort_after_the_insert_rolls_back(self):
        """ The counter write fails after the BID row went in: both are rolled back. """
        real = self.db._commit_query_bin

        def fail_on_counter(query, data):
            if 'bbs_bid_counter' in query:
                raise RuntimeError('simulated failure')
            return real(query, data)
        self.db._commit_query_bin = fail_on_counter
        try:
            with self.assertRaises(RuntimeError):
                self.db.bbs_bid_allocate(fmt)
        finally:
            del self.db._commit_query_bin
        self.assertFalse(self.db.bbs_bid_exists(fmt(1)))
        self.assertEqual(self.db.bbs_bid_allocate(fmt), fmt(1))

    def test_parallel_callers_get_distinct_bids(self):
        got, errors = [], []

        def worker():
            try:
                for _ in range(15):
                    got.append(self.db.bbs_bid_allocate(fmt))
            except Exception as e:      # pragma: no cover - reported below
                errors.append(e)
        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(got), sorted(fmt(n) for n in range(1, 91)))
        self.assertEqual(self.db.bbs_bid_counter(), 90)

    def test_foreign_and_ref(self):
        self.assertTrue(self.db.bbs_bid_add_foreign('77ab_md9xyz', msg_ref=5))
        self.assertFalse(self.db.bbs_bid_add_foreign('77AB_MD9XYZ', status='R'))       # known: unchanged
        self.assertEqual(self.db.bbs_bid_get('77AB_MD9XYZ')[3:], (5, 'S'))
        bid = self.db.bbs_bid_allocate(fmt)
        self.assertTrue(self.db.bbs_bid_set_ref(bid, 42))
        self.assertEqual(self.db.bbs_bid_get(bid)[3:], (42, 'S'))
        self.assertTrue(self.db.bbs_bid_set_ref(bid, 42, status='D'))
        self.assertEqual(self.db.bbs_bid_get(bid)[4], 'D')
        self.assertFalse(self.db.bbs_bid_set_ref('NOPE', 1))
        self.assertTrue(self.db.bbs_bid_exists('77ab_md9xyz'))
        with self.assertRaises(ValueError):
            self.db.bbs_bid_add_foreign('X' * (BID_MAX + 1))
        with self.assertRaises(ValueError):
            self.db.bbs_bid_add_foreign('B1MD9XYZ', status='X')

    def test_backfill(self):
        for bid in ('000001MD3BBS', '000002md3bbs', '', None, '000001MD3BBS'):
            self.db._commit_query_bin("INSERT INTO pms_out_msg (BID, from_call, to_call, type) "
                                      "VALUES (%s, %s, %s, %s);", (bid, CALL, 'MD1ABC', 'P'))
        for bid in ('77AB_MD9XYZ', '000002MD3BBS'):
            self.db._commit_query_bin("INSERT INTO pms_in_msg (BID, from_call, to_call, typ) "
                                      "VALUES (%s, %s, %s, %s);", (bid, 'MD9XYZ', CALL, 'B'))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(self.db.bbs_bid_backfill(), (2, 1))
        self.assertTrue(any('duplicate' in line for line in logs.output), logs.output)
        self.assertEqual(self.db.bbs_bid_get('000001MD3BBS')[1:2] + self.db.bbs_bid_get('000001MD3BBS')[3:],
                         ('O', 1, 'S'))
        self.assertEqual(self.db.bbs_bid_get('000002MD3BBS')[1], 'O')                   # in both: own
        self.assertEqual(self.db.bbs_bid_get('77AB_MD9XYZ')[1], 'F')
        with mock.patch.object(db_bbs_bid.logger, 'warning') as warn:                    # (3.8: no assertNoLogs)
            self.assertEqual(self.db.bbs_bid_backfill(), (0, 0))                        # idempotent
        warn.assert_not_called()                                                        # no warning at every start
        self.assertEqual(self.db.bbs_bid_allocate(fmt), fmt(1))                         # new format: no clash

    def test_backfill_past_mid_1000000(self):
        # U5 / 58a: 2.127.x writes <MID 6 digits><call>; from MID 1 000 000 on that is 13 characters
        old_own = ['999999MD3BBS']
        if not self.db.MYSQL:                       # MySQL: pms_out_msg.BID is VARCHAR(12), the old row cannot exist
            old_own.append('1000000MD3BBS')
        for mid, bid in zip((999999, 1000000), old_own):
            self.db._commit_query_bin("INSERT INTO pms_out_msg (MID, BID, from_call, to_call, type) "
                                      "VALUES (%s, %s, %s, %s, %s);", (mid, bid, CALL, 'MD1ABC', 'P'))
        self.db._commit_query_bin("INSERT INTO pms_in_msg (BID, from_call, to_call, typ) VALUES (%s, %s, %s, %s);",
                                  ('1234567MD9XYZ', 'MD9XYZ', CALL, 'B'))       # foreign box past 1 000 000
        self.assertEqual(self.db.bbs_bid_backfill(), (len(old_own), 1))
        for mid, bid in zip((999999, 1000000), old_own):
            row = self.db.bbs_bid_get(bid)
            self.assertEqual((row[0], row[1], row[3]), (bid, 'O', mid))
        self.assertEqual(self.db.bbs_bid_get('1234567MD9XYZ')[1], 'F')
        new = [self.db.bbs_bid_allocate(fmt) for _ in range(20)]
        self.assertEqual(len(set(new)), 20)
        self.assertTrue(all(len(b) == 12 and b[0].isalpha() for b in new), new)
        self.assertFalse(set(new) & set(old_own))
        self.assertEqual(self.db.bbs_bid_backfill(), (0, 0))

    def test_values_are_bound(self):
        evil = "X');DROP--"
        self.assertTrue(self.db.bbs_bid_add_foreign(evil))
        self.assertTrue(self.db.bbs_bid_exists(evil))


class TestBidSQLite(BidCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)


class TestBidDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db.bbs_bid_allocate(fmt))
        self.assertIsNone(db.bbs_bid_counter())
        self.assertIsNone(db.bbs_bid_backfill())
        self.assertIsNone(db.bbs_bid_get('B1MD9XYZ'))
        self.assertFalse(db.bbs_bid_add_foreign('B1MD9XYZ'))
        self.assertFalse(db.bbs_bid_exists('B1MD9XYZ'))
        self.assertFalse(db.bbs_bid_set_ref('B1MD9XYZ', 1))


class TestBidMySQLPlaceholders(unittest.TestCase):

    def test_mysql_style(self):
        db, fake = make_mysql_db(case=self, result=[])
        db.bbs_bid_allocate(fmt)
        db.bbs_bid_add_foreign('B1MD9XYZ')
        db.bbs_bid_backfill()
        queries = [q for q, _d in fake.queries]
        self.assertTrue(any(q.startswith('CREATE TABLE IF NOT EXISTS bbs_bid (') for q in queries))
        self.assertTrue(any(q.startswith('INSERT IGNORE INTO bbs_bid') for q in queries))


if __name__ == '__main__':
    unittest.main()
