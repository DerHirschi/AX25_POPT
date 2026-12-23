"""PRIO 63 R46: the network inventory suppliers MH, own connections (CON) and BBS forward
(core/net_inventory/feeds.py), each against a stand-in of the part it reads, and end to end into the memory store.
Calls and values invented (MD<n>xxx), no user data.
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from core.net_inventory import catalog as cat
from core.net_inventory import feeds
from core.net_inventory.inventory import NetInventory
from core.net_inventory.memory_store import MemoryStore

T0 = 1798000000.0


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def dt(epoch):
    return datetime.fromtimestamp(epoch)


def mh_ent(seen, frames=1, nbytes=10, route=()):
    return SimpleNamespace(last_seen=dt(seen), pac_n=frames, byte_n=nbytes, route=list(route))


class FakeMH:
    def __init__(self):
        self.db = {}            # port_id -> {call: entry}
        self.hist = []          # connection history entries, oldest first
        self.gen = 0

    @property
    def MH_db(self):
        return dict(self.db)

    def get_conn_hist_seq(self, seq=0):
        return self.gen, len(self.hist), self.hist[seq:]


def hist(call, ts, own='MD9OWN-1', port=1, incoming=True, disco=True, typ='USER'):
    return dict(from_call=call, own_call=own, port_id=port, conn_incoming=incoming, disco=disco, typ=typ,
                time=dt(ts))


class FakeBBS:
    def __init__(self, user='MD9BBS'):
        self.user, self.states = user, {}

    def get_pms_cfg(self):
        return {'user': self.user}

    def get_partner_states(self):
        return {call: dict(state='waiting', last_ok=ok) for call, ok in self.states.items()}


class FakeUDB:
    def __init__(self, soft=None):
        self.soft = soft or {}

    def get_entry(self, call, add_new=True):
        return SimpleNamespace(Software=self.soft[call]) if call in self.soft else None


def stamp(epoch):
    return dt(epoch).strftime('%Y-%m-%d %H:%M:%S')


class FakeDB:
    """ rows like sql_db: fwdPaths (path, destBBS, fromBBS, hops, R1..R6, lastUpdate),
        fwdNodes (node, Address, R1..R6, locator, lastUpdate) """
    def __init__(self):
        self.paths, self.nodes, self.reads = [], [], 0

    def bbs_get_fwdPaths(self):
        self.reads += 1
        return [(p, p.split('>')[-1], p.split('>')[0], p.count('>') + 1, '', '', '', '', '', '', stamp(t))
                for p, t in self.paths]

    def fwd_node_get(self):
        return [(n, f'{n}.#XX.DEU.EU', '', '', '', '', '', '', loc, stamp(t)) for n, loc, t in self.nodes]


class Handler:
    def __init__(self):
        self.mh, self.bbs, self.udb, self.db = FakeMH(), FakeBBS(), FakeUDB(), FakeDB()

    def get_database(self):
        return self.db

    def get_mh(self):
        return self.mh

    def get_bbs(self):
        return self.bbs

    def get_userDB(self):
        return self.udb


def sights(batches):
    return [s for b in batches for s in b['sights']]


def links(batches):
    return [l for b in batches for l in b['links']]


class MhFeedTest(unittest.TestCase):
    def setUp(self):
        self.h, self.clock = Handler(), Clock()
        self.feed = feeds.MhFeed(self.h, own_node=lambda: 'MD9OWN', clock=self.clock)

    def test_only_what_moved_since_the_start(self):
        self.h.mh.db = {1: {'MD1OLD': mh_ent(T0 - 3600), 'MD1NEW': mh_ent(T0 + 5, frames=4, nbytes=40)}}
        out = self.feed.take()
        self.assertEqual([(s['call'], s['how'], s['port']) for s in sights(out)], [('MD1NEW', 'heard', 1)])
        self.assertNotIn('frames', sights(out)[0])              # first sight: no difference known
        self.assertEqual(links(out), [dict(a='MD1NEW', b='MD9OWN', kind='heard', ts=T0 + 5, port=1)])
        self.assertEqual(out[0]['src'], 'MH')
        self.assertEqual(self.feed.take(), [])                  # nothing moved: nothing delivered
        self.h.mh.db[1]['MD1NEW'] = mh_ent(T0 + 70, frames=7, nbytes=100)
        self.h.mh.db[1]['MD1OLD'] = mh_ent(T0 + 71, frames=9, nbytes=90)
        got = {s['call']: s for s in sights(self.feed.take())}
        self.assertEqual((got['MD1NEW']['frames'], got['MD1NEW']['bytes']), (3, 60))
        self.assertEqual((got['MD1OLD']['frames'], got['MD1OLD']['bytes']), (8, 80))   # known since the start

    def test_via_digis(self):
        self.h.mh.db = {2: {'MD2ABC': mh_ent(T0 + 9, route=('MD3DIG', 'MD4DIG'))}}
        out = self.feed.take()
        self.assertEqual([(s['call'], s['how']) for s in sights(out)],
                         [('MD2ABC', 'via'), ('MD3DIG', 'digi'), ('MD4DIG', 'digi')])
        self.assertEqual([(l['a'], l['b'], l['kind']) for l in links(out)],
                         [('MD2ABC', 'MD3DIG', 'digi'), ('MD3DIG', 'MD4DIG', 'digi')])   # no 'heard' via digis

    def test_no_heard_link_to_itself(self):
        self.h.mh.db = {1: {'MD9OWN-3': mh_ent(T0 + 1)}}
        self.assertEqual(links(self.feed.take()), [])

    def test_counter_reset_gives_no_difference(self):
        self.h.mh.db = {1: {'MD1ABC': mh_ent(T0 + 1, frames=50, nbytes=500)}}
        self.feed.take()
        self.h.mh.db[1]['MD1ABC'] = mh_ent(T0 + 99, frames=2, nbytes=20)
        self.assertNotIn('frames', sights(self.feed.take())[0])

    def test_without_mh_or_node(self):
        self.assertEqual(feeds.MhFeed(SimpleNamespace(), clock=self.clock).take(), [])
        self.h.mh.db = {1: {'MD1ABC': mh_ent(T0 + 1)}}
        out = feeds.MhFeed(self.h, own_node=lambda: '', clock=self.clock).take()
        self.assertEqual((len(sights(out)), links(out)), (1, []))

    def test_batches_stay_small(self):
        self.h.mh.db = {1: {f'MD1A{i}': mh_ent(T0 + 1) for i in range(1500)}}
        out = self.feed.take()
        self.assertGreater(len(out), 1)
        self.assertTrue(all(len(b['sights']) + len(b['links']) <= feeds.BATCH_ITEMS for b in out))
        self.assertLessEqual(feeds.BATCH_ITEMS, cat.DEFAULTS['batch_max_items'])


class ConnFeedTest(unittest.TestCase):
    def setUp(self):
        self.h, self.clock = Handler(), Clock()
        self.feed = feeds.ConnFeed(self.h, clock=self.clock)

    def test_connection_ends_only(self):
        self.h.mh.hist = [hist('MD1OLD', T0 - 60),                       # before the start: history
                          hist('MD1ABC', T0 + 1, disco=False),             # the connect itself
                          hist('MD1ABC', T0 + 30),
                          hist('MD2XYZ', T0 + 40, incoming=False, typ=feeds.FWD_TYP, port=2),
                          hist('MD3DIG', T0 + 50, typ='DIGI MD4XYZ')]      # digipeated, not an own connection
        out = self.feed.take()
        self.assertEqual([(s['call'], s['how'], s.get('typ')) for s in sights(out)],
                         [('MD1ABC', 'in', None), ('MD2XYZ', 'out', 'BBS')])
        self.assertEqual([(l['a'], l['b'], l['kind'], l['port']) for l in links(out)],
                         [('MD9OWN-1', 'MD1ABC', 'conn', 1), ('MD9OWN-1', 'MD2XYZ', 'conn', 2)])
        self.assertEqual(self.feed.take(), [])                             # read on by sequence number
        self.h.mh.hist.append(hist('MD5NEW', T0 + 90))
        self.assertEqual([s['call'] for s in sights(self.feed.take())], ['MD5NEW'])

    def test_reset_of_the_history(self):
        self.h.mh.hist = [hist('MD1ABC', T0 + 1), hist('MD2ABC', T0 + 2)]
        self.feed.take()
        self.h.mh.hist, self.h.mh.gen = [hist('MD3ABC', T0 + 3)], 1
        self.assertEqual([s['call'] for s in sights(self.feed.take())], ['MD3ABC'])


class BbsFeedTest(unittest.TestCase):
    def setUp(self):
        self.h, self.clock = Handler(), Clock()
        self.feed = feeds.BbsFeed(self.h, clock=self.clock)

    def test_good_forward_moves(self):
        self.h.bbs.states = {'MD1BOX': T0 + 10, 'MD2BOX': None, 'MD3BOX': T0 - 600}
        self.h.udb.soft = {'MD1BOX': 'FBB-7.0'}
        out = self.feed.take()
        self.assertEqual(sights(out), [dict(call='MD1BOX', ts=T0 + 10, port=cat.NO_PORT, typ='BBS', how='fwd',
                                            software='FBB-7.0')])
        self.assertEqual(links(out), [dict(a='MD9BBS', b='MD1BOX', kind='bbs_fwd', ts=T0 + 10, port=cat.NO_PORT)])
        self.assertEqual(self.feed.take(), [])
        self.h.bbs.states['MD3BOX'] = T0 + 99
        self.assertEqual([s['call'] for s in sights(self.feed.take())], ['MD3BOX'])
        self.assertEqual(self.feed.own_calls(), ('MD9BBS',))

    def test_no_bbs_or_no_own_call(self):
        self.assertEqual(feeds.BbsFeed(SimpleNamespace(), clock=self.clock).take(), [])
        self.h.bbs.user = 'NOCALL'
        self.h.bbs.states = {'MD1BOX': T0 + 1}
        out = self.feed.take()
        self.assertEqual((len(sights(out)), links(out), self.feed.own_calls()), (1, [], ()))


class BbsRouteTest(unittest.TestCase):
    """ R46: bbs_route from the stored R: line paths, locator from fwdNodes - read only """
    def setUp(self):
        self.h, self.clock = Handler(), Clock()
        self.feed = feeds.BbsFeed(self.h, clock=self.clock)

    def test_paths_give_routes_and_bbs(self):
        self.h.db.paths = [('MD1BOX>MD2BOX>MD3BOX', T0 + 20), ('MD7OLD>MD8OLD', T0 - 3600)]
        out = self.feed.take()
        self.assertEqual([(l['a'], l['b'], l['kind'], l['port']) for l in links(out)],
                         [('MD1BOX', 'MD2BOX', 'bbs_route', cat.NO_PORT), ('MD2BOX', 'MD3BOX', 'bbs_route', cat.NO_PORT)])
        self.assertEqual(sorted((s['call'], s['how'], s['typ']) for s in sights(out)),
                         [(c, 'rline', 'BBS') for c in ('MD1BOX', 'MD2BOX', 'MD3BOX')])
        self.assertEqual(self.feed.take(), [])             # read again only after DB_EVERY_S
        self.assertEqual(self.h.db.reads, 1)
        self.clock.t = T0 + feeds.DB_EVERY_S
        self.assertEqual(self.feed.take(), [])             # nothing moved
        self.h.db.paths[0] = ('MD1BOX>MD2BOX>MD3BOX', T0 + 700)
        self.clock.t = T0 + 2 * feeds.DB_EVERY_S
        self.assertEqual(len(links(self.feed.take())), 2)

    def test_locator_from_fwd_nodes(self):
        self.h.db.nodes = [('MD4BOX', 'JO40AA', T0 + 5), ('MD5BOX', '', T0 + 5), ('MD6BOX', 'JO40AA', T0 - 60)]
        out = sights(self.feed.take())
        self.assertEqual([(s['call'], s['loc']) for s in out], [('MD4BOX', 'JO40AA')])

    def test_rows_of_the_real_tables(self):
        """ column order of sql_db fwdPaths/fwdNodes as the BBS writes them (SQLite in memory) """
        import time
        from db_fixtures import make_memory_db
        db = make_memory_db(False)
        self.h.db = db
        feed = feeds.BbsFeed(self.h, clock=Clock(time.time() - 60))
        db._fwd_paths_insert([('MD1BOX.#XX.DEU.EU', ''), ('MD2BOX.#YY.DEU.EU', '')])
        db._fwd_path_node_insert([('MD2BOX.#YY.DEU.EU', '')])
        out = feed.take()
        self.assertEqual([(l['a'], l['b'], l['kind']) for l in links(out)], [('MD1BOX', 'MD2BOX', 'bbs_route')])
        self.assertEqual(sorted(s['call'] for s in sights(out)), ['MD1BOX', 'MD2BOX'])
        self.assertFalse([s for s in sights(out) if 'loc' in s])    # the BBS writes fwdNodes.locator empty

    def test_without_database_or_methods(self):
        for db in (None, object()):
            self.h.db = db
            self.assertEqual(feeds.BbsFeed(self.h, clock=self.clock).take(), [])


class EndToEndTest(unittest.TestCase):
    def inventory(self, **cfg):
        self.clock = Clock()
        self.store = MemoryStore()
        inv = NetInventory(self.store, cfg=dict(enabled=True, **cfg), clock=self.clock, sleep=mock.Mock(),
                           ports=lambda: {1: 'AXIP', 2: '2m'}, own_bases=lambda: ['MD9OWN'])
        self.h = Handler()
        return inv

    def test_three_sources_into_the_store(self):
        inv = self.inventory()
        with mock.patch('time.time', self.clock):
            self.assertEqual(sorted(feeds.register_feeds(inv, self.h, own_node=lambda: 'MD9OWN')),
                             ['BBS', 'CON', 'MH'])
        self.h.mh.db = {1: {'MD1ABC': mh_ent(T0 + 5), 'MD9OWN-3': mh_ent(T0 + 5)}}
        self.h.mh.hist = [hist('MD2XYZ', T0 + 6)]
        self.h.bbs.states = {'MD3BOX': T0 + 7}
        self.clock.t = T0 + 60
        inv.tick()
        self.assertEqual(sorted(self.store.station), ['MD1ABC', 'MD2XYZ', 'MD3BOX'])     # own call left out
        self.assertEqual(self.store.station['MD3BOX']['typ'], 'BBS')
        kinds = sorted(k[2] for k in self.store.link)
        self.assertEqual(kinds, ['bbs_fwd', 'conn', 'heard'])
        self.assertEqual(sorted({k[2] for k in self.store.seen_day}), ['BBS', 'CON', 'MH'])
        self.assertFalse([k for k in inv.counts if k.startswith('rejected')], inv.counts)

    def test_route_and_locator_into_the_store(self):
        inv = self.inventory()
        with mock.patch('time.time', self.clock):
            feeds.register_feeds(inv, self.h)
        self.h.db.paths = [('MD1BOX>MD2BOX', T0 + 5)]
        self.h.db.nodes = [('MD2BOX', 'JO40AA', T0 + 5)]
        self.clock.t = T0 + 60
        inv.tick()
        self.assertEqual([k[:3] for k in self.store.link], [('MD1BOX', 'MD2BOX', 'bbs_route')])
        self.assertEqual(self.store.station['MD2BOX']['typ'], 'BBS')
        self.assertTrue(str(self.store.station['MD2BOX'].get('loc', '')).startswith('JO40'),
                        self.store.station['MD2BOX'])
        self.assertFalse([k for k in inv.counts if k.startswith('rejected')], inv.counts)

    def test_switched_off_source_not_read(self):
        inv = self.inventory(src_mh=False, src_bbs=False)
        self.assertEqual(feeds.register_feeds(inv, self.h), ['CON'])


if __name__ == '__main__':
    unittest.main()
