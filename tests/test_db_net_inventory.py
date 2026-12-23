"""
Network inventory tables and methods (PRIO 63 part A; interface SKIZZE.md section 3, USERDB>DB-8/-9).

NetCases run on SQLite here and on MariaDB in test_db_mysql_live (TestNetInventoryLive). Invented calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from sql_db import db_net_inventory
from sql_db.db_net_inventory import NET_TABLES, net_table_ddl
from db_fixtures import lock_is_free, make_memory_db, make_mysql_db, pace_spy

T0 = 1798000000                 # 2026-12-23 ... UTC
DAY = '2026-12-23'


def station(call, **kw):
    row = dict(callsign=call, base_call=call.split('-')[0], typ='NODE', typ_src='NR', typ_time=T0, alias='ALI',
               alias_hidden=0, software='INP', first_seen=T0, last_seen=T0, last_src='NR', last_how='node',
               last_port=-1, mobile=0, seen_n_add=1)
    row.update(kw)
    return row


def profile(call, **kw):
    row = dict(callsign=call, profile_id='tnn-1.79', sw_family='tnn', sw_version='1.79', prompt_style='node',
               login_style='sys', confirm_n=1, cand_key=None, cand_n=0, src='BAN', first_seen=T0, last_seen=T0)
    row.update(kw)
    return row


class NetCases:
    """ self.db: SQL_Database on an empty database. """

    def test_station_upsert_merge(self):
        self.assertEqual(self.db.net_station_upsert([station('MD1ABC')]), 1)
        self.db.net_station_upsert([station('MD1ABC', first_seen=T0 - 100, last_seen=T0 - 50, seen_n_add=2,
                                            alias=None, software='TheNet', lat=52.5, lon=11.25)])
        row = self.db.net_station_get(['MD1ABC'])['MD1ABC']
        self.assertEqual((row['first_seen'], row['last_seen'], row['seen_n']), (T0 - 100, T0, 3))
        self.assertEqual((row['alias'], row['software'], row['lat'], row['lon']), ('ALI', 'TheNet', 52.5, 11.25))
        self.db.net_station_upsert([{'callsign': 'MD1ABC', 'last_seen': T0 + 60, 'seen_n_add': 1}])
        row = self.db.net_station_get(['MD1ABC'])['MD1ABC']               # missing columns untouched
        self.assertEqual((row['last_seen'], row['seen_n'], row['typ'], row['lat']), (T0 + 60, 4, 'NODE', 52.5))
        self.db.net_station_upsert([{'callsign': 'MD2XYZ'}])                # only the key: defaults
        row = self.db.net_station_get(['MD2XYZ'])['MD2XYZ']
        self.assertEqual((row['seen_n'], row['mobile'], row['alias_hidden'], row['pinned']), (0, 0, 0, 0))

    def test_station_same_key_twice_in_one_call(self):
        self.db.net_station_upsert([station('MD1ABC'), station('MD1ABC', last_seen=T0 + 5)])
        row = self.db.net_station_get(['MD1ABC'])['MD1ABC']
        self.assertEqual((row['seen_n'], row['last_seen']), (2, T0 + 5))

    def test_clean_rows(self):
        with mock.patch.object(db_net_inventory.logger, 'warning') as warn:
            self.db.net_station_upsert([station('MD1ABC', comment='x', software='S' * 30)])
            self.assertEqual(self.db.net_station_get(['MD1ABC'])['MD1ABC']['software'], 'S' * 20)   # cut
            self.db.net_station_upsert([station('MD1ABC', comment='y')])
        self.assertEqual(warn.call_count, 1)                                  # once per table and key
        with self.assertRaises(ValueError):
            self.db.net_inventory_write({'net_station': [station('MD3AAA')], 'net_seen_day': [{'callsign': 'X'}]})
        with self.assertRaises(ValueError):
            self.db.net_station_upsert([station('MD1ABCDEFGHIJ')])           # key longer than 12
        with self.assertRaises(ValueError):
            self.db.net_inventory_write({'nope': []})
        self.assertEqual(self.db.net_station_get(['MD3AAA']), {})             # nothing written before the error

    def test_seen_day_add(self):
        row = dict(day=DAY, callsign='MD1ABC', src='MH', port_id=1, n=2, first_ts=T0, last_ts=T0 + 600,
                   frames=10, bytes=1000)
        self.db.net_seen_day_add([row])
        self.db.net_seen_day_add([dict(row, n=3, first_ts=T0 - 60, last_ts=T0 + 30, frames=None, bytes=5)])
        self.db.net_seen_day_add([dict(row, src='NR', port_id=-1, frames=None, bytes=None)])
        info = self.db.net_station_info('MD1ABC', now=T0)
        self.assertIsNone(info)                                               # no net_station row
        self.db.net_station_upsert([station('MD1ABC')])
        days = {(d['src'], d['port_id']): d for d in self.db.net_station_info('MD1ABC', now=T0)['days']}
        mh = days[('MH', 1)]
        self.assertEqual((mh['n'], mh['first_ts'], mh['last_ts'], mh['frames'], mh['bytes']),
                         (5, T0 - 60, T0 + 600, 10, 1005))
        self.assertEqual((days[('NR', -1)]['frames'], days[('NR', -1)]['n']), (None, 2))

    def test_links(self):
        link = dict(a='MD1ABC', b='MD2XYZ', kind='nr_route', port_id=-1, first_seen=T0, last_seen=T0, n=1,
                    quality=200, src='NR')
        self.db.net_link_upsert([link, dict(link, kind='digi', port_id=2, quality=None, src='MH')])
        self.db.net_link_upsert([dict(link, first_seen=T0 - 10, last_seen=T0 + 10, n=2, quality=None)])
        links = {(r['kind'], r['port_id']): r for r in self.db.net_links()}
        r = links[('nr_route', -1)]
        self.assertEqual((r['first_seen'], r['last_seen'], r['n'], r['quality']), (T0 - 10, T0 + 10, 3, 200))
        self.assertEqual(len(self.db.net_links(kinds=['digi'])), 1)
        self.assertEqual(self.db.net_links(kinds=[]), [])
        self.assertEqual(len(self.db.net_links(call='MD2XYZ')), 2)
        self.assertEqual(len(self.db.net_links(call='MD9NON')), 0)
        self.assertEqual(len(self.db.net_links(since=T0 + 1)), 1)
        day = dict(day=DAY, a='MD1ABC', b='MD2XYZ', kind='nr_route', n=1, q_min=150, q_max=150, q_last=150,
                   first_ts=T0, last_ts=T0)
        self.db.net_link_day_add([day, dict(day, n=2, q_min=100, q_max=180, q_last=170, last_ts=T0 + 9)])
        ret = self.db._run("SELECT n, q_min, q_max, q_last, first_ts, last_ts FROM net_link_day;")
        self.assertEqual(tuple(ret[0]), (3, 100, 180, 170, T0, T0 + 9))

    def test_pos_hist_and_events(self):
        pos = dict(callsign='MD1ABC', ts=T0, lat=52.0, lon=11.0, loc='JO52aa', src='ARF', accepted=1, mobile=0)
        self.db.net_pos_hist_add([pos])
        self.db.net_pos_hist_add([dict(pos, accepted=0)])                     # same key: replaced
        ret = self.db._run("SELECT accepted FROM net_pos_hist;")
        self.assertEqual([tuple(r) for r in ret], [(0,)])
        ev = dict(ts=T0, callsign='MD1ABC', kind='new_station', old='', new='NODE', src='NR')
        self.assertEqual(self.db.net_event_add([ev, ev]), 2)                  # events are appended
        ret = self.db._run("SELECT id, `old`, `new` FROM net_event ORDER BY id;")
        self.assertEqual([tuple(r)[1:] for r in ret], [('', 'NODE'), ('', 'NODE')])

    def test_write_is_one_transaction(self):
        real = self.db._net_put

        def put(table, rows):
            if table == 'net_event':
                raise RuntimeError('boom')
            return real(table, rows)
        with mock.patch.object(self.db, '_net_put', side_effect=put):
            with self.assertRaises(RuntimeError):
                self.db.net_inventory_write({'net_station': [station('MD1ABC')],
                                             'net_event': [dict(ts=T0, callsign='MD1ABC', kind='new_station')]})
        self.assertTrue(lock_is_free(self.db))
        self.assertEqual(self.db.net_station_get(['MD1ABC']), {})             # rolled back
        n = self.db.net_inventory_write({
            'net_station': [station('MD%dA%02d' % (i % 9 + 1, i)) for i in range(60)],
            'net_seen_day': [dict(day=DAY, callsign='MD1A00', src='NR', port_id=-1, n=1, first_ts=T0, last_ts=T0)],
            'net_event': [dict(ts=T0, callsign='MD1A00', kind='new_station', new='NODE', src='NR')]})
        self.assertEqual(n, 62)

    def test_many_rows_and_get_in_chunks(self):
        calls = ['MD%dB%03d' % (i % 9 + 1, i) for i in range(1200)]
        self.assertEqual(self.db.net_station_upsert([station(c) for c in calls]), 1200)
        got = self.db.net_station_get(calls + ['MD9NON'])
        self.assertEqual(len(got), 1200)
        self.assertEqual(self.db.net_summary()['stations'], 1200)

    def test_port_sync(self):
        self.assertEqual(self.db.net_port_sync({1: 'KISS-1', 2: ('AXIP', 'AXIP')}, now=T0), 2)
        self.assertEqual(self.db.net_port_sync({1: 'KISS-1', 2: ('AXIP', 'AXIP')}, now=T0 + 1), 0)
        self.assertEqual(self.db.net_port_sync({1: 'KISS-2m'}, now=T0 + 2), 1)
        ret = self.db._run("SELECT port_id, since, name FROM net_port ORDER BY port_id, since;")
        self.assertEqual([tuple(r) for r in ret], [(1, T0, 'KISS-1'), (1, T0 + 2, 'KISS-2m'), (2, T0, 'AXIP')])

    def test_stations_query(self):
        self.db.net_station_upsert([
            station('MD1ABC', lat=52.0, lon=11.0, last_seen=T0 + 3),
            station('MD2XYZ', typ='BBS', last_src='BBS', last_seen=T0 + 2),
            station('MD3QRP', lat=48.0, lon=9.0, last_seen=T0 + 1)])
        self.assertEqual([r['callsign'] for r in self.db.net_stations()], ['MD1ABC', 'MD2XYZ', 'MD3QRP'])
        self.assertEqual([r['callsign'] for r in self.db.net_stations(typ='BBS')], ['MD2XYZ'])
        self.assertEqual([r['callsign'] for r in self.db.net_stations(src='NR', since=T0 + 2)], ['MD1ABC'])
        self.assertEqual([r['callsign'] for r in self.db.net_stations(bbox=(50, 10, 54, 12))], ['MD1ABC'])
        self.assertEqual(len(self.db.net_stations(limit=2)), 2)
        s = self.db.net_summary()
        self.assertEqual((s['stations'], s['by_typ'], s['by_src'], s['last_seen']),
                         (3, {'NODE': 2, 'BBS': 1}, {'NR': 2, 'BBS': 1}, T0 + 3))

    def test_station_info_days(self):
        self.db.net_station_upsert([station('MD1ABC')])
        self.db.net_seen_day_add([dict(day=d, callsign='MD1ABC', src='NR', port_id=-1, n=1, first_ts=T0,
                                       last_ts=T0) for d in ('2026-12-10', '2026-12-17', '2026-12-23')])
        info = self.db.net_station_info('MD1ABC', days=7, now=T0)
        self.assertEqual([d['day'] for d in info['days']], ['2026-12-23', '2026-12-17'])
        self.assertIsNone(self.db.net_station_info('MD9NON'))

    def test_purge(self):
        self.db.net_station_upsert([station('MD1OLD', last_seen=T0 - 1000), station('MD2OLD', last_seen=T0 - 1000,
                                                                                    pinned=1), station('MD3NEW')])
        self.db.net_event_add([dict(ts=T0 - 10 - i, callsign='MD1OLD', kind='typ_change') for i in range(25)] +
                              [dict(ts=T0, callsign='MD3NEW', kind='new_station')])
        self.db.net_seen_day_add([dict(day=d, callsign='MD1OLD', src='NR', port_id=-1, n=1, first_ts=T0,
                                       last_ts=T0) for d in ('2026-12-21', '2026-12-22', '2026-12-23')])
        paced = pace_spy(self.db)
        res = self.db.net_inventory_purge({'net_event': T0, 'net_station': T0, 'net_seen_day': T0}, chunk=10,
                                          pause=0)
        self.assertEqual(res, {'net_event': 25, 'net_seen_day': 2, 'net_station': 1})
        self.assertEqual(paced, [(None, True)] * 2)                     # R44: 10 + 10 + 5 events, lock free
        self.assertEqual(sorted(self.db.net_station_get(['MD1OLD', 'MD2OLD', 'MD3NEW'])), ['MD2OLD', 'MD3NEW'])
        stops = iter([False, True])
        self.db.net_event_add([dict(ts=T0 - 10 - i, callsign='MD1OLD', kind='typ_change') for i in range(25)])
        res = self.db.net_inventory_purge({'net_event': T0}, should_stop=lambda: next(stops), chunk=10, pause=0)
        self.assertEqual(res, {'net_event': 10})
        with self.assertRaises(ValueError):
            self.db.net_inventory_purge({'nope': T0})

    def seen(self, call, day, src='NR', port_id=-1, n=1):
        return dict(day=day, callsign=call, src=src, port_id=port_id, n=n, first_ts=T0, last_ts=T0)

    def test_purge_per_source(self):
        # R41 S5: AIS 30 days, '*' 90 days; a source of its own without '*' keeps the others
        old, older = '2026-11-20', '2026-09-01'                   # 33 and 113 days before T0
        self.db.net_seen_day_add([self.seen('MD1ABC', d, src) for d in (old, older, DAY) for src in ('AIS', 'MH', 'NR')])
        cut30, cut90 = T0 - 30 * 86400, T0 - 90 * 86400
        self.assertEqual(self.db.net_inventory_purge({'net_seen_day': {'AIS': cut30}}, pause=0), {'net_seen_day': 2})
        self.assertEqual(self.db.net_inventory_purge({'net_seen_day': {'AIS': cut30, '*': cut90}}, chunk=1, pause=0),
                         {'net_seen_day': 2})                    # MH and NR of `older`
        left = sorted((r['day'], r['src']) for r in self.db.net_seen_call('MD1ABC', since='2000-01-01'))
        self.assertEqual(left, [(old, 'MH'), (old, 'NR'), (DAY, 'AIS'), (DAY, 'MH'), (DAY, 'NR')])
        self.assertEqual(self.db.net_inventory_purge({'net_seen_day': {'*': cut30}}, pause=0), {'net_seen_day': 2})
        self.assertEqual(self.db.net_inventory_purge({'net_seen_day': T0 + 86400}, pause=0), {'net_seen_day': 3})

    def test_purge_pos_mobile(self):
        self.db.net_pos_hist_add([dict(callsign='MD1ABC', ts=T0 - d * 86400 - m, lat=52.0, lon=11.0, src='ARF', mobile=m)
                                  for d in (10, 40, 400) for m in (0, 1)])
        res = self.db.net_inventory_purge({'net_pos_hist': {'mobile': T0 - 30 * 86400, '*': T0 - 365 * 86400}},
                                          pause=0)
        self.assertEqual(res, {'net_pos_hist': 3})               # mobile 40 + 400 days, fixed 400 days
        left = sorted((r[0], r[1]) for r in self.db._run("SELECT ts, mobile FROM net_pos_hist;"))
        self.assertEqual(left, [(T0 - 40 * 86400, 0), (T0 - 10 * 86400 - 1, 1), (T0 - 10 * 86400, 0)])

    def test_purge_bad_cutoffs(self):
        self.db.net_seen_day_add([self.seen('MD1ABC', '2026-01-01')])
        for cutoffs in ({'net_event': {'*': T0}}, {'net_pos_hist': {'fixed': T0}},
                        {'net_seen_day': {'TOOLONG': T0}}, {'net_seen_day': {'AIS': 'x'}},
                        {'net_seen_day': T0, 'net_event': None}):
            with self.subTest(cutoffs=cutoffs), self.assertRaises(ValueError):
                self.db.net_inventory_purge(cutoffs, pause=0)
        self.assertEqual(len(self.db.net_seen_call('MD1ABC', since='2000-01-01')), 1)   # nothing deleted

    def test_seen_call(self):
        self.db.net_seen_day_add([self.seen('MD1ABC', DAY, 'MH', 1, 3), self.seen('MD1ABC', DAY, 'MH', 2),
                                  self.seen('MD1ABC-7', '2026-12-20', 'ARF'), self.seen('MD1ABCD', DAY),
                                  self.seen('MD1AB', DAY), self.seen('MD1ABC', '2025-01-01')])
        got = self.db.net_seen_call('md1abc', since='2026-12-01')
        self.assertEqual([(r['day'], r['src'], r['port_id'], r['n']) for r in got],
                         [(DAY, 'MH', 1, 3), (DAY, 'MH', 2, 1)])
        self.assertEqual(set(got[0]), {'day', 'callsign', 'src', 'port_id', 'n', 'first_ts', 'last_ts', 'frames',
                                       'bytes'})
        base = self.db.net_seen_call('MD1ABC-3', since=T0 - 10 * 86400, base=True)
        self.assertEqual([(r['day'], r['callsign']) for r in base],
                         [('2026-12-20', 'MD1ABC-7'), (DAY, 'MD1ABC'), (DAY, 'MD1ABC')])
        self.assertEqual(len(self.db.net_seen_call('MD1ABC', now=T0)), 2)                  # 400 days: not 2025
        self.assertEqual(len(self.db.net_seen_call('MD1ABC', since='2024-01-01')), 3)
        self.assertEqual(self.db.net_seen_call(''), [])
        for bad in ('23.12.2026', [1], True):
            with self.subTest(since=bad), self.assertRaises(ValueError):
                self.db.net_seen_call('MD1ABC', since=bad)

    def test_node_profile(self):
        # T1 (USERDB>DB-10): the core writes the finished row; None is stored (cand_key cleared), first/last min/max
        self.assertEqual(self.db.net_node_profile_upsert([profile('MD1BOX', cand_key='fbb 7.0', cand_n=1)]), 1)
        self.db.net_node_profile_upsert([profile('MD1BOX', first_seen=T0 - 100, last_seen=T0 - 50, confirm_n=3,
                                                 cand_key=None, cand_n=0)])
        row = self.db.net_node_profile_get(['MD1BOX', 'MD9NIX'])
        self.assertEqual(list(row), ['MD1BOX'])
        row = row['MD1BOX']
        self.assertEqual((row['first_seen'], row['last_seen'], row['confirm_n'], row['cand_key'], row['cand_n']),
                         (T0 - 100, T0, 3, None, 0))
        self.assertEqual((row['profile_id'], row['sw_family'], row['sw_version'], row['prompt_style'],
                          row['login_style'], row['src']), ('tnn-1.79', 'tnn', '1.79', 'node', 'sys', 'BAN'))
        self.db.net_node_profile_upsert([{'callsign': 'MD1BOX', 'last_seen': T0 + 5, 'sw_version': 'v' * 30}])
        row = self.db.net_node_profile_get(['MD1BOX'])['MD1BOX']           # missing columns untouched, text cut
        self.assertEqual((row['last_seen'], row['sw_version'], row['profile_id']), (T0 + 5, 'v' * 24, 'tnn-1.79'))
        with self.assertRaises(ValueError):
            self.db.net_node_profile_upsert([profile('MD1BOXXXXXXXX')])     # key longer than 12
        with self.assertRaises(ValueError):
            self.db.net_node_profile_upsert([{'profile_id': 'x'}])          # no key
        self.assertEqual(self.db.net_summary()['rows_net_node_profile'], 1)

    def test_node_profile_with_event_in_one_transaction(self):
        real = self.db._net_put

        def put(table, rows):
            if table == 'net_event':
                raise RuntimeError('boom')
            return real(table, rows)
        tables = {'net_node_profile': [profile('MD1BOX')],
                  'net_event': [dict(ts=T0, callsign='MD1BOX', kind='software_change', old='tnn 1.78', new='tnn 1.79',
                                     src='BAN')]}
        with mock.patch.object(self.db, '_net_put', side_effect=put):
            with self.assertRaises(RuntimeError):
                self.db.net_inventory_write(tables)
        self.assertEqual(self.db.net_node_profile_get(['MD1BOX']), {})       # rolled back with the event
        self.assertEqual(self.db.net_inventory_write(tables), 2)
        order = []
        with mock.patch.object(self.db, '_net_put', side_effect=lambda t, rows: order.append(t) or len(rows)):
            self.db.net_inventory_write(dict(tables, net_station=[station('MD1BOX')]))
        self.assertEqual(order, ['net_station', 'net_node_profile', 'net_event'])

    def test_node_profile_purge(self):
        self.db.net_station_upsert([station('MD2PIN', last_seen=T0 - 1000, pinned=1)])
        self.db.net_node_profile_upsert([profile('MD1OLD', last_seen=T0 - 1000), profile('MD2PIN', last_seen=T0 - 1000),
                                         profile('MD3NEW')])
        res = self.db.net_inventory_purge({'net_node_profile': T0, 'net_station': T0}, chunk=1, pause=0)
        self.assertEqual(res, {'net_node_profile': 1, 'net_station': 0})
        self.assertEqual(sorted(self.db.net_node_profile_get(['MD1OLD', 'MD2PIN', 'MD3NEW'])), ['MD2PIN', 'MD3NEW'])

    def test_node_profile_added_to_an_existing_inventory(self):
        # upgrade from R39: the net_* tables exist, net_node_profile not yet -> created at the next start
        self.db.net_station_upsert([station('MD1ABC')])
        self.db._run("DROP TABLE net_node_profile;", commit=True)
        self.db._net_ready = False                                          # next start
        self.assertEqual(self.db.net_node_profile_upsert([profile('MD1ABC')]), 1)
        self.assertEqual(list(self.db.net_node_profile_get(['MD1ABC'])), ['MD1ABC'])
        self.assertEqual(list(self.db.net_station_get(['MD1ABC'])), ['MD1ABC'])  # old rows kept

    def test_purge_without_inventory_creates_nothing(self):
        # CORE>DB-5: the night job purges also with the inventory off; a DB that never had it stays untouched
        self.assertEqual(self.db.net_inventory_purge({'net_event': T0, 'net_station': T0}, pause=0), {})
        tables = {str(t).lower() for t in self.db._call_backend(lambda db: db.get_all_tables())}
        self.assertFalse({t for t in tables if t.startswith('net_')}, tables)
        with self.assertRaises(ValueError):
            self.db.net_inventory_purge({'nope': T0})
        self.db.net_station_upsert([station('MD1OLD', last_seen=T0 - 1000)])
        self.db._net_ready = False                                          # next start: marker is set now
        self.assertEqual(self.db.net_inventory_purge({'net_station': T0}, pause=0), {'net_station': 1})

    def test_marker_and_values_are_bound(self):
        evil = "X');DROP--"
        self.db.net_station_upsert([station('MD1ABC', alias=evil[:10])])
        self.assertEqual(self.db.net_station_get(['MD1ABC'])['MD1ABC']['alias'], evil[:10])
        self.assertEqual(self.db.schema_marker_get('net_inventory'), '1')


class TestNetSQLite(NetCases, unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_tables_and_indexes(self):
        self.db.net_summary()
        names = {r[0] for r in self.db._run("SELECT name FROM sqlite_master WHERE type IN ('table', 'index');")}
        for t in NET_TABLES:
            self.assertIn(t, names)
        for idx in ('idx_netst_last', 'idx_netst_base', 'idx_netseen_call', 'idx_netlink_b', 'idx_netev_ts',
                    'idx_netprof_last'):
            self.assertIn(idx, names)


class TestNetDbOff(unittest.TestCase):

    def test_db_off(self):
        db = make_memory_db(with_data=False)
        db.db = None
        self.assertIsNone(db.net_inventory_write({'net_station': [station('MD1ABC')]}))
        self.assertIsNone(db.net_station_upsert([station('MD1ABC')]))
        self.assertIsNone(db.net_port_sync({1: 'A'}))
        self.assertIsNone(db.net_inventory_purge({'net_event': T0}))
        self.assertEqual(db.net_station_get(['MD1ABC']), {})
        self.assertEqual(db.net_node_profile_get(['MD1ABC']), {})
        self.assertIsNone(db.net_node_profile_upsert([profile('MD1ABC')]))
        self.assertEqual(db.net_stations(), [])
        self.assertEqual(db.net_links(), [])
        self.assertEqual(db.net_summary(), {})
        self.assertIsNone(db.net_station_info('MD1ABC'))
        self.assertEqual(db.net_seen_call('MD1ABC'), [])


class TestNetMySQL(unittest.TestCase):

    def test_ddl(self):
        for t in NET_TABLES:
            ddl = net_table_ddl(t, True)
            self.assertIn('ENGINE=InnoDB', ddl)
            self.assertNotIn('INTEGER', ddl)                                   # BIGINT / INT in MySQL
        self.assertIn('CHARACTER SET ascii COLLATE ascii_bin', net_table_ddl('net_station', True))
        self.assertIn('KEY idx_netev_ts (ts)', net_table_ddl('net_event', True))

    def test_mysql_style(self):
        db, fake = make_mysql_db(case=self, result=[])
        db.net_inventory_write({'net_station': [station('MD1ABC')],
                                'net_seen_day': [dict(day=DAY, callsign='MD1ABC', src='NR', port_id=-1, n=1,
                                                      first_ts=T0, last_ts=T0)]})
        db.net_node_profile_upsert([profile('MD1ABC')])
        db.net_inventory_purge({'net_event': T0, 'net_node_profile': T0}, pause=0)
        queries = [q for q, _d in fake.queries]
        prof = [q for q in queries if q.startswith('INSERT INTO net_node_profile')]
        self.assertTrue(prof and '`cand_key` = VALUES(`cand_key`)' in prof[0] and 'LEAST(' in prof[0], prof)
        self.assertTrue(any(q.startswith('SELECT COUNT(*) FROM net_node_profile') and 'pinned' in q for q in queries))
        up = [q for q in queries if q.startswith('INSERT INTO net_station')]
        self.assertTrue(up and 'ON DUPLICATE KEY UPDATE' in up[0] and 'GREATEST(' in up[0], up)
        self.assertTrue(any(q.startswith('CREATE TABLE IF NOT EXISTS net_seen_day') for q in queries))

    def test_mysql_dict_purge_and_seen_call(self):
        db, fake = make_mysql_db(case=self, result=[])
        db._net_ready = True
        db.net_inventory_purge({'net_seen_day': {'AIS': T0, '*': T0}, 'net_pos_hist': {'mobile': T0}}, pause=0)
        db.net_seen_call('MD1ABC', base=True, now=T0)
        for query, data in fake.queries:
            self.assertNotIn('AIS', query)
            self.assertNotIn('MD1ABC', query)
        counts = [(q, d) for q, d in fake.queries if q.startswith('SELECT COUNT(*) FROM net_seen_day')]
        self.assertEqual([d for _q, d in counts], [('2026-12-23', 'AIS'), ('2026-12-23', 'AIS')])


if __name__ == '__main__':
    unittest.main()
