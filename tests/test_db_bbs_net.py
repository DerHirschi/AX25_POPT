"""
BBS network data for the partner proposals (PRIO 58c; interface BBS>DB-12/-13, DB>BBS-11/-12).

BbsNetCases run on SQLite here and on MariaDB in test_db_mysql_live (TestBbsNetLive). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from sql_db.db_bbs_net import BBS_NET_TABLES, bbs_net_table_ddl
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db


def edge(day, src, dst, n=1, **kw):
    row = dict(day=day, src_call=src, dst_call=dst, n=n, n_pn=n, n_bl=0, med_s=60, max_s=120)
    row.update(kw)
    return row


def origin(day, org, via, n=1, **kw):
    row = dict(day=day, origin_call=org, via_call=via, n=n, med_hops=2, med_s=300, max_s=900)
    row.update(kw)
    return row


class BbsNetCases:
    """ self.db: SQL_Database with the pms tables (for bbs_in_paths_page), bbs_net_* not yet created. """

    def test_node_upsert(self):
        self.assertTrue(self.db.bbs_net_node_upsert('md2bbs', 'MD2BBS.#TST.DEU.EU', 'r', now='2026-12-01 10:00:00'))
        self.assertTrue(self.db.bbs_net_node_upsert('MD2BBS', None, 'beacon', now='2026-12-02 10:00:00'))
        self.db.bbs_net_node_upsert('MD1BBS', 'MD1BBS.#TST', 'fwd', now='2026-12-01 09:00:00')
        nodes = self.db.bbs_net_nodes()
        self.assertEqual([n['callsign'] for n in nodes], ['MD1BBS', 'MD2BBS'])
        n2 = nodes[1]
        self.assertEqual((n2['address'], n2['first_seen'], n2['last_seen'], n2['src']),
                         ('MD2BBS.#TST.DEU.EU', '2026-12-01 10:00:00', '2026-12-02 10:00:00', 'beacon'))
        with self.assertRaises(ValueError):
            self.db.bbs_net_node_upsert('MD2BBSXXXX', 'X', 'r')                 # longer than 9
        with self.assertRaises(ValueError):
            self.db.bbs_net_node_upsert('', 'X', 'r')

    def test_edges_replace_and_since(self):
        self.assertEqual(self.db.bbs_net_edges_upsert([edge('2026-12-01', 'MD1BBS', 'MD2BBS', 3),
                                                       edge('2026-12-02', 'MD1BBS', 'MD2BBS', 1)]), 2)
        self.db.bbs_net_edges_upsert([edge('2026-12-02', 'md1bbs', 'md2bbs', 5, med_s=None)])   # replaces
        rows = self.db.bbs_net_edges_since('2026-12-02')
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['src_call'], rows[0]['n'], rows[0]['med_s']), ('MD1BBS', 5, None))
        self.assertEqual(len(self.db.bbs_net_edges_since('2026-12-01 00:00:00')), 2)
        with self.assertRaises(ValueError):
            self.db.bbs_net_edges_upsert([edge('2026-12', 'MD1BBS', 'MD2BBS')])
        with self.assertRaises(ValueError):
            self.db.bbs_net_edges_upsert([edge('2026-12-03', 'MD1BBS', None)])
        self.assertEqual(self.db.bbs_net_edges_upsert([]), 0)

    def test_many_edges_one_call(self):
        rows = [edge('2026-12-01', 'MD1B%03d' % i, 'MD2BBS', i) for i in range(400)]
        self.assertEqual(self.db.bbs_net_edges_upsert(rows), 400)
        self.assertEqual(len(self.db.bbs_net_edges_since('2026-12-01')), 400)

    def test_edges_one_transaction(self):
        real = self.db._run
        calls = []

        def run(query, data=None, commit=False):
            if query.startswith('INSERT INTO bbs_net_edge_day'):
                calls.append(1)
                if len(calls) == 2:
                    raise RuntimeError('boom')
            return real(query, data, commit)
        self.db.bbs_net_edges_since('2026-12-01')                                # create the tables first
        rows = [edge('2026-12-01', 'MD1B%03d' % i, 'MD2BBS', i) for i in range(400)]   # > one statement
        with mock.patch.object(self.db, '_run', side_effect=run):
            with self.assertRaises(RuntimeError):
                self.db.bbs_net_edges_upsert(rows)
        self.assertTrue(lock_is_free(self.db))
        self.assertEqual(self.db.bbs_net_edges_since('2026-12-01'), [])         # first part rolled back

    def test_origins(self):
        self.db.bbs_net_origins_upsert([origin('2026-12-01', 'MD5BOX', 'MD2BBS', 4),
                                        origin('2026-12-01', 'MD5BOX', 'MD3BBS', 1, med_hops=4)])
        self.db.bbs_net_origins_upsert([origin('2026-12-01', 'MD5BOX', 'MD2BBS', 6)])
        rows = self.db.bbs_net_origins_since('2026-12-01')
        self.assertEqual([(r['via_call'], r['n'], r['med_hops']) for r in rows],
                         [('MD2BBS', 6, 2), ('MD3BBS', 1, 4)])

    def test_hints(self):
        self.assertIsNone(self.db.bbs_net_hint_get('direct', 'MD5BOX'))
        self.assertTrue(self.db.bbs_net_hint_set('direct', 'MD5BOX', 'new', '', 'Text 1', now='2026-12-01 10:00:00'))
        self.db.bbs_net_hint_set('direct', 'MD5BOX', 'declined', '2027-03-01 00:00:00', 'T' * 250,
                                 now='2026-12-05 10:00:00')
        self.db.bbs_net_hint_set('second', '#TST.DEU', 'new')
        h = self.db.bbs_net_hint_get('direct', 'MD5BOX')
        self.assertEqual((h['state'], h['until_ts'], h['first_seen'], h['last_text']),
                         ('declined', '2027-03-01 00:00:00', '2026-12-01 10:00:00', 'T' * 200))
        self.assertEqual([(r['kind'], r['subject']) for r in self.db.bbs_net_hints()],
                         [('direct', 'MD5BOX'), ('second', '#TST.DEU')])
        self.assertIsNone(self.db.bbs_net_hint_get('second', '#TST.DEU')['until_ts'])

    def test_prune(self):
        self.db.bbs_net_edges_upsert([edge('2026-11-%02d' % d, 'MD1BBS', 'MD2BBS') for d in range(1, 26)] +
                                     [edge('2026-12-01', 'MD1BBS', 'MD2BBS')])
        self.db.bbs_net_origins_upsert([origin('2026-11-01', 'MD5BOX', 'MD2BBS')])
        self.assertEqual(self.db.bbs_net_prune('2026-11-30', chunk=10, pause=0),
                         {'bbs_net_edge_day': 25, 'bbs_net_origin_day': 1})
        self.assertEqual(len(self.db.bbs_net_edges_since('2026-01-01')), 1)
        self.db.bbs_net_edges_upsert([edge('2026-10-%02d' % d, 'MD1BBS', 'MD2BBS') for d in range(1, 26)])
        stops = iter([False, True])
        self.assertEqual(self.db.bbs_net_prune('2026-11-30', should_stop=lambda: next(stops), chunk=10, pause=0),
                         {'bbs_net_edge_day': 10})

    def test_paths_page(self):
        for i in range(7):
            self.db._run("INSERT INTO pms_in_msg (BID, from_call, to_call, typ, path, rx_time) "
                         "VALUES (%s, %s, %s, %s, %s, %s);",
                         (f'{i:06d}MD2BBS', 'MD9XYZ', 'MD1ABC', 'PB'[i % 2], f"['MD2BBS', 'MD{i}BOX']",
                          f'2026-12-0{i + 1} 10:00:00'), commit=True)
        got, last = [], 0
        while True:
            page = self.db.bbs_in_paths_page(last, 3)
            if not page:
                break
            got += page
            last = page[-1][0]
        self.assertEqual(len(got), 7)
        self.assertEqual(got[0][1:], ("['MD2BBS', 'MD0BOX']", '2026-12-01 10:00:00', 'P'))
        self.assertEqual([r[0] for r in got], sorted(r[0] for r in got))

    def test_values_are_bound(self):
        evil = "X');DROP--"
        self.db.bbs_net_hint_set('direct', evil, 'new', text=evil)
        self.assertEqual(self.db.bbs_net_hint_get('direct', evil)['last_text'], evil)


class TestBbsNetSQLite(BbsNetCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_tables_and_indexes(self):
        self.db.bbs_net_nodes()
        names = {r[0] for r in self.db._run("SELECT name FROM sqlite_master WHERE type IN ('table', 'index');")}
        for t in BBS_NET_TABLES:
            self.assertIn(t, names)
        for idx in ('idx_bbsnet_edge_dst', 'idx_bbsnet_edge_src', 'idx_bbsnet_origin'):
            self.assertIn(idx, names)


class TestBbsNetDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertFalse(db.bbs_net_node_upsert('MD2BBS', 'A', 'r'))
        self.assertEqual(db.bbs_net_nodes(), [])
        self.assertIsNone(db.bbs_net_edges_upsert([edge('2026-12-01', 'MD1BBS', 'MD2BBS')]))
        self.assertEqual(db.bbs_net_edges_since('2026-12-01'), [])
        self.assertIsNone(db.bbs_net_origins_upsert([origin('2026-12-01', 'MD5BOX', 'MD2BBS')]))
        self.assertEqual(db.bbs_net_origins_since('2026-12-01'), [])
        self.assertIsNone(db.bbs_net_hint_get('direct', 'MD5BOX'))
        self.assertFalse(db.bbs_net_hint_set('direct', 'MD5BOX', 'new'))
        self.assertEqual(db.bbs_net_hints(), [])
        self.assertIsNone(db.bbs_net_prune('2026-12-01'))
        self.assertEqual(db.bbs_in_paths_page(), [])


class TestBbsNetMySQL(unittest.TestCase):

    def test_ddl(self):
        for t in BBS_NET_TABLES:
            self.assertIn('ENGINE=InnoDB', bbs_net_table_ddl(t, True))
        self.assertIn('CHARACTER SET ascii COLLATE ascii_bin', bbs_net_table_ddl('bbs_net_node', True))
        self.assertIn('KEY idx_bbsnet_origin (origin_call, day)', bbs_net_table_ddl('bbs_net_origin_day', True))

    def test_mysql_style(self):
        db, fake = make_mysql_db(case=self, result=[])
        db.bbs_net_node_upsert('MD2BBS', 'A', 'r')
        db.bbs_net_edges_upsert([edge('2026-12-01', 'MD1BBS', 'MD2BBS')])
        db.bbs_net_hint_set('direct', 'MD5BOX', 'new')
        db.bbs_net_prune('2026-12-01', pause=0)
        db.bbs_in_paths_page()
        queries = [q for q, _d in fake.queries]
        self.assertTrue(any(q.startswith('CREATE TABLE IF NOT EXISTS bbs_net_edge_day') for q in queries))
        self.assertTrue(any('ON DUPLICATE KEY UPDATE' in q for q in queries if q.startswith('INSERT INTO bbs_net_')))


if __name__ == '__main__':
    unittest.main()
