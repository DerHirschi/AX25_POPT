"""PRIO 63 B1 (DEV-UserDB): NetInventory - checking, buffer, merging, throttled writing (core/net_inventory).

Store: memory_store.MemoryStore (the interface DEV-DB builds in part A). Supplier: a stand-in for the NET/ROM
feed in the batch format of DATENMODELL_NETZINVENTAR.md section 4. Calls invented (MD<n>xxx).
"""
import unittest
from unittest import mock

from core.net_inventory import catalog as cat
from core.net_inventory.buffer import InventoryBuffer
from core.net_inventory.inventory import WARN_EVERY_S, NetInventory, register_netrom
from core.net_inventory.memory_store import MemoryStore
from core.net_inventory.validate import check_batch, normalize_call

NOW = 1_800_000_000          # fixed clock (UTC 2027-01-15)
DAY = '2027-01-15'


def nr_sight(call, ts=NOW, **kw):
    entry = dict(call=call, ts=ts, port=1, typ='NODE', how='node', alias='', software='')
    entry.update(kw)
    return entry


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class FakeEngine:
    def __init__(self):
        self.batches = []
        self.own = frozenset(('MD1NOD',))
        self.taken = 0

    def take_inventory(self):
        self.taken += 1
        out, self.batches = self.batches, []
        return out

    def own_calls(self):
        return self.own


class FakeHandler:
    def __init__(self, engine):
        self.engine = engine

    def get_routing_engine(self):
        return self.engine


def make(cfg=None, store=None, clock=None):
    cfg = dict(dict(enabled=True), **(cfg or {}))       # factory default is off (B2)
    inv = NetInventory(store or MemoryStore(), cfg=cfg, clock=clock or Clock(), sleep=mock.Mock(),
                       ports=lambda: {1: 'KISS-1', 2: 'AXIP'})
    eng = FakeEngine()
    register_netrom(inv, FakeHandler(eng))
    return inv, eng


class CallTest(unittest.TestCase):
    def test_normalize(self):
        # KOORDINATION>USERDB-55: no digit/letter required any more (AX.25/NET/ROM rule, CB nodes like 'FRNOD')
        for raw, want in (('md1abc', 'MD1ABC'), ('MD1ABC-0', 'MD1ABC'), ('MD1ABC-07', 'MD1ABC-7'),
                          (' MD2XY-15 ', 'MD2XY-15'), ('MD1ABC-16', ''), ('ABCDEF', 'ABCDEF'), ('123', '123'),
                          ('MD1ABCD', ''), ('MD1-A', ''), ('', ''), (None, ''), ('MD1 ABC', '')):
            with self.subTest(raw=raw):
                self.assertEqual(normalize_call(raw), want)


