"""
Housekeeping of the BBS, DB part (A7, R83, sql_db/db_bbs_hk.py): candidates in portions, 'X' with pms_in_hk,
restore, final delete in one transaction with bbs_bid 'D'. Safety in SQL: open queue rows and center marks.
Invented data only (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from sql_db.db_bbs_hk import HK_PORTION_MAX, HK_QUEUE_OPEN
from sql_db.db_main import SQL_Database
from test_db_bbs_fwd_move import add_row

T0 = 1798500000.0


def add_mail(db, bid, flag='IN', typ='P', rx='2026-01-02 03:04:05'):
    db._commit_query_bin("INSERT INTO pms_in_msg (BID, from_call, to_call, subject, msg, time, rx_time, flag, typ) "
                         "VALUES (%s, 'MD1ABC', 'MD3XYZ', 'test', %s, %s, %s, %s, %s);",
                         (bid, b'text', rx, rx, flag, typ))
    return db._run("SELECT MAX(MSGID) FROM pms_in_msg;")[0][0]


def add_out(db, bid):
    db._commit_query_bin("INSERT INTO pms_out_msg (BID, from_call, to_call, type, flag) "
                         "VALUES (%s, 'MD1ABC', 'MD3XYZ', 'P', 'S+');", (bid,))


def flag(db, msgid):
    ret = db._send_query_bin("SELECT flag FROM pms_in_msg WHERE MSGID = %s;", (msgid,))
    return ret[0][0] if ret else None


def count(db, table, where='1=1', data=None):
    return db._run(f"SELECT COUNT(*) FROM {table} WHERE {where};", data)[0][0]


class HkCases:
    """ self.db: SQL_Database with the bbs tables, empty. """

    def test_candidates_portions(self):
        ids = [add_mail(self.db, f'MD1B{i:04d}') for i in range(5)]
        first = self.db.bbs_hk_candidates(0, 2)
        self.assertEqual([c['msgid'] for c in first], ids[:2])
        rest = self.db.bbs_hk_candidates(first[-1]['msgid'], 10)
        self.assertEqual([c['msgid'] for c in rest], ids[2:])
        c = first[0]
        self.assertEqual((c['bid'], c['typ'], c['flag'], c['new'], c['rx_time'], c['to_call']),
                         ('MD1B0000', 'P', 'IN', True, '2026-01-02 03:04:05', 'MD3XYZ'))
        self.assertEqual((c['open_q'], c['marked'], c['hk_ts'], c['trash_ts']), (False, False, None, None))
        self.assertNotIn('msg', c)

    def test_candidates_skip_drafts_and_flags(self):
        add_mail(self.db, 'MD1E0001', flag='E')
        held = add_mail(self.db, 'MD1H0001', flag='H')
        self.assertEqual([c['msgid'] for c in self.db.bbs_hk_candidates()], [held])

    def test_candidates_see_queue_and_marks(self):
        a = add_mail(self.db, 'MD1Q0001')
        b = add_mail(self.db, 'MD1Q0002')
        m = add_mail(self.db, 'MD1Q0003')
        add_row(self.db, 'MD2BBS', flag='F', bid='MD1Q0001')
        add_row(self.db, 'MD2BBS', flag='S+', bid='MD1Q0002')           # sent: not open
        add_row(self.db, 'MD2BBS', flag='F', bid='MD1Q00020')           # other BID with the same start
        self.assertTrue(self.db.bbs_mark_set('MD1Q0003', 'MC:I'))
        by = {c['msgid']: c for c in self.db.bbs_hk_candidates()}
        self.assertEqual((by[a]['open_q'], by[b]['open_q'], by[m]['open_q']), (True, False, False))
        self.assertEqual((by[a]['marked'], by[m]['marked']), (False, True))

    def test_expire_and_restore(self):
        a = add_mail(self.db, 'MD1X0001', flag='S+')
        self.assertEqual(self.db.bbs_hk_expire([a], now=T0), [a])
        self.assertEqual(flag(self.db, a), 'X')
        self.assertEqual(self.db.bbs_hk_candidates()[0]['hk_ts'], T0)
        self.assertEqual(self.db.bbs_hk_expire([a], now=T0 + 1), [])    # already X
        self.assertEqual(self.db.bbs_hk_counts(), {'X': 1, 'DL': 0})
        self.assertEqual(self.db.bbs_hk_restore([a]), [a])
        self.assertEqual(flag(self.db, a), 'S+')
        self.assertEqual(count(self.db, 'pms_in_hk'), 0)
        self.assertEqual(self.db.bbs_hk_restore([a]), [])

    def test_expire_never_touches_protected(self):
        ids = {f: add_mail(self.db, f'MD1N000{i}', flag=f) for i, f in enumerate(('DL', 'H', 'E'))}
        q = add_mail(self.db, 'MD1N0009')
        add_row(self.db, 'MD2BBS', flag='SW', bid='MD1N0009')
        k = add_mail(self.db, 'MD1N0008')
        self.db.bbs_mark_set('MD1N0008', 'MC:I')
        self.assertEqual(self.db.bbs_hk_expire(list(ids.values()) + [q, k], now=T0), [])
        self.assertEqual([flag(self.db, i) for i in ids.values()], ['DL', 'H', 'E'])
        self.assertEqual(count(self.db, 'pms_in_hk'), 0)

    def test_purge_final(self):
        a = add_mail(self.db, 'MD1P0001')
        add_out(self.db, 'MD1P0001')
        add_row(self.db, 'MD2BBS', flag='S+', bid='MD1P0001')
        self.db.bbs_add_in_marks('MD1P0001', ['PF_HEARD:MD2BBS'])
        self.db.bbs_hk_expire([a], now=T0)
        keep = add_mail(self.db, 'MD1P0002')                            # active: stays
        self.assertEqual(self.db.bbs_hk_purge([a, keep]), [(a, 'MD1P0001')])
        self.assertIsNone(flag(self.db, a))
        self.assertEqual(flag(self.db, keep), 'IN')
        for table in ('pms_in_hk', 'pms_in_mark'):
            self.assertEqual(count(self.db, table), 0, table)
        self.assertEqual(count(self.db, 'pms_out_msg', 'BID = %s', ('MD1P0001',)), 0)
        self.assertEqual(count(self.db, 'pms_fwd_q', 'BID = %s', ('MD1P0001',)), 0)
        self.assertEqual(self.db.bbs_bid_get('MD1P0001')[4], 'D')    # the BID stays known
        self.assertTrue(self.db.bbs_bid_exists('MD1P0001'))

    def test_purge_known_bid_gets_d(self):
        self.db.bbs_bid_add_foreign('MD1P0003', 5, 'R')
        a = add_mail(self.db, 'MD1P0003', flag='DL')
        self.assertEqual(len(self.db.bbs_hk_purge([a])), 1)
        self.assertEqual(self.db.bbs_bid_get('MD1P0003')[4], 'D')

    def test_purge_keeps_open_queue_and_marked(self):
        q = add_mail(self.db, 'MD1P0004', flag='DL')
        add_row(self.db, 'MD2BBS', flag='$', bid='MD1P0004')
        k = add_mail(self.db, 'MD1P0005', flag='DL')
        self.db.bbs_mark_set('MD1P0005', 'MC:I')
        self.assertEqual(self.db.bbs_hk_purge([q, k]), [])
        self.assertEqual((flag(self.db, q), flag(self.db, k)), ('DL', 'DL'))
        self.assertEqual(count(self.db, 'pms_fwd_q'), 1)

    def test_purge_second_copy_keeps_rows(self):
        a = add_mail(self.db, 'MD1P0006', flag='DL')
        b = add_mail(self.db, 'MD1P0006', flag='IN')                    # same BID twice (old data)
        add_out(self.db, 'MD1P0006')
        self.assertEqual(self.db.bbs_hk_purge([a]), [(a, 'MD1P0006')])
        self.assertEqual(flag(self.db, b), 'IN')
        self.assertEqual(count(self.db, 'pms_out_msg', 'BID = %s', ('MD1P0006',)), 1)

    def test_purge_rolls_back(self):
        a = add_mail(self.db, 'MD1P0007', flag='DL')
        add_out(self.db, 'MD1P0007')
        with mock.patch.object(type(self.db), '_hk_bid_deleted', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.db.bbs_hk_purge([a])
        self.assertEqual(flag(self.db, a), 'DL')
        self.assertEqual(count(self.db, 'pms_out_msg'), 1)
        self.assertTrue(lock_is_free(self.db))

    def test_expire_parallel_once(self):
        a = add_mail(self.db, 'MD1T0001')
        out = []
        threads = [threading.Thread(target=lambda: out.append(self.db.bbs_hk_expire([a], now=T0)))
                   for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(out), [[], [a]])
        self.assertEqual(count(self.db, 'pms_in_hk'), 1)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            self.db.bbs_hk_candidates(0, HK_PORTION_MAX + 1)
        with self.assertRaises(ValueError):
            self.db.bbs_hk_candidates(0, 0)
        with self.assertRaises(ValueError):
            self.db.bbs_hk_expire(range(HK_PORTION_MAX + 1))
        with self.assertRaises(ValueError):
            self.db.bbs_hk_purge(['x'])
        self.assertEqual(self.db.bbs_hk_expire([]), [])


class TestHkSQLite(HkCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.bbs_hk_candidates(), [])
        self.assertEqual(self.db.bbs_hk_expire([1]), [])
        self.assertEqual(self.db.bbs_hk_restore([1]), [])
        self.assertEqual(self.db.bbs_hk_purge([1]), [])
        self.assertEqual(self.db.bbs_hk_counts(), {})

    def test_queue_flags_match_gui(self):
        self.assertEqual(tuple(HK_QUEUE_OPEN), tuple(SQL_Database.FWD_Q_GUI_ACTIVE_FLAGS))

    def test_queue_check_uses_key(self):
        open_sql, data = self.db._hk_open_sql('m')
        plan = self.db._run(f"EXPLAIN QUERY PLAN SELECT m.MSGID FROM pms_in_msg m WHERE {open_sql};", data)
        text = ' '.join(str(r[-1]) for r in plan)
        self.assertIn('pms_fwd_q', text)
        self.assertRegex(text, r'q USING (INDEX sqlite_autoindex_pms_fwd_q_1|PRIMARY KEY)')

    def test_table_created_at_first_use(self):
        self.db._run("DROP TABLE pms_in_hk;", commit=True)
        self.db._hk_ready = False
        a = add_mail(self.db, 'MD1F0001')
        self.assertEqual(self.db.bbs_hk_expire([a], now=T0), [a])
        self.assertEqual(count(self.db, 'pms_in_hk'), 1)


class TestHkMysqlQuery(unittest.TestCase):

    def test_placeholders_only(self):
        db, fake = make_mysql_db(self, result=[])
        db._hk_ready = db._hold_ready = True
        db.bbs_hk_candidates(7, 10)
        query, data = fake.queries[-1]
        self.assertIn("CONCAT(m.BID, '-')", query)
        self.assertNotIn('||', query)
        self.assertEqual(data[-1], 10)
        self.assertIn(7, data)


if __name__ == '__main__':
    unittest.main()
