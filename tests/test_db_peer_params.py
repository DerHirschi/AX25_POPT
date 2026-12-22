"""
Peer parameter table (R43, spec doc/protokolle/AX25_GEGENSTATION_PARAMETER.md section 2, 5, 7; row format of
DEV-UserDB, USERDB>DB-20): rows round trip, put and update in one transaction, limit with eviction, clean-up after
365 days, nothing created by reads, delete or the purge, schema of both backends. All calls and values invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import threading
import unittest
from unittest import mock

from db_fixtures import lock_is_free, make_memory_db
from sql_db.db_main import popt_schema
from sql_db.db_peer_params import (COLUMNS, DATA_MAX, KEEP_MAX, PEER_PARAMS_KEEP_DAYS, PEER_PARAMS_MAX, clean_row,
                                   peer_params_tables)

T0 = 1_798_000_000
DAY = 86400
# the columns DEV-UserDB's record_to_row writes (UserDB/peer_params.py ROW_COLUMNS, 96a4fc02)
USERDB_ROW_COLUMNS = ('callsign', 'port_id', 'ver', 'first_seen', 'last_seen', 'links', 't1_med', 'resp_med',
                      't3_med', 'n2_med', 'maxframe_min', 'paclen_min', 'modulo', 'dama', 'sw', 'data')


def row(call='MD2XYZ', port=1, last_seen=T0, **kw):
    r = dict(callsign=call, port_id=port, ver=1, first_seen=T0 - DAY, last_seen=last_seen, links=2, t1_med=4.0,
             resp_med=None, t3_med=180.0, n2_med=None, maxframe_min=4, paclen_min=236, modulo=8, dama=None,
             sw='MD-Soft 1.2', data=json.dumps({'samples': {'t1': [[4.0, 1.0, T0, 0], [3.2, 0.5, T0, 1]]},
                                                 'xid': {}}))
    r.update(kw)
    return r


def tables(db) -> set:
    return {r[0] for r in db.db.conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'index')")}


class TestRow(unittest.TestCase):

    def test_columns_are_those_of_userdb(self):
        self.assertEqual(COLUMNS, USERDB_ROW_COLUMNS)

    def test_call_upper_sw_cut_bool_as_int(self):
        v = dict(zip(COLUMNS, clean_row(row(call='md2xyz-15', sw='x' * 100, dama=True))))
        self.assertEqual(v['callsign'], 'MD2XYZ-15')
        self.assertEqual(len(v['sw']), 40)
        self.assertEqual(v['dama'], 1)

    def test_bad_rows_raise(self):
        for bad in (dict(callsign='MD2 XYZ'), dict(callsign=''), dict(callsign='MD2XYZ-123'), dict(port_id='1'),
                    dict(port_id=True), dict(port_id=40000), dict(t1_med='4'), dict(t1_med=float('nan')),
                    dict(maxframe_min=4.5), dict(modulo=300), dict(last_seen=None), dict(data=b'{}'),
                    dict(data='x' * (DATA_MAX + 1)), dict(extra=1)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    clean_row(row(**bad))
        with self.assertRaises(ValueError):
            clean_row(['MD2XYZ'])


class TestTable(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def get(self, call='MD2XYZ', port=1):
        rows = self.db.peer_params_get(call, port)
        return rows[0] if rows else None

    def test_reads_delete_and_purge_create_nothing(self):
        self.assertEqual(self.db.peer_params_get('MD2XYZ', 1), [])
        self.assertEqual(self.db.peer_params_get('MD2XYZ'), [])
        self.assertEqual(self.db.peer_params_purge(now=T0), 0)
        self.assertEqual(self.db.peer_params_delete('MD2XYZ'), 0)
        self.assertEqual(self.db.peer_params_count(), 0)
        self.assertNotIn('peer_params', tables(self.db))

    def test_first_write_creates_table_and_index(self):
        self.assertEqual(self.db.peer_params_put([row()]), 1)
        self.assertTrue({'peer_params', 'idx_peerpar_last'} <= tables(self.db))
        self.assertEqual(self.get('md2xyz'), row())
        self.assertTrue(lock_is_free(self.db))

    def test_key_is_call_and_port(self):
        self.db.peer_params_put([row(port=2, paclen_min=128), row(port=1), row(call='MD2XYZ-1')])
        got = self.db.peer_params_get('MD2XYZ')
        self.assertEqual([(r['port_id'], r['paclen_min']) for r in got], [(1, 236), (2, 128)])
        self.assertEqual(self.db.peer_params_count(), 3)
        self.db.peer_params_put(row(paclen_min=64, sw=None))           # replaces the whole row
        self.assertEqual((self.get()['paclen_min'], self.get()['sw']), (64, None))
        self.assertEqual(self.db.peer_params_count(), 3)

    def test_put_is_one_transaction(self):
        self.db.peer_params_put(row())
        with self.assertRaises(ValueError):
            self.db.peer_params_put([row(links=5), row(call='MD3XYZ', t1_med='bad')])
        self.assertEqual(self.get()['links'], 2)
        self.assertEqual(self.db.peer_params_count(), 1)

    def test_put_undone_when_the_limit_fails(self):
        self.db.peer_params_put(row())
        with mock.patch.object(type(self.db), '_peer_evict', side_effect=RuntimeError('disk')):
            with self.assertRaises(RuntimeError):
                self.db.peer_params_put([row(links=5), row(call='MD3XYZ')])
        self.assertEqual(self.get()['links'], 2)
        self.assertEqual(self.db.peer_params_count(), 1)
        self.assertTrue(lock_is_free(self.db))

    def test_update_sees_the_stored_row(self):
        seen = []

        def fn(old):
            seen.append(old)
            return dict(old or row(links=0), links=(old or {'links': 0})['links'] + 1)
        self.db.peer_params_update('MD2XYZ', 1, fn)
        self.db.peer_params_update('MD2XYZ', 1, fn)
        self.assertIsNone(seen[0])
        self.assertEqual(seen[1]['links'], 1)
        self.assertEqual(self.get()['links'], 2)

    def test_update_returning_none_writes_nothing(self):
        self.db.peer_params_put(row())
        self.assertIsNone(self.db.peer_params_update('MD2XYZ', 1, lambda old: None))
        self.assertEqual(self.get()['links'], 2)

    def test_failing_update_rolls_back(self):
        self.db.peer_params_put(row())

        def bad(old):
            self.db._run("UPDATE peer_params SET links = 99;", commit=True)    # inside the same transaction
            return dict(old, maxframe_min='lots')
        with self.assertRaises(ValueError):
            self.db.peer_params_update('MD2XYZ', 1, bad)
        self.assertEqual(self.get()['links'], 2)
        self.assertTrue(lock_is_free(self.db))

    def test_update_must_keep_the_key(self):
        with self.assertRaises(ValueError):
            self.db.peer_params_update('MD2XYZ', 1, lambda old: row(port=2))
        self.assertEqual(self.db.peer_params_count(), 0)

    def test_concurrent_updates_lose_nothing(self):
        self.db.peer_params_put(row(links=0))

        def link_ends():
            for _ in range(50):
                self.db.peer_params_update('MD2XYZ', 1, lambda old: dict(old, links=old['links'] + 1))
        threads = [threading.Thread(target=link_ends) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(self.get()['links'], 200)

    def test_limit_evicts_the_longest_not_seen(self):
        for n in range(5):
            self.db.peer_params_put(row(call=f'MD{n}AAA', last_seen=T0 + n), max_rows=3)
        self.assertEqual(self.db.peer_params_count(), 3)
        left = {r[0] for r in self.db._run("SELECT callsign FROM peer_params;")}
        self.assertEqual(left, {'MD2AAA', 'MD3AAA', 'MD4AAA'})
        self.db.peer_params_put(row(call='MD4AAA', last_seen=T0 + 9), max_rows=3)    # update: nothing evicted
        self.assertEqual(self.db.peer_params_count(), 3)
        self.assertEqual(PEER_PARAMS_MAX, 5000)

    def test_limit_never_evicts_rows_of_this_write(self):
        self.db.peer_params_put([row(call=f'MD{n}AAA') for n in range(3)], max_rows=3)
        self.db.peer_params_update('MD9OLD', 1, lambda old: row(call='MD9OLD', last_seen=T0 - 400 * DAY),
                                   max_rows=3)
        self.assertIsNotNone(self.get('MD9OLD'))
        self.db.peer_params_put([row(call='MD8OLD', last_seen=T0 - 500 * DAY),
                                 row(call='MD7OLD', last_seen=T0 - 500 * DAY)], max_rows=3)
        self.assertIsNotNone(self.get('MD8OLD'))
        self.assertIsNotNone(self.get('MD7OLD'))
        self.assertEqual(self.db.peer_params_count(), 3)

    def test_bulk_write_beyond_the_limit(self):
        rows = [row(call=f'MD{n % 10}B{n:03d}', last_seen=T0 + n) for n in range(KEEP_MAX + 50)]
        self.assertEqual(self.db.peer_params_put(rows, max_rows=100), len(rows))
        self.assertEqual(self.db.peer_params_count(), 100)
        newest = self.db._run("SELECT MIN(last_seen) FROM peer_params;")[0][0]
        self.assertEqual(newest, T0 + KEEP_MAX + 50 - 100)

    def test_bad_limit_raises_and_writes_nothing(self):
        for bad in (0, -1, True, 5.0):
            with self.assertRaises(ValueError):
                self.db.peer_params_put(row(), max_rows=bad)
        self.assertNotIn('peer_params', tables(self.db))

    def test_purge_after_365_days(self):
        self.assertEqual(PEER_PARAMS_KEEP_DAYS, 365)
        self.db.peer_params_put([row(call='MD1OLD', last_seen=T0 - 366 * DAY),
                                 row(call='MD1NEW', last_seen=T0 - 364 * DAY)])
        self.assertEqual(self.db.peer_params_purge(now=T0), 1)
        self.assertIsNone(self.get('MD1OLD'))
        self.assertIsNotNone(self.get('MD1NEW'))
        for bad in (0, -1, True, '365'):
            with self.assertRaises(ValueError):
                self.db.peer_params_purge(now=T0, keep_days=bad)

    def test_delete_one_port_or_all(self):
        self.db.peer_params_put([row(port=port) for port in (1, 2, 3)])
        self.assertEqual(self.db.peer_params_delete('MD2XYZ', 2), 1)
        self.assertEqual(self.db.peer_params_delete('MD2XYZ'), 2)
        self.assertEqual(self.db.peer_params_count(), 0)

    def test_db_off(self):
        self.db.db = None
        self.assertIsNone(self.db.peer_params_put(row()))
        self.assertIsNone(self.db.peer_params_update('MD2XYZ', 1, lambda old: row()))
        self.assertIsNone(self.db.peer_params_get('MD2XYZ', 1))
        self.assertIsNone(self.db.peer_params_delete('MD2XYZ'))
        self.assertIsNone(self.db.peer_params_purge())
        self.assertIsNone(self.db.peer_params_count())


class TestSchema(unittest.TestCase):

    def test_both_backends_in_popt_schema(self):
        for mysql in (False, True):
            ddl = popt_schema(mysql)['peer_params']
            self.assertEqual(ddl[0], peer_params_tables(mysql)['peer_params'])
            self.assertIn('PRIMARY KEY (`callsign`, `port_id`)', ddl[0])
        self.assertIn('ENGINE=InnoDB', popt_schema(True)['peer_params'][0])
        self.assertIn('idx_peerpar_last', popt_schema(False)['peer_params'][1])

    def test_check_tables_exists_group(self):
        db = make_memory_db(with_data=False)
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('peer_params')
        self.assertTrue({'peer_params', 'idx_peerpar_last'} <= tables(db))


if __name__ == '__main__':
    unittest.main()