class CheckBatchTest(unittest.TestCase):
    def test_good_batch_and_rejects(self):
        batch = dict(time=NOW, src='NR', sights=[
            nr_sight('MD1ABC', alias='#HID', software='NetRom+', first_seen=NOW - 3600, extra=1),
            nr_sight('bad call'),
            nr_sight('MD2ABC', ts=NOW + 301),
            nr_sight('MD3ABC', ts=NOW - 8 * 86400),
            nr_sight('MD4ABC', port=9),
            nr_sight('MD5ABC', typ='SPACESHIP', how='teleport'),
        ], links=[
            dict(a='MD1ABC', b='MD2ABC', kind='nr_route', ts=NOW, port=-1, quality=200),
            dict(a='MD1ABC', b='MD2ABC', kind='nr_path', ts=NOW, port=None, quality=200),
            dict(a='MD1ABC', b='MD1ABC', kind='nr_path', ts=NOW),
            dict(a='MD1ABC', b='MD2ABC', kind='wormhole', ts=NOW),
        ])
        res = check_batch(batch, NOW, ports={1, 2})
        self.assertEqual([s['call'] for s in res.sights], ['MD1ABC', 'MD5ABC'])
        first = res.sights[0]
        self.assertEqual((first['alias'], first['hidden'], first['software'], first['first_seen']),
                         ('HID', True, 'NetRom+', NOW - 3600))
        self.assertNotIn('typ', res.sights[1])
        self.assertNotIn('how', res.sights[1])
        self.assertEqual(res.unknown_keys, {'extra'})
        self.assertEqual(dict(res.rejected), dict(call=2, ts=2, port=1, typ_value=1, how_value=1, kind=1))
        self.assertEqual([(x['kind'], x['port'], x.get('quality')) for x in res.links],
                         [('nr_route', -1, 200), ('nr_path', -1, None)])

    def test_hidden_key_and_src_per_entry(self):
        res = check_batch(dict(sights=[nr_sight('MD1ABC', alias='ABC', hidden=True, src='NR')]), NOW, default_src='')
        self.assertEqual((res.sights[0]['src'], res.sights[0]['hidden']), ('NR', True))
        res = check_batch(dict(sights=[nr_sight('MD1ABC')]), NOW, default_src='XX')
        self.assertEqual(dict(res.rejected), dict(src=1))

    def test_too_big_batch_is_dropped_whole(self):
        batch = dict(src='NR', sights=[nr_sight(f'MD{n % 10}A{chr(65 + n // 10)}') for n in range(30)])
        res = check_batch(batch, NOW, batch_max_items=20)
        self.assertEqual((res.sights, dict(res.rejected)), ([], dict(batch_too_big=30)))

    def test_position_checks(self):
        res = check_batch(dict(src='ARF', sights=[
            dict(call='MD1ABC', ts=NOW, lat=50.1, lon=8.6, loc='JO40hd', how='pos'),
            dict(call='MD2ABC', ts=NOW, lat=0, lon=0, loc='ZZ99'),
            dict(call='MD3ABC', ts=NOW, lat=95.0, lon=8.0, mobile=True),
        ]), NOW)
        a, b, c = res.sights
        self.assertEqual((a['lat'], a['lon'], a['loc']), (50.1, 8.6, 'JO40HD'))
        self.assertFalse({'lat', 'lon', 'loc'} & set(b))
        self.assertEqual(('lat' in c, c['mobile']), (False, True))


class BufferTest(unittest.TestCase):
    def s(self, call, ts, src='NR', port=1, **kw):
        out = dict(call=call, src=src, ts=ts, port=port)
        out.update(kw)
        return out

    def test_windows_counted_once_also_across_ticks(self):
        buf = InventoryBuffer()
        base = NOW - NOW % cat.WINDOW_S
        buf.add([self.s('MD1ABC', base + 10), self.s('MD1ABC', base + 70), self.s('MD1ABC', base + 610)])
        d = buf.drain()
        ent = d.stations[('MD1ABC', 'NR', 1)]
        self.assertEqual((ent.new_windows, ent.first, ent.last, d.station_windows['MD1ABC']), (2, base + 10, base + 610, 2))
        buf.add([self.s('MD1ABC', base + 620), self.s('MD1ABC', base + 620, src='MH', port=2, frames=3)])
        d = buf.drain()
        self.assertEqual(d.stations[('MD1ABC', 'NR', 1)].new_windows, 0)      # same window as before
        self.assertEqual(d.stations[('MD1ABC', 'MH', 2)].new_windows, 1)
        self.assertEqual(d.station_windows['MD1ABC'], 0)                     # station: window already counted
        self.assertEqual(d.stations[('MD1ABC', 'MH', 2)].days[DAY][3], 3)

    def test_newest_fields_win_and_limit(self):
        buf = InventoryBuffer(buffer_max=2)
        buf.add([self.s('MD1ABC', NOW, alias='NEW'), self.s('MD1ABC', NOW - 50, alias='OLD'),
                 self.s('MD2ABC', NOW), self.s('MD3ABC', NOW)])
        d = buf.drain()
        self.assertEqual(d.stations[('MD1ABC', 'NR', 1)].fields['alias'], 'NEW')
        self.assertEqual(len(d.stations), 2)
        self.assertEqual(buf.dropped['buffer_full'], 1)

    def test_put_back_merges(self):
        buf = InventoryBuffer()
        buf.add([self.s('MD1ABC', NOW - 700, alias='OLD')])
        old = buf.drain()
        buf.add([self.s('MD1ABC', NOW, alias='NEW')])
        buf.put_back(old)
        ent = buf.drain().stations[('MD1ABC', 'NR', 1)]
        self.assertEqual((ent.first, ent.last, ent.fields['alias'], ent.new_windows), (NOW - 700, NOW, 'NEW', 2))


