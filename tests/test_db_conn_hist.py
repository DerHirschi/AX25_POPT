"""
ConnHistory in the SQL database (Autosave V2 S3, DB part): schema on both dialects, entry format unchanged,
duplicates skipped, repeatable import in one transaction, paging and filters. All calls and values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock
from datetime import datetime, timedelta

from cfg.default_config import getNew_ConnHistory_struc
from sql_db import sql_str
from sql_db.db_conn_hist import (CONN_HIST_KEEP_DAYS, CONN_HIST_TIME_FORMAT, _parse_time, _time_text,
                                 conn_hist_keep_days, conn_hist_purge_old, conn_hist_to_row)
from sql_db.sql_Error import SQLSyntaxError
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db, pace_spy

T0 = datetime(2026, 12, 20, 10, 0, 0, 0)


def entry(n=0, call='MD1ABC', port_id=1, disco=True, typ='USER', via=('MD2DIG',)):
    """ Entry as connection_manager.update_conn_history builds it; n shifts the time by n seconds + n µs. """
    return getNew_ConnHistory_struc(
        ch_id=1 + n % 3, port_id=port_id, from_call=call, own_call='MD9OWN', via=list(via), locator='JO00aa',
        distance=42, typ=typ, conn_incoming=bool(n % 2), time=T0 + timedelta(seconds=n, microseconds=n),
        disco=disco, inter_connect=False, duration=timedelta(seconds=90) if disco else 0, tx_bytes_n=100 + n,
        rx_bytes_n=200 + n, tx_pack_n=3, rx_pack_n=4, image_typ=typ + ('-DISCO' if disco else '-CONN') + '-IN')


class TestConnHistSchema(unittest.TestCase):

    def test_created_on_start_with_indexes(self):
        db = make_memory_db(with_data=False)
        db.db.conn.execute("DROP TABLE ConnHistory")
        with self.assertLogs('PoPT', 'INFO'):
            db.check_tables_exists('conn_hist')
        conn = db.db.conn
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE tbl_name='ConnHistory'")}
        self.assertTrue({'ConnHistory', 'idx_connhist_time', 'idx_connhist_call', 'idx_connhist_port'} <= names)
        db.check_tables_exists('conn_hist')          # second start: no warning, no error
        self.assertEqual(db.conn_hist_count(), 0)

    def test_mysql_ddl(self):
        ddl = sql_str.SQL_CREATE_CONN_HIST_TAB
        self.assertIn('AUTO_INCREMENT', ddl)
        self.assertIn('UNIQUE KEY uq_connhist (time, port_id, ch_id, from_call, disco)', ddl)
        self.assertIn('KEY idx_connhist_call (from_call, time, ID)', ddl)
        self.assertEqual({mysql for _, _, _, mysql in sql_str.GROUP_INDEXES['conn_hist']}, {None})   # in the table
        self.assertNotIn('AUTOINCREMENT', ddl)
        self.assertNotIn('REAL', ddl)


class TestConnHistData(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_round_trip_keeps_format(self):
        for ent in (entry(1), entry(2, disco=False)):
            with self.subTest(disco=ent['disco']):
                rid = self.db.conn_hist_insert(dict(ent))
                self.assertIsInstance(rid, int)
                got = dict(self.db.conn_hist_page(limit=1)[0][1])
                self.assertEqual(got, ent)
        self.assertFalse(self.db.db.conn.in_transaction)

    def test_duplicate_is_skipped(self):
        self.assertGreater(self.db.conn_hist_insert(entry(1)), 0)
        self.assertEqual(self.db.conn_hist_insert(entry(1)), 0)
        self.assertEqual(self.db.conn_hist_count(), 1)

    def test_import_connection_lost(self):
        """ Review R17 NIT: the connection drops during the import - 0, never a negative count. """
        self.db.conn_hist_import([entry(n) for n in range(5)])
        def drop(query, data):
            self.db.db = None                   # as _run does after SQLConnectionError
            return None
        with mock.patch.object(self.db, '_commit_query_bin', side_effect=drop):
            self.assertEqual(self.db.conn_hist_import([entry(n) for n in range(5, 10)]), 0)

    def test_conn_and_disco_at_same_time(self):
        """ Review S7: disco is part of the key, a DISCO with the time of its CONN is not dropped. """
        self.assertGreater(self.db.conn_hist_insert(entry(1, disco=False)), 0)
        self.assertGreater(self.db.conn_hist_insert(entry(1, disco=True)), 0)
        self.assertEqual(self.db.conn_hist_import([entry(1, disco=False), entry(1, disco=True)]), 0)
        self.assertEqual(self.db.conn_hist_count(), 2)

    def test_unreadable_time_is_skipped(self):
        """ Review S7: no stand-in time, else every import run would add the entry again. """
        bad = dict(entry(1), time='yesterday')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.db.conn_hist_insert(bad), 0)
        for _ in range(2):
            with self.assertLogs('PoPT', 'WARNING') as logs:
                self.db.conn_hist_import([bad, dict(entry(2), time=None), entry(3)])
            self.assertIn('2 entries without readable time', logs.output[0])
        self.assertEqual(self.db.conn_hist_count(), 1)

    def test_whole_seconds_and_text_time(self):
        ent = dict(entry(0), time=datetime(2026, 12, 20, 10, 0, 0))
        self.db.conn_hist_insert(ent)
        self.assertEqual(self.db.conn_hist_page()[0][1]['time'], ent['time'])
        self.db.conn_hist_insert(dict(entry(5), time='2026-12-20 11:00:00'))
        self.assertEqual(self.db.conn_hist_page(limit=1)[0][1]['time'], datetime(2026, 12, 20, 11, 0, 0))

    def test_long_values_cut_to_column(self):
        long_via = ['MD%dDIGI-15' % i for i in range(12)]
        row = conn_hist_to_row(dict(entry(0), via=long_via, typ='X' * 50, image_typ='Y' * 60))
        self.assertEqual(len(row[5]), 100)
        self.assertEqual((len(row[8]), len(row[9])), (30, 40))
        self.db.conn_hist_insert(dict(entry(0), via=long_via))
        self.assertEqual(self.db.conn_hist_count(), 1)

    def test_import_is_repeatable(self):
        entries = [entry(n) for n in range(120)][::-1]          # newest first, as in the pickle list
        self.assertEqual(self.db.conn_hist_import(entries), 120)
        self.assertEqual(self.db.conn_hist_import(entries), 0)
        page = self.db.conn_hist_page(limit=500)
        ids = [rid for rid, _ in page]
        times = [e['time'] for _, e in page]
        self.assertEqual(times, sorted(times, reverse=True))      # IDs follow the time
        self.assertEqual(ids, sorted(ids, reverse=True))
        # older version wrote 5 more entries to the pickle: merge adds only those
        self.assertEqual(self.db.conn_hist_import(entries + [entry(n) for n in range(120, 125)]), 5)
        self.assertEqual(self.db.conn_hist_count(), 125)
        self.assertEqual(self.db.conn_hist_import([]), 0)

    def test_import_all_or_nothing(self):
        bad = [entry(n) for n in range(60)]
        self.db.db.conn.execute("CREATE TRIGGER stop BEFORE INSERT ON ConnHistory WHEN NEW.ch_id = 3 "
                                "BEGIN SELECT RAISE(ABORT, 'stop'); END")
        with self.assertLogs('PoPT', 'ERROR'):
            with self.assertRaises(SQLSyntaxError):
                self.db.conn_hist_import(bad)
        self.assertEqual(self.db.conn_hist_count(), 0)
        self.assertTrue(lock_is_free(self.db))

    def test_pages_follow_time_not_id(self):
        """ Review N5: older entries imported after newer ones still come in time order; keyset sees each once. """
        self.db.conn_hist_import([entry(n) for n in range(100, 130)])
        self.db.conn_hist_import([entry(n) for n in range(0, 30)])          # older, but higher IDs
        seen, before = [], None
        while True:
            page = self.db.conn_hist_page(before_id=before, limit=7)
            if not page:
                break
            seen += page
            before = page[-1][0]
        times = [e['time'] for _, e in seen]
        self.assertEqual(len(seen), 60)
        self.assertEqual(times, sorted(times, reverse=True))
        self.assertEqual(len({rid for rid, _ in seen}), 60)
        self.assertEqual(self.db.conn_hist_page(before_id=999999), [])

    def test_more_filters(self):
        """ For the MH/UserDB windows and the logbook plan (PLAN-DATEN>DB-1): call with all SSIDs, period, direction. """
        calls = ['MD1ABC', 'MD1ABC-7', 'MD1ABCD', 'MD1AB_']
        self.db.conn_hist_import([entry(n, call=calls[n % 4]) for n in range(40)])
        self.assertEqual({e['from_call'] for _, e in self.db.conn_hist_page(call_base='MD1ABC-3')},
                         {'MD1ABC', 'MD1ABC-7'})
        self.assertEqual({e['from_call'] for _, e in self.db.conn_hist_page(call_base='MD1AB_')}, {'MD1AB_'})
        with self.assertLogs('PoPT', 'INFO'):
            self.db.check_tables_exists('conn_hist')                # indexes as at start
        sent = []
        real = self.db._read                                        # long reads: read connection (U3)
        with mock.patch.object(self.db, '_read', side_effect=lambda q, d: sent.append((q, d)) or real(q, d)):
            self.db.conn_hist_page(call_base='MD1ABC')
        query, data = sent[-1]
        plan = str(self.db.db.conn.execute("EXPLAIN QUERY PLAN " + query.replace('%s', '?'), data).fetchall())
        self.assertIn('idx_connhist_call', plan)                    # CLEANUP>DB-6: no full scan
        period = self.db.conn_hist_page(since=T0 + timedelta(seconds=10), until=T0 + timedelta(seconds=20))
        self.assertEqual(sorted(e['time'].second for _, e in period), list(range(10, 20)))
        self.assertTrue(all(e['conn_incoming'] for _, e in self.db.conn_hist_page(incoming=True)))
        self.assertEqual(len(self.db.conn_hist_page(incoming=False)), 20)
        with self.assertRaises(ValueError):
            self.db.conn_hist_page(since='not a time')

    def test_paging_and_filters(self):
        self.db.conn_hist_import([entry(n, call='MD1AAA' if n % 2 else 'MD2BBB', port_id=n % 3,
                                        typ='BOX' if n < 10 else 'USER') for n in range(30)])
        first = self.db.conn_hist_page(limit=10)
        self.assertEqual(len(first), 10)
        nxt = self.db.conn_hist_page(before_id=first[-1][0], limit=10)
        self.assertEqual(len(nxt), 10)
        self.assertLess(nxt[0][0], first[-1][0])
        self.assertEqual({e['from_call'] for _, e in self.db.conn_hist_page(call='MD1AAA')}, {'MD1AAA'})
        self.assertEqual({e['port_id'] for _, e in self.db.conn_hist_page(port_id=2)}, {2})
        self.assertEqual(len(self.db.conn_hist_page(typ_like='BO%')), 10)
        self.assertEqual(self.db.conn_hist_page(call="X' OR '1'='1"), [])

    def test_delete_all(self):
        self.db.conn_hist_import([entry(n) for n in range(5)])
        self.db.conn_hist_delete_all()
        self.assertEqual(self.db.conn_hist_count(), 0)

    def test_db_off(self):
        self.db.db = None
        self.assertIsNone(self.db.conn_hist_insert(entry(1)))
        self.assertEqual(self.db.conn_hist_page(), [])
        self.assertEqual(self.db.conn_hist_count(), 0)


class TestConnHistCallCase(unittest.TestCase):
    """ Call filters are upper-cased before the query, so SQLite behaves like MySQL's case-insensitive collation
    (KOORDINATION 21.12., MySQL test plan L3d). """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.conn_hist_import([entry(1, call='MD1ABC'), entry(2, call='MD1ABC-7'), entry(3, call='MD2XYZ')])

    def test_call_filter_ignores_case(self):
        for call in ('MD1ABC', 'md1abc', ' Md1Abc '):
            with self.subTest(call=call):
                self.assertEqual([e['from_call'] for _i, e in self.db.conn_hist_page(call=call)], ['MD1ABC'])

    def test_call_base_ignores_case(self):
        for base in ('MD1ABC', 'md1abc', 'md1abc-3'):
            with self.subTest(base=base):
                got = sorted(e['from_call'] for _i, e in self.db.conn_hist_page(call_base=base))
                self.assertEqual(got, ['MD1ABC', 'MD1ABC-7'])

    def test_mysql_gets_upper_case(self):
        db, fake = make_mysql_db(self, result=[])
        db.conn_hist_page(call='md1abc', call_base='md2xyz-1')
        _query, data = [q for q in fake.queries if 'FROM ConnHistory' in q[0]][-1]
        self.assertIn('MD1ABC', data)
        self.assertIn('MD2XYZ', data)
        self.assertNotIn('md1abc', data)


class TestConnHistTimeText(unittest.TestCase):
    """ Fast path (isoformat/fromisoformat, CLEANUP>DB-7) gives exactly what strftime/strptime gave. """

    TIMES = (T0, datetime(2026, 1, 2, 3, 4, 5, 6), datetime(2026, 12, 31, 23, 59, 59, 999999),
             datetime(1000, 1, 1), datetime(9999, 12, 31, 23, 59, 59, 1))

    def test_write_same_as_strftime(self):
        for t in self.TIMES:
            self.assertEqual(_time_text(t), t.strftime(CONN_HIST_TIME_FORMAT))
        self.assertEqual(_time_text(T0), '2026-12-20 10:00:00.000000')

    def test_read_same_as_strptime(self):
        for t in self.TIMES:
            text = t.strftime(CONN_HIST_TIME_FORMAT)
            self.assertEqual(_parse_time(text), datetime.strptime(text, CONN_HIST_TIME_FORMAT))
            self.assertIsNone(_parse_time(text).tzinfo)

    def test_read_falls_back_to_strptime(self):
        # 1-5 fraction digits: fromisoformat before Python 3.11 refuses them, strptime reads them
        self.assertEqual(_parse_time('2026-12-20 10:00:00.5'), datetime(2026, 12, 20, 10, 0, 0, 500000))
        with self.assertRaises(ValueError):
            _parse_time('not a time')

    def test_aware_time_written_as_before(self):
        from datetime import timezone
        t = datetime(2026, 12, 20, 10, 0, 0, 7, tzinfo=timezone.utc)
        self.assertEqual(_time_text(t), '2026-12-20 10:00:00.000007')


class TestConnHistRetention(unittest.TestCase):
    """ Retention (KOORDINATION 21.12.): conn_hist_keep_days, factory 365, 0 = never; deleted in windows. """

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        # 30 entries one day apart: T0 - 29 days ... T0
        self.db.conn_hist_import([dict(entry(n), time=T0 - timedelta(days=n)) for n in range(30)])

    def times(self):
        return sorted(e['time'] for _i, e in self.db.conn_hist_page(limit=100))

    def test_delete_older_in_windows(self):
        statements = []
        orig = self.db._commit_query_bin
        self.db._commit_query_bin = lambda q, d: statements.append(q) or orig(q, d)
        paced = pace_spy(self.db)
        stop = lambda: False                                            # noqa: E731
        self.assertEqual(self.db.conn_hist_delete_older(T0 - timedelta(days=9, hours=12), batch=7,
                                                        should_stop=stop), 20)
        self.assertEqual(paced, [(stop, True)] * 2)                     # R44: between the 3 windows, lock free
        self.assertEqual(len([q for q in statements if q.startswith('DELETE')]), 3)     # 7 + 7 + 6
        self.assertEqual(self.times()[0], T0 - timedelta(days=9))
        self.assertEqual(self.db.conn_hist_count(), 10)
        self.assertTrue(lock_is_free(self.db))

    def test_nothing_old(self):
        self.assertEqual(self.db.conn_hist_delete_older(T0 - timedelta(days=100)), 0)
        self.assertEqual(self.db.conn_hist_delete_older(None), 0)
        self.assertEqual(self.db.conn_hist_count(), 30)

    def test_time_text_and_bad_time(self):
        self.assertEqual(self.db.conn_hist_delete_older('2026-12-11 10:00:00'), 20)     # time text, like stored
        with self.assertRaises(ValueError):
            self.db.conn_hist_delete_older('yesterday')

    def test_should_stop(self):
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 1                                          # one window, then stop
        self.assertEqual(self.db.conn_hist_delete_older(T0, batch=5, should_stop=stop), 5)
        self.assertEqual(self.db.conn_hist_count(), 25)

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.conn_hist_delete_older(T0), 0)

    def test_purge_old(self):
        with self.assertLogs('PoPT', 'DEBUG') as logs:
            self.assertEqual(conn_hist_purge_old(self.db, keep_days=10, now=T0 + timedelta(hours=1)), 20)
        lines = [r for r in logs.records if 'ConnHistory' in r.getMessage()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].levelname, 'DEBUG')                     # the nightly job logs INFO (CORE>DB-3)
        self.assertIn('20 entries', lines[0].getMessage())
        self.assertNotIn('MD1ABC', lines[0].getMessage())                 # count only, no data
        self.assertEqual(self.db.conn_hist_count(), 10)

    def test_purge_never_and_defaults(self):
        self.assertEqual(conn_hist_purge_old(self.db, keep_days=0, now=T0 + timedelta(days=999)), 0)
        self.assertEqual(self.db.conn_hist_count(), 30)
        self.assertEqual(conn_hist_purge_old(None, keep_days=10), 0)
        self.assertEqual(CONN_HIST_KEEP_DAYS, 365)
        self.assertEqual(conn_hist_purge_old(self.db, now=T0 + timedelta(days=350, hours=12)), 15)   # factory 365 d: n >= 15
        for raw, days in ((None, 365), ('x', 365), (-1, 365), ('30', 30), (0, 0), (10 ** 9, 36500)):
            self.assertEqual(conn_hist_keep_days(raw), days, raw)


class RouteStatsCases:
    """ E5 conn_hist_route_stats (DB>STATISTIK-5); also live on MySQL (test_db_mysql_live). self.db: empty table. """

    def fill(self):
        rows = []
        for n in range(6):                                  # MD1ABC via MD2DIG: 6 connects, 4 ok
            rows.append(entry(10 * n, disco=False))
            short = n >= 4                                  # 2 disconnects of 10 s: not ok
            rows.append(dict(entry(10 * n + 1), duration=timedelta(seconds=10 if short else 90)))
        rows.append(entry(100, disco=False, via=()))        # MD1ABC direct: 1 connect, no disconnect yet
        rows.append(entry(200, disco=False, via=('MD2DIG', 'MD3DIG')))  # two digis
        rows.append(dict(entry(201, via=('MD2DIG', 'MD3DIG')), tx_bytes_n=0, rx_bytes_n=0))   # no data: not ok
        rows.append(entry(300, call='MD5XYZ', port_id=2, disco=False))
        rows.append(entry(301, call='MD5XYZ', port_id=2))
        rows.append(entry(5000, disco=False))               # outside the time window below
        rows.append(dict(entry(400, call='MD6INT', disco=False), inter_connect=True))  # inter-connect
        rows.append(dict(entry(401, call='MD6INT'), inter_connect=True))
        self.assertEqual(self.db.conn_hist_import(rows), len(rows))

    def test_route_stats(self):
        self.fill()
        until = T0 + timedelta(seconds=1000)
        got = self.db.conn_hist_route_stats(T0, until)
        self.assertEqual([(r['from_call'], r['port_id'], r['via'], r['connects'], r['discos'], r['ok']) for r in got],
                         [('MD1ABC', 1, 'MD2DIG', 6, 6, 4), ('MD1ABC', 1, '', 1, 0, 0),
                          ('MD1ABC', 1, 'MD2DIG,MD3DIG', 1, 1, 0), ('MD5XYZ', 2, 'MD2DIG', 1, 1, 1)])
        first = got[0]
        self.assertEqual(first['own_call'], 'MD9OWN')
        self.assertAlmostEqual(first['sum_duration_s'], 4 * 90 + 2 * 10)
        self.assertEqual(first['tx_bytes'], sum(100 + 10 * n + 1 for n in range(6)))   # disconnect rows only
        self.assertEqual(first['rx_bytes'], sum(200 + 10 * n + 1 for n in range(6)))
        self.assertEqual((first['first'][:19], first['last'][:19]), ('2026-12-20 10:00:00', '2026-12-20 10:00:51'))
        self.assertEqual(self.db.conn_hist_route_stats(until, until + timedelta(days=1))[0]['connects'], 1)
        inter = [r for r in self.db.conn_hist_route_stats(T0, until, inter=True) if r['from_call'] == 'MD6INT']
        self.assertEqual([(r['connects'], r['discos'], r['ok']) for r in inter], [(1, 1, 1)])   # only with inter=True
        self.assertTrue(lock_is_free(self.db))

    def test_route_stats_filters_and_limit(self):
        self.fill()
        until = T0 + timedelta(days=1)
        self.assertEqual({r['from_call'] for r in self.db.conn_hist_route_stats(T0, until, port_id=2)}, {'MD5XYZ'})
        got = self.db.conn_hist_route_stats(T0.strftime('%Y-%m-%d %H:%M:%S'), until, call='md1abc')
        self.assertEqual({r['from_call'] for r in got}, {'MD1ABC'})
        self.assertEqual(len(self.db.conn_hist_route_stats(T0, until, limit=2)), 2)
        self.assertEqual(self.db.conn_hist_route_stats(T0, until, call="X' OR 1=1 --"), [])
        with self.assertRaises(ValueError):
            self.db.conn_hist_route_stats('yesterday', until)


class TestRouteStatsSQLite(RouteStatsCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_index_used(self):
        # E5: no new index needed, the query never scans the whole table
        conn = self.db.db.conn
        base = ("SELECT from_call, COUNT(*) FROM ConnHistory WHERE time >= ? AND time < ? {} "
                "GROUP BY from_call, own_call, port_id, via")
        # the planner picks one of the indexes (all lead with time or with the filter column, the UNIQUE key starts
        # with time) - never a full scan; wording differs per SQLite version (3.31: 'SEARCH TABLE')
        idx = ('idx_connhist_time', 'idx_connhist_port', 'idx_connhist_call', 'sqlite_autoindex_ConnHistory')
        for extra in ('', 'AND port_id = 1', "AND from_call = 'MD1ABC'"):
            plan = ' '.join(str(r[-1]) for r in conn.execute('EXPLAIN QUERY PLAN ' + base.format(extra), ('a', 'b')))
            self.assertTrue(any('INDEX ' + i in plan for i in idx), plan)
            self.assertNotRegex(plan, r'SCAN (TABLE )?ConnHistory', plan)

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.conn_hist_route_stats(T0, T0 + timedelta(days=1)), [])


class TestConnHistMySql(unittest.TestCase):

    def test_route_stats_placeholders(self):
        db, fake = make_mysql_db(self, result=[])
        self.assertEqual(db.conn_hist_route_stats(T0, T0 + timedelta(days=1), port_id=1, call='MD1ABC'), [])
        query, data = [(q, d) for q, d in fake.queries if 'GROUP BY' in q][0]
        self.assertNotIn('MD1ABC', query)
        self.assertEqual(query.count('%s'), len(data))
        self.assertEqual((data[0], data[-2], data[-1]), (30, 'MD1ABC', 10000))


class TestConnHistMySql(unittest.TestCase):

    def test_placeholders_and_dialect(self):
        db, fake = make_mysql_db(self, result=[(0,)])
        db.conn_hist_insert(entry(1))
        db.conn_hist_import([entry(n) for n in range(60)])
        fake.result = []
        self.assertEqual(db.conn_hist_page(before_id=9, port_id=1, call='MD1ABC', typ_like='U%', limit=5), [])
        inserts = [q for q, _ in fake.queries if 'INTO ConnHistory' in q]
        self.assertEqual(len(inserts), 1 + 2)                     # 60 rows -> 2 statements of up to 50
        self.assertTrue(all(q.startswith('INSERT IGNORE INTO') for q in inserts))
        for query, data in fake.queries:
            self.assertNotIn('MD1ABC', query)
        self.assertEqual(fake.commits, 2)                         # insert + one import transaction

    def test_delete_older_placeholders(self):
        db, fake = make_mysql_db(self, result=[(1,), (2,)])
        self.assertEqual(db.conn_hist_delete_older(T0, batch=5), 2)   # fewer than batch: one window
        deletes = [(q, d) for q, d in fake.queries if q.startswith('DELETE')]
        self.assertEqual(deletes, [("DELETE FROM ConnHistory WHERE ID IN (%s,%s);", (1, 2))])


if __name__ == '__main__':
    unittest.main()
