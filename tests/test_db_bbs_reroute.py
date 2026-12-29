"""
pms_fwd_reroute (PRIO 154 T3, R80, bbs_forward.md 3.8.1, BBS>KOORDINATION-516): one automatic reroute per BID.
The mark is atomic, mark and new queue row are one transaction. RerouteCases also run live on MySQL
(test_db_mysql_live). Invented calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db
from sql_db.db_bbs_reroute import REROUTE_FOR_MAX
from test_db_bbs_fwd_move import BID, add_row, rows

T0 = 1798500000.0


def marks(db):
    return db._send_query("SELECT BID, from_partner, to_partner, reason FROM pms_fwd_reroute ORDER BY BID;") or []


class RerouteCases:
    """ self.db: SQL_Database with the bbs tables, pms_fwd_q and pms_fwd_reroute empty. """

    def test_take_with_new_partner(self):
        old = add_row(self.db, 'MD2BBS', flag='R')
        before = rows(self.db)[old]
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'ok')
        got = rows(self.db)
        self.assertEqual(sorted(got), [old, f'{BID}-MD4BBS'])
        self.assertEqual(got[old], before)                                  # refused row keeps R
        new = got[f'{BID}-MD4BBS']
        self.assertEqual((new['fwd_bbs_call'], new['flag'], new['try'], new['tx_time']), ('MD4BBS', 'F', 0, ''))
        for col in ('BID', 'MID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'type'):
            self.assertEqual(new[col], before[col], col)
        self.assertEqual(self.db.bbs_reroute_get(BID), {'bid': BID, 'from_partner': 'MD2BBS', 'to_partner': 'MD4BBS',
                                                        'reason': 'fs_r', 'ts': T0})
        self.assertTrue(lock_is_free(self.db))

    def test_second_take_is_known(self):
        add_row(self.db, 'MD2BBS', flag='R')
        add_row(self.db, 'MD5BBS', flag='R')
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'ok')
        before = rows(self.db)
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD5BBS', 'MD6BBS', 'fs_r', T0 + 1), 'known')
        self.assertEqual(rows(self.db), before)                             # no third row
        self.assertEqual(marks(self.db), [(BID, 'MD2BBS', 'MD4BBS', 'fs_r')])

    def test_no_way_writes_mark_only(self):
        add_row(self.db, 'MD2BBS', flag='R')
        before = rows(self.db)
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', '', 'fs_r', T0), 'ok')
        self.assertEqual(rows(self.db), before)
        self.assertEqual(self.db.bbs_reroute_get(BID)['to_partner'], '')
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'known')

    def test_collision_writes_nothing(self):
        add_row(self.db, 'MD2BBS', flag='R')
        add_row(self.db, 'MD4BBS', flag='S+')                               # target has the BID already
        before = rows(self.db)
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'error')
        self.assertEqual(rows(self.db), before)
        self.assertEqual(marks(self.db), [])                                # no mark either
        self.assertIsNone(self.db.bbs_reroute_get(BID))

    def test_missing_source_writes_nothing(self):
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'error')
        self.assertEqual((rows(self.db), marks(self.db)), ({}, []))

    def test_insert_failure_rolls_back_the_mark(self):
        add_row(self.db, 'MD2BBS', flag='R')
        real = self.db._run

        def broken(query, data=None, commit=False):
            if query.startswith("INSERT INTO pms_fwd_q"):
                raise RuntimeError('boom')
            return real(query, data, commit)
        with mock.patch.object(self.db, '_run', side_effect=broken):
            self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0), 'error')
        self.assertEqual(marks(self.db), [])
        self.assertEqual(list(rows(self.db)), [f'{BID}-MD2BBS'])
        self.assertTrue(lock_is_free(self.db))

    def test_parallel_takes_make_one_reroute(self):
        add_row(self.db, 'MD2BBS', flag='R')
        add_row(self.db, 'MD5BBS', flag='R')
        results, start = [], threading.Barrier(2)

        def take(src, dst):
            start.wait()
            results.append(self.db.bbs_reroute_take(BID, src, dst, 'fs_r', T0))
        threads = [threading.Thread(target=take, args=a) for a in (('MD2BBS', 'MD4BBS'), ('MD5BBS', 'MD6BBS'))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(sorted(results), ['known', 'ok'])
        self.assertEqual(len(rows(self.db)), 3)
        self.assertEqual(len(marks(self.db)), 1)

    def test_for_and_cleanup(self):
        for n, ts in enumerate((T0 - 100, T0 - 10, T0)):
            self.assertEqual(self.db.bbs_reroute_take(f'B{n}', 'MD2BBS', '', 'fs_r', ts), 'ok')
        got = self.db.bbs_reroute_for(['B0', 'B2', 'X9', 'B2'])
        self.assertEqual(sorted(got), ['B0', 'B2'])
        self.assertEqual(got['B2']['ts'], T0)
        self.assertEqual(self.db.bbs_reroute_for([]), {})
        with self.assertRaises(ValueError):
            self.db.bbs_reroute_for([f'B{n}' for n in range(REROUTE_FOR_MAX + 1)])
        self.assertEqual(len(self.db.bbs_reroute_for([f'B{n}' for n in range(REROUTE_FOR_MAX)])), 3)
        self.assertEqual(self.db.bbs_reroute_cleanup(T0 - 5), 2)
        self.assertEqual(self.db.bbs_reroute_cleanup(T0 - 5), 0)
        self.assertEqual([m[0] for m in marks(self.db)], ['B2'])

    def test_bad_arguments(self):
        self.assertEqual(self.db.bbs_reroute_take('', 'MD2BBS', '', 'fs_r', T0), 'error')
        self.assertEqual(self.db.bbs_reroute_take(BID, '', '', 'fs_r', T0), 'error')
        self.assertEqual(self.db.bbs_reroute_take(BID, 'MD2BBS', '', 'fs_r', 'x'), 'error')
        self.assertEqual(marks(self.db), [])


class TestRerouteSQLite(RerouteCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_db_off(self):
        self.db.db = None
        self.assertIsNone(self.db.bbs_reroute_take(BID, 'MD2BBS', 'MD4BBS', 'fs_r', T0))
        self.assertIsNone(self.db.bbs_reroute_get(BID))
        self.assertEqual(self.db.bbs_reroute_for([BID]), {})
        self.assertEqual(self.db.bbs_reroute_cleanup(T0), 0)

    def test_fwdid_too_long(self):
        long_bid = 'A' * 12
        add_row(self.db, 'MD2BBS', flag='R', bid=long_bid)
        self.assertEqual(self.db.bbs_reroute_take(long_bid, 'MD2BBS', 'MD44BBS-15', 'fs_r', T0), 'error')
        self.assertEqual(marks(self.db), [])


class TestRerouteMysqlQuery(unittest.TestCase):

    def test_placeholders_only(self):
        db, fake = make_mysql_db(self, result=[])
        db.bbs_reroute_get("B'1")
        query, data = fake.queries[-1]
        self.assertEqual(data, ("B'1",))
        self.assertNotIn("B'1", query)
        db.bbs_reroute_cleanup(T0)
        query, data = fake.queries[-1]
        self.assertEqual(data, (T0,))


if __name__ == '__main__':
    unittest.main()