class WorkerLogTest(unittest.TestCase):
    def test_lasting_tick_error_logged_once(self):
        """ CLEANUP>R39: a tick failing in every round of the worker logs once, not a traceback per pull_s """
        inv, _ = make()
        inv._ports_fn = None
        inv._stop = mock.Mock(wait=mock.Mock(side_effect=[False] * 6 + [True]))
        from cfg.log_helpers import Throttle
        with mock.patch('cfg.log_helpers._THROTTLE', Throttle()), \
                mock.patch.object(inv, 'tick', side_effect=RuntimeError('lasting r39')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            inv._run()
        self.assertEqual(len([o for o in logs.output if 'lasting r39' in o]), 1)


class WarnThrottleTest(unittest.TestCase):
    def test_warning_once_per_minute_with_count(self):
        """ CLEANUP>USERDB-2 U1: _warn goes through log_throttled with the inventory's own clock """
        clock = Clock()
        inv, _ = make(clock=clock)
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(5):
                inv._warn('bad_call', 'NR', 'entries rejected')
            clock.t += WARN_EVERY_S
            inv._warn('bad_call', 'NR', 'entries rejected')
            inv._warn('bad_ts', 'NR', 'other reason')
        lines = [o for o in logs.output if 'NetInventory' in o]
        self.assertEqual(len(lines), 3)
        self.assertIn('+4 suppressed', lines[1])


class InventoryTest(unittest.TestCase):
    def test_netrom_tick_writes_everything(self):
        inv, eng = make()
        eng.batches = [dict(time=NOW, src='NR', sights=[
            nr_sight('MD1ABC', alias='ABC', software='NetRom+', first_seen=NOW - 7200),
            nr_sight('MD2ABC', how='broadcast', alias='XYZ', hidden=True),
            nr_sight('MD1NOD'),                                         # own node: no sighting
        ], links=[dict(a='MD1NOD', b='MD1ABC', kind='nr_neighbour', ts=NOW, port=1),
                  dict(a='MD1ABC', b='MD2ABC', kind='nr_route', ts=NOW, port=-1, quality=180)])]
        inv.tick()
        st = inv.store.station
        self.assertEqual(sorted(st), ['MD1ABC', 'MD2ABC'])
        a = st['MD1ABC']
        self.assertEqual((a['typ'], a['typ_src'], a['alias'], a['alias_hidden'], a['software'], a['first_seen'],
                          a['last_seen'], a['last_src'], a['last_how'], a['last_port'], a['seen_n'], a['base_call']),
                         ('NODE', 'NR', 'ABC', 0, 'NetRom+', NOW - 7200, NOW, 'NR', 'node', 1, 1, 'MD1ABC'))
        self.assertEqual(st['MD2ABC']['alias_hidden'], 1)
        self.assertEqual(inv.store.seen_day[(DAY, 'MD1ABC', 'NR', 1)]['n'], 1)
        self.assertEqual(sorted(k[2] for k in inv.store.link), ['nr_neighbour', 'nr_route'])
        self.assertEqual(list(inv.store.link_day), [(DAY, 'MD1ABC', 'MD2ABC', 'nr_route')])
        self.assertEqual(sorted(e['kind'] for e in inv.store.events), ['new_station', 'new_station'])
        self.assertEqual(inv.summary()['counts']['own'], 1)
        self.assertEqual(eng.taken, 1)

    def test_later_ticks_update_and_raise_events(self):
        clock = Clock()
        inv, eng = make(clock=clock)
        eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC', alias='ABC', software='TheNet')])]
        inv.tick()
        clock.t += 600
        eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC', ts=clock.t, alias='ABD', software='NetRom+')])]
        inv.tick()
        a = inv.store.station['MD1ABC']
        self.assertEqual((a['alias'], a['software'], a['seen_n'], a['first_seen'], a['last_seen']),
                         ('ABD', 'NetRom+', 2, NOW, NOW + 600))
        kinds = [(e['kind'], e['old'], e['new']) for e in inv.store.events if e['kind'] != 'new_station']
        self.assertEqual(kinds, [('alias_change', 'ABC', 'ABD'), ('software_change', 'TheNet', 'NetRom+')])

    def test_type_rank(self):
        inv, _eng = make()
        inv.sight('MH', dict(call='MD1ABC', ts=NOW, port=1, typ='DIGI', how='digi'))
        inv.tick()
        inv.sight('NR', nr_sight('MD1ABC', ts=NOW + 1))
        inv.tick()
        self.assertEqual(inv.store.station['MD1ABC']['typ'], 'NODE')
        inv.sight('MH', dict(call='MD1ABC', ts=NOW + 2, port=1, typ='DIGI', how='digi'))
        inv.tick()
        a = inv.store.station['MD1ABC']
        self.assertEqual((a['typ'], a['typ_src'], a['last_src']), ('NODE', 'NR', 'MH'))
        self.assertEqual([e['new'] for e in inv.store.events if e['kind'] == 'typ_change'], ['NODE'])

    def test_type_rank_expires(self):
        clock = Clock()
        inv, _eng = make(clock=clock)
        inv.sight('NR', nr_sight('MD1ABC'))
        inv.tick()
        clock.t += 91 * 86400
        inv.sight('MH', dict(call='MD1ABC', ts=clock.t, port=1, typ='DIGI', how='digi'))
        inv.tick()
        self.assertEqual(inv.store.station['MD1ABC']['typ'], 'DIGI')

    def test_position_jump_needs_confirmation(self):
        clock = Clock()
        inv, _eng = make(clock=clock)

        def pos(lat, lon):
            inv.sight('ARF', dict(call='MD1ABC', ts=clock.t, lat=lat, lon=lon, how='pos'))
            inv.tick()
            clock.t += 60
        pos(50.0, 8.0)
        pos(50.001, 8.0)                    # < 500 m: no history row
        for _ in range(2):
            pos(52.5, 13.4)                 # > 50 km within 24 h: only noted
        a = inv.store.station['MD1ABC']
        self.assertEqual((round(a['lat'], 3), a['pos_src']), (50.001, 'ARF'))
        hist = sorted(inv.store.pos_hist.values(), key=lambda r: r['ts'])
        self.assertEqual([r['accepted'] for r in hist], [1, 0, 0])
        self.assertEqual(len([e for e in inv.store.events if e['kind'] == 'pos_jump']), 1)
        pos(52.5, 13.4)                     # third time: taken
        a = inv.store.station['MD1ABC']
        self.assertEqual((a['lat'], a['loc'][:4]), (52.5, 'JO62'))
        self.assertEqual(sorted(r['accepted'] for r in inv.store.pos_hist.values()), [0, 0, 1, 1])

    def test_lower_position_rank_never_overwrites(self):
        inv, _eng = make()
        inv.sight('ARF', dict(call='MD1ABC', ts=NOW, lat=50.0, lon=8.0, how='pos'))
        inv.tick()
        inv.sight('MH', dict(call='MD1ABC', ts=NOW + 5, port=1, loc='JO62QM', how='heard'))
        inv.tick()
        self.assertEqual((inv.store.station['MD1ABC']['pos_src'], inv.store.station['MD1ABC']['lat']), ('ARF', 50.0))

    def test_switched_off_source_is_not_called(self):
        inv, eng = make(cfg=dict(src_nr=False))
        eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC')])]
        inv.tick()
        self.assertEqual((eng.taken, inv.store.station), (0, {}))
        inv, eng = make(cfg=dict(enabled=False))
        inv.tick()
        self.assertEqual(eng.taken, 0)
        self.assertFalse(cat.DEFAULTS['enabled'])                 # factory: off

    def test_own_base_calls_cover_every_ssid(self):
        inv = NetInventory(MemoryStore(), cfg=dict(enabled=True), clock=Clock(), sleep=mock.Mock(),
                           own_bases=lambda: ['MD3OWN'])
        inv.sight('NR', nr_sight('MD3OWN-9'))
        inv.sight('NR', nr_sight('MD3OWNX'[:6] + '-1'))         # MD3OWN-1: own as well
        inv.sight('NR', nr_sight('MD4ABC'))
        inv.tick()
        self.assertEqual(sorted(inv.store.station), ['MD4ABC'])

    def test_transactions_bounded_with_pause(self):
        inv, eng = make(cfg=dict(tx_max_items=2, tx_pause_ms=50))
        eng.batches = [dict(src='NR', sights=[nr_sight(f'MD{n}ABC') for n in range(5)])]
        inv.tick()
        self.assertEqual(inv.store.calls.count('net_inventory_write'), 3)
        self.assertEqual([c.args for c in inv._sleep.call_args_list], [(0.05,), (0.05,)])
        self.assertEqual(len(inv.store.station), 5)

    def test_store_failure_retries_once_then_drops(self):
        store = MemoryStore()
        inv, eng = make(store=store)
        with mock.patch.object(store, 'net_inventory_write', side_effect=OSError('disk')):
            eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC')])]
            inv.tick()
            self.assertEqual(len(inv.buffer), 1)                # back in the buffer
            inv.tick()
        self.assertEqual(len(inv.buffer), 0)
        self.assertEqual(inv.summary()['counts']['dropped:store'], 1)
        self.assertEqual(store.station, {})

    def test_retry_after_failure_counts_once(self):
        store = MemoryStore()
        inv, eng = make(store=store)
        real, calls = store.net_inventory_write, []

        def flaky(tables):
            calls.append(sorted(tables))
            if len(calls) == 2:
                raise OSError('disk')           # the link chunk fails after the stations went in
            return real(tables)
        with mock.patch.object(store, 'net_inventory_write', side_effect=flaky):
            eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC')],
                                links=[dict(a='MD1ABC', b='MD2ABC', kind='nr_route', ts=NOW, port=-1, quality=9)])]
            inv.tick()
            inv.tick()
        self.assertEqual(store.link[('MD1ABC', 'MD2ABC', 'nr_route', -1)]['n'], 1)
        a = store.station['MD1ABC']
        self.assertEqual((a['seen_n'], store.seen_day[(DAY, 'MD1ABC', 'NR', 1)]['n']), (1, 1))
        self.assertEqual(len([e for e in store.events if e['kind'] == 'new_station']), 1)
        eng.batches = [dict(src='NR', sights=[nr_sight('MD2ABC')])]
        inv.tick()                                              # works again
        self.assertIn((DAY, 'MD2ABC', 'NR', 1), store.seen_day)

    def test_db_off_counts_as_not_written(self):
        store = MemoryStore()
        inv, eng = make(store=store)
        with mock.patch.object(store, 'net_inventory_write', return_value=None):
            inv.sight('NR', nr_sight('MD1ABC'))
            inv.tick()
        self.assertEqual(len(inv.buffer), 1)                    # kept for one retry
        inv.tick()
        self.assertEqual(store.station['MD1ABC']['seen_n'], 1)

    def test_supplier_failure_does_not_stop_the_tick(self):
        inv, _eng = make()
        inv.register_source('MH', mock.Mock(side_effect=RuntimeError('boom')))
        inv.sight('NR', nr_sight('MD1ABC'))
        inv.tick()
        self.assertIn('MD1ABC', inv.store.station)

    def test_no_engine_gives_nothing(self):
        inv = NetInventory(MemoryStore(), clock=Clock(), sleep=mock.Mock())
        self.assertTrue(register_netrom(inv, FakeHandler(None)))
        inv.tick()
        self.assertEqual(inv.store.station, {})
        self.assertFalse(inv.register_source('XYZ', lambda: []))

    def test_worker_start_stop(self):
        inv, eng = make(cfg=dict(pull_s=3600))
        inv.start()
        self.assertTrue(inv.summary()['running'])
        eng.batches = [dict(src='NR', sights=[nr_sight('MD1ABC')])]
        inv.stop()
        self.assertFalse(inv.summary()['running'])
        self.assertIn('MD1ABC', inv.store.station)              # last tick on stop
        self.assertEqual(inv.store.ports, {1: 'KISS-1', 2: 'AXIP'})


if __name__ == '__main__':
    unittest.main()
