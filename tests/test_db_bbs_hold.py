"""
Held incoming mails (R41, BBS>DB-20, sql_db/db_bbs_hold.py): reason and 'hold' log entry at insert, list, counts,
get, release/discard/restore with races, log list and prune, upgrade of an old DB (pms_in_msg untouched). The same
cases run live on MySQL (test_db_mysql_live). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db, make_sqlite_backend, _bare_database, pace_spy
from sql_db.db_bbs_hold import HOLD_LIST_MAX, HOLD_PRUNE_CHUNK, hold_log_keep_days

T0 = 1_800_000_000.0
DAY = 86400


def mail(db, bid, flag='H', reason='SIZE', typ='P', to_call='MD3XYZ'):
    return db.bbs_insert_msg_fm_fwd({
        'bid_mid': bid, 'sender': 'MD1ABC', 'sender_bbs': 'MD1BBS.#TST.DEU.EU', 'flag': flag, 'message_type': typ,
        'recipient_bbs': 'MD3BBS.#TST.DEU.EU', 'receiver': to_call, 'subject': f'test {bid}', 'path': [],
        'msg': b'hello\r\nworld\r\n', 'header': b'R:261222/0100Z @:MD1BBS\r\n', 'message_size': 12,
        'time': '2026-12-22 01:00:00', 'fwd_path': [], 'hold_reason': reason})


def flags(db):
    return {r[0]: r[1] for r in db._send_query("SELECT BID, flag FROM pms_in_msg ORDER BY MSGID;") or ()}


class HoldCases:
    """ self.db: SQL_Database with the bbs tables, no mails. """

    def test_insert_held_mail_logs_hold(self):
        self.assertTrue(mail(self.db, 'A00001MD1BBS', reason='SIZE_LIMIT_EXCEEDED'))     # cut to 16
        self.assertTrue(mail(self.db, 'A00002MD1BBS', flag='$'))                          # not held: no log
        log = self.db.bbs_hold_log_list()
        self.assertEqual(len(log), 1)
        ts, bid, msgid, action, reason, by_call, via = log[0]
        self.assertEqual((bid, action, reason, by_call, via), ('A00001MD1BBS', 'hold', 'SIZE_LIMIT_EXCEE', 'system', ''))
        self.assertTrue(msgid)
        held = self.db.bbs_hold_list()
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0][0], msgid)
        self.assertEqual(held[0][1:10], ('A00001MD1BBS', 'MD1ABC', 'MD1BBS.#TST.DEU.EU', 'MD3XYZ',
                                         'MD3BBS.#TST.DEU.EU', 'P', 'test A00001MD1BBS', 12, 'SIZE_LIMIT_EXCEE'))
        self.assertTrue(held[0][10])                                                       # rx_time

    def test_counts_and_list_limit(self):
        self.assertEqual(self.db.bbs_hold_counts(), (0, 0, 0, None))
        mail(self.db, 'A00001MD1BBS')
        mail(self.db, 'A00002MD1BBS', typ='B', to_call='TEST')
        mail(self.db, 'A00003MD1BBS')
        mail(self.db, 'A00004MD1BBS', flag='$')
        count, pn, bl, oldest = self.db.bbs_hold_counts()
        self.assertEqual((count, pn, bl), (3, 2, 1))
        self.assertTrue(oldest)
        self.assertEqual([r[1] for r in self.db.bbs_hold_list(limit=2)], ['A00001MD1BBS', 'A00002MD1BBS'])
        self.assertEqual(len(self.db.bbs_hold_list(limit=0)), 1)                          # at least 1
        self.assertEqual(len(self.db.bbs_hold_list(limit='x')), 3)                        # default
        self.assertEqual(len(self.db.bbs_hold_list(limit=HOLD_LIST_MAX * 10)), 3)

    def test_get(self):
        mail(self.db, 'A00001MD1BBS', reason='BIN')
        mail(self.db, 'A00002MD1BBS', flag='$')
        got = self.db.bbs_hold_get('A00001MD1BBS')
        self.assertEqual(len(got), 15)
        self.assertEqual(got[9], 'BIN')
        self.assertEqual(bytes(got[12]), b'hello\rworld\r')           # GCV-68: CR line ends
        self.assertEqual(got[14], 'H')
        self.assertIsNone(self.db.bbs_hold_get('A00002MD1BBS'))                            # not held
        self.assertIsNone(self.db.bbs_hold_get('NOPE'))
        self.db.bbs_hold_apply(['A00001MD1BBS'], 'discard', 'md1abc', 'GUI')
        self.assertEqual(self.db.bbs_hold_get('A00001MD1BBS')[14], 'DL')                  # restore can show it

    def test_release_twice(self):
        mail(self.db, 'A00001MD1BBS')
        mail(self.db, 'A00002MD1BBS')
        self.assertEqual(self.db.bbs_hold_apply(['A00002MD1BBS', 'A00001MD1BBS', 'A00002MD1BBS', 'NOPE'],
                                                'release', 'md1abc', 'box', now=T0),
                         ['A00002MD1BBS', 'A00001MD1BBS'])
        self.assertEqual(self.db.bbs_hold_apply(['A00001MD1BBS'], 'release', 'MD2ABC', 'NODE'), [])
        self.assertEqual(flags(self.db), {'A00001MD1BBS': '$', 'A00002MD1BBS': '$'})
        log = self.db.bbs_hold_log_list()
        self.assertEqual([(r[1], r[3], r[4], r[5], r[6]) for r in log[:2]],
                         [('A00001MD1BBS', 'release', 'SIZE', 'MD1ABC', 'BOX'),
                          ('A00002MD1BBS', 'release', 'SIZE', 'MD1ABC', 'BOX')])
        self.assertEqual(len(log), 4)                                                      # 2 hold + 2 release
        self.assertEqual(self.db.bbs_hold_counts()[0], 0)

    def test_parallel_release(self):
        for i in range(5):
            mail(self.db, f'A0000{i}MD1BBS')
        bids = [f'A0000{i}MD1BBS' for i in range(5)]
        results = []
        threads = [threading.Thread(target=lambda: results.append(
            self.db.bbs_hold_apply(bids, 'release', 'MD1ABC', 'GUI'))) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(len(results), 4)
        self.assertEqual(sorted(b for r in results for b in r), sorted(bids))            # each BID once
        self.assertEqual(len([r for r in self.db.bbs_hold_log_list(200) if r[3] == 'release']), 5)
        self.assertTrue(lock_is_free(self.db))

    def test_restore_only_after_discard(self):
        mail(self.db, 'A00001MD1BBS')
        mail(self.db, 'A00002MD1BBS', flag='DL')                  # deleted by a user, never held
        self.assertEqual(self.db.bbs_hold_apply(['A00001MD1BBS'], 'restore', 'MD1ABC', 'GUI'), [])   # still H
        self.assertEqual(self.db.bbs_hold_apply(['A00002MD1BBS'], 'restore', 'MD1ABC', 'GUI'), [])   # no discard
        self.assertEqual(self.db.bbs_hold_apply(['A00001MD1BBS'], 'discard', 'MD1ABC', 'WEB'), ['A00001MD1BBS'])
        self.assertEqual(self.db.bbs_hold_apply(['A00001MD1BBS'], 'discard', 'MD1ABC', 'WEB'), [])
        self.assertEqual(self.db.bbs_hold_counts()[0], 0)
        self.assertEqual(self.db.bbs_hold_apply(['A00001MD1BBS'], 'restore', 'MD1ABC', ''), ['A00001MD1BBS'])
        self.assertEqual(flags(self.db), {'A00001MD1BBS': 'H', 'A00002MD1BBS': 'DL'})
        self.assertEqual(self.db.bbs_hold_list()[0][9], 'SIZE')                           # reason kept
        self.assertEqual([r[3] for r in self.db.bbs_hold_log_list()], ['restore', 'discard', 'hold'])

    def test_unknown_action_or_via(self):
        mail(self.db, 'A00001MD1BBS')
        for action, via in (('delete', 'GUI'), ('release', 'TELNET'), ('', '')):
            with self.subTest(action=action, via=via), self.assertRaises(ValueError):
                self.db.bbs_hold_apply(['A00001MD1BBS'], action, 'MD1ABC', via)
        self.assertEqual(flags(self.db), {'A00001MD1BBS': 'H'})
        self.assertEqual(self.db.bbs_hold_apply([], 'release'), [])

    def test_log_prune(self):
        mail(self.db, 'A00001MD1BBS')
        for i in range(HOLD_PRUNE_CHUNK + 5):
            self.db._hold_log(T0 - 100 * DAY - i, 'A00001MD1BBS', 1, 'release', 'SIZE', 'MD1ABC', 'GUI')
        self.db._hold_log(T0 - 10 * DAY, 'A00001MD1BBS', 1, 'discard', 'SIZE', 'MD1ABC', 'GUI')
        self.assertEqual(self.db.bbs_hold_log_prune(0, now=T0), 0)                         # 0 = never
        self.assertEqual(self.db.bbs_hold_log_prune(90, now=T0, should_stop=lambda: True), 0)
        paced = pace_spy(self.db)
        self.assertEqual(self.db.bbs_hold_log_prune(90, now=T0), HOLD_PRUNE_CHUNK + 5)
        self.assertEqual(paced, [(None, True)])                         # R44: between the 2 portions, lock free
        self.assertEqual(self.db.bbs_hold_log_prune(90, now=T0), 0)
        self.assertEqual([r[3] for r in self.db.bbs_hold_log_list()], ['discard', 'hold'])  # newest id first

    def test_reason_row_of_a_gone_mail_is_pruned(self):
        mail(self.db, 'A00001MD1BBS')
        mail(self.db, 'A00002MD1BBS')
        self.db._commit_query_bin("DELETE FROM pms_in_msg WHERE BID = %s;", ('A00001MD1BBS',))
        self.db.bbs_hold_log_prune(90, now=T0)
        self.assertEqual([r[0] for r in self.db._send_query("SELECT BID FROM pms_in_hold;")], ['A00002MD1BBS'])

    def test_values_are_bound(self):
        evil = "X');DROP TABLE pms_in_msg;--"
        self.assertEqual(self.db.bbs_hold_apply([evil], 'release', evil[:12], 'GUI'), [])
        self.assertIsNone(self.db.bbs_hold_get(evil))
        self.assertEqual(self.db.bbs_hold_counts(), (0, 0, 0, None))

    # ---------------------------------------------------------------- A7 3.8.3 b: bbs_hold_by_bid
    def test_hold_by_bid_from_open_states(self):
        for i, flag in enumerate(('$', 'S+')):
            bid = f'B0000{i}MD1BBS'
            mail(self.db, bid, flag=flag, reason='')
            self.assertEqual(self.db.bbs_hold_by_bid(bid, 'NO_ROUTE', 'md1abc', now=T0), 'ok')
            self.assertEqual(flags(self.db)[bid], 'H')
            got = self.db.bbs_hold_get(bid)
            self.assertEqual((got[9], got[-1]), ('NO_ROUTE', 'H'))
            ts, lbid, msgid, action, reason, by_call, via = self.db.bbs_hold_log_list(1)[0]
            self.assertEqual((ts, lbid, msgid, action, reason, by_call, via),
                             (T0, bid, got[0], 'hold', 'NO_ROUTE', 'MD1ABC', ''))
        # counter test: a held mail is released the usual way
        self.assertEqual(self.db.bbs_hold_apply(['B00000MD1BBS'], 'release', 'MD1ABC', 'GUI'), ['B00000MD1BBS'])

    def test_hold_by_bid_other_states_unchanged(self):
        for i, flag in enumerate(('F', 'S=', 'SW', 'S-', 'DL', 'X', 'H')):
            bid = f'C0000{i}MD1BBS'
            mail(self.db, bid, flag=flag, reason='SIZE')
            before = len(self.db.bbs_hold_log_list(HOLD_LIST_MAX))
            self.assertEqual(self.db.bbs_hold_by_bid(bid, 'NO_ROUTE', 'MD1ABC'), flag)
            self.assertEqual(flags(self.db)[bid], flag)
            self.assertEqual(len(self.db.bbs_hold_log_list(HOLD_LIST_MAX)), before)

    def test_hold_by_bid_twice(self):
        mail(self.db, 'D00001MD1BBS', flag='$', reason='')
        self.assertEqual(self.db.bbs_hold_by_bid('D00001MD1BBS', 'NO_ROUTE', 'MD1ABC'), 'ok')
        self.assertEqual(self.db.bbs_hold_by_bid('D00001MD1BBS', 'OTHER', 'MD1ABC'), 'H')
        self.assertEqual([r[3] for r in self.db.bbs_hold_log_list()], ['hold'])
        self.assertEqual(self.db.bbs_hold_get('D00001MD1BBS')[9], 'NO_ROUTE')      # first reason kept

    def test_hold_by_bid_unknown(self):
        self.assertIsNone(self.db.bbs_hold_by_bid('NOPE00MD1BBS', 'NO_ROUTE', 'MD1ABC'))
        self.assertIsNone(self.db.bbs_hold_by_bid('', 'NO_ROUTE', 'MD1ABC'))
        self.assertEqual(self.db.bbs_hold_log_list(), [])

    def test_hold_by_bid_rolls_back(self):
        mail(self.db, 'E00001MD1BBS', flag='$', reason='')
        orig = self.db._hold_log

        def boom(*a):
            raise RuntimeError('log broken')
        self.db._hold_log = boom
        try:
            with self.assertRaises(RuntimeError):
                self.db.bbs_hold_by_bid('E00001MD1BBS', 'NO_ROUTE', 'MD1ABC')
        finally:
            self.db._hold_log = orig
        self.assertEqual(flags(self.db)['E00001MD1BBS'], '$')
        self.assertIsNone(self.db.bbs_hold_get('E00001MD1BBS'))
        self.assertEqual(self.db.bbs_hold_by_bid('E00001MD1BBS', 'NO_ROUTE', 'MD1ABC'), 'ok')    # works after it


class TestHoldSQLite(HoldCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')

    def test_index_used(self):
        plan = ' '.join(str(r) for r in self.db.db.conn.execute(
            "EXPLAIN QUERY PLAN SELECT COUNT(*), MIN(rx_time) FROM pms_in_msg WHERE flag = 'H';"))
        self.assertIn('idx_pmsin_flag', plan)
        plan = ' '.join(str(r) for r in self.db.db.conn.execute(
            "EXPLAIN QUERY PLAN SELECT MSGID FROM pms_in_msg WHERE flag IN ('H', 'DL') AND BID = 'x';"))
        self.assertIn('idx_pmsin_flag', plan)


class TestHoldUpgrade(unittest.TestCase):
    """ An old DB (pms_in_msg without the hold tables, mails already held): tables and index come at start,
        pms_in_msg keeps its columns (migration rule 1), old held mails show reason ''. """

    def test_old_db(self):
        backend = make_sqlite_backend(with_tables=False)
        conn = backend.conn
        from sql_db.sql_str import SQLITE_CREATE_PMS_IN_MAIL_TAB
        conn.execute(SQLITE_CREATE_PMS_IN_MAIL_TAB)
        conn.execute("INSERT INTO pms_in_msg (BID, from_call, to_call, size, typ, flag, rx_time) "
                     "VALUES ('A00001MD1BBS', 'MD1ABC', 'MD3XYZ', 5, 'P', 'H', '2026-12-01 10:00:00');")
        conn.commit()
        cols = [r[1] for r in conn.execute("PRAGMA table_info(pms_in_msg);")]
        db = _bare_database(backend, mysql=False)
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('bbs')
        self.assertEqual([r[1] for r in conn.execute("PRAGMA table_info(pms_in_msg);")], cols)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table';")}
        self.assertTrue({'pms_in_hold', 'pms_hold_log'} <= tables)
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index';")}
        self.assertIn('idx_pmsin_flag', indexes)
        self.assertEqual(db.bbs_hold_list()[0][9], '')
        self.assertEqual(db.bbs_hold_counts(), (1, 1, 0, '2026-12-01 10:00:00'))
        self.assertEqual(db.bbs_hold_apply(['A00001MD1BBS'], 'discard', 'MD1ABC', 'GUI'), ['A00001MD1BBS'])
        self.assertEqual(db.bbs_hold_apply(['A00001MD1BBS'], 'restore', 'MD1ABC', 'GUI'), ['A00001MD1BBS'])

    def test_tables_created_at_first_use(self):
        backend = make_sqlite_backend(with_tables=False)
        from sql_db.sql_str import SQLITE_CREATE_PMS_IN_MAIL_TAB
        backend.conn.execute(SQLITE_CREATE_PMS_IN_MAIL_TAB)
        db = _bare_database(backend, mysql=False)
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(mail(db, 'A00001MD1BBS'))                  # without check_tables_exists before
        self.assertEqual(db.bbs_hold_log_list()[0][3], 'hold')


class TestHoldDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertEqual(db.bbs_hold_list(), [])
        self.assertIsNone(db.bbs_hold_counts())
        self.assertIsNone(db.bbs_hold_get('A00001MD1BBS'))
        self.assertEqual(db.bbs_hold_apply(['A00001MD1BBS'], 'release', 'MD1ABC', 'GUI'), [])
        self.assertIsNone(db.bbs_hold_by_bid('A00001MD1BBS', 'NO_ROUTE', 'MD1ABC'))
        self.assertEqual(db.bbs_hold_log_list(), [])
        self.assertIsNone(db.bbs_hold_log_prune(90))
        self.assertFalse(mail(db, 'A00001MD1BBS'))
        with self.assertRaises(ValueError):                         # a wrong call stays an error
            db.bbs_hold_apply(['A00001MD1BBS'], 'nope')


class TestHoldMySQL(unittest.TestCase):

    def test_placeholders(self):
        db, fake = make_mysql_db(case=self, result=[])
        db._hold_ready = True
        self.assertEqual(db.bbs_hold_apply(['A00001MD1BBS'], 'release', 'MD1ABC', 'GUI'), [])
        db.bbs_hold_get('A00001MD1BBS')
        self.assertIsNone(db.bbs_hold_by_bid('A00001MD1BBS', 'NO_ROUTE', 'MD1ABC'))
        db.bbs_hold_list(5)
        db.bbs_hold_log_prune(90, now=T0)
        for query, data in fake.queries:
            self.assertNotIn('A00001MD1BBS', query)
            self.assertNotIn('MD1ABC', query)


class TestKeepDays(unittest.TestCase):

    def test_rule(self):
        for value, result in ((0, 0), (90, 90), (3650, 3650), (3651, 3650), (-1, 90), ('30', 30), ('x', 90),
                              (None, 90), (True, 90)):
            with self.subTest(value=value):
                self.assertEqual(hold_log_keep_days(value), result)


if __name__ == '__main__':
    unittest.main()
