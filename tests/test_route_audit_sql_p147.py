"""TW-P147-8 (KOORDINATION): the first picture of the route audit - the grouping of the connect history
(conn_hist_route_stats) was most of the 3 s at x20.
- a covering index idx_connhist_route: the GROUP BY reads only the index (no table rows, no sort for the groups);
- kpis and routes of one reload (same period) share one grouped read in Ax25RoutesProvider.
Calls made up (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from datetime import datetime, timedelta
from unittest import mock

from core.statistics import ax25_routes_provider as ap
from sql_db import sql_str
from test_mh_conn_hist import _MHCase


class TestIndex(_MHCase):
    def setUp(self):
        super().setUp()
        self.sql.check_tables_exists('conn_hist')

    def plan(self, days):
        conn = self.sql.db.conn
        conn = getattr(conn, 'conn', conn)
        since = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S.%f')
        until = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')
        captured = []
        real = self.sql._read

        def read(query, args=()):
            captured.append((query, args))
            return real(query, args)
        with mock.patch.object(self.sql, '_read', side_effect=read):
            self.sql.conn_hist_route_stats(since, until)
        query, args = captured[0]
        sqlite_query = query.replace('%s', '?')
        return ' | '.join(r[3] for r in conn.execute('EXPLAIN QUERY PLAN ' + sqlite_query, args).fetchall())

    def test_index_is_there(self):
        conn = self.sql.db.conn
        conn = getattr(conn, 'conn', conn)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' "
                                            "AND tbl_name='ConnHistory'")}
        self.assertIn('idx_connhist_route', names)

    def test_grouping_reads_only_the_index(self):
        for days in (1, 30, 365):
            plan = self.plan(days)
            self.assertIn('COVERING INDEX idx_connhist_route', plan, days)
            self.assertNotIn('TEMP B-TREE FOR GROUP BY', plan, days)

    def test_both_backends(self):
        entry = [e for e in sql_str.GROUP_INDEXES['conn_hist'] if e[1] == 'idx_connhist_route']
        self.assertEqual(len(entry), 1)
        _table, _name, sqlite_ddl, mysql_ddl = entry[0]
        self.assertIsNone(mysql_ddl)                    # MySQL: the key is part of CREATE TABLE
        self.assertIn('KEY idx_connhist_route (inter_connect, from_call,', sql_str.SQL_CREATE_CONN_HIST_TAB)
        for col in ('inter_connect', 'from_call', 'own_call', 'port_id', 'via', 'time', 'disco', 'duration_s',
                    'rx_bytes_n', 'tx_bytes_n'):
            self.assertIn(col, sqlite_ddl)


class _Mh:
    """ MH stand-in: the grouped read counted """
    def __init__(self):
        self.reads = 0
        self.MH_db = {}

    def get_conn_hist_route_stats(self, since, until):
        self.reads += 1
        return [{'from_call': 'MD2ABC', 'own_call': 'MD1HST', 'port_id': 1, 'via': 'MD9DIG', 'connects': 4,
                 'ok': 3, 'last': until - timedelta(hours=1)}]


class TestShared(unittest.TestCase):
    def setUp(self):
        self.mh = _Mh()
        self.prov = ap.Ax25RoutesProvider(lambda: self.mh)
        self.end = datetime.now().timestamp()
        self.start = self.end - 7 * 86400

    def test_kpis_and_routes_share_one_read(self):
        kpis = self.prov.kpis(self.start, self.end)
        routes = self.prov.routes(self.start, self.end)
        self.assertEqual(self.mh.reads, 1)
        self.assertEqual(len(routes.rows), 1)
        self.assertEqual(routes.rows[0][6:8], [4, 3])
        self.assertEqual({k.id: k.value for k in kpis}['used'], 1.0)

    def test_other_period_or_later_reads_again(self):
        self.prov.routes(self.start, self.end)
        self.prov.routes(self.start - 86400, self.end)              # another period
        self.assertEqual(self.mh.reads, 2)
        with mock.patch.object(ap.time, 'monotonic', return_value=ap.time.monotonic() + ap.GROUPED_KEEP_S + 1):
            self.prov.routes(self.start - 86400, self.end)          # kept too long: new connects may be in
        self.assertEqual(self.mh.reads, 3)

    def test_answers_are_copies(self):
        first = self.prov._connects(self.mh, self.start, self.end)
        first[next(iter(first))][0] = 999                           # a caller changing its rows
        again = self.prov._connects(self.mh, self.start, self.end)
        self.assertEqual(again[next(iter(again))][0], 4)
        self.assertEqual(self.mh.reads, 1)

    def test_no_database_no_memo(self):
        self.mh.get_conn_hist_route_stats = lambda since, until: None
        self.assertIsNone(self.prov._grouped(self.mh, self.start, self.end))
        self.assertIsNone(self.prov._grouped_memo)


if __name__ == '__main__':
    unittest.main()
