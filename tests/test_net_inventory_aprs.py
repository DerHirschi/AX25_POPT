"""
R41 S4 (DEV-UserDB part): register_aprs - APRS over radio ('ARF') and APRS-IS ('AIS') as inventory suppliers.
The feed is a stand-in for DEV-APRS' AprsInventoryFeed (take(src), own_calls(), set_sources(set)). Calls invented.
"""
import unittest
from unittest import mock

from core.net_inventory import catalog as cat
from core.net_inventory.inventory import NetInventory, register_aprs
from core.net_inventory.memory_store import MemoryStore

NOW = 1_800_000_000


class FakeFeed:
    def __init__(self):
        self.batches = {'ARF': [], 'AIS': []}
        self.sources = None
        self.set_calls = []
        self.day_max = None

    def set_sources(self, sources):
        self.sources = set(sources)
        self.set_calls.append(set(sources))

    def set_ais_day_max(self, n):
        self.day_max = n

    def take(self, src):
        out, self.batches[src] = self.batches[src], []
        return out

    def own_calls(self):
        return ('MD1APR-9',)


class OldFeed(FakeFeed):
    set_ais_day_max = None                  # feed of an older DEV-APRS state


class FakeAis:
    def __init__(self, feed):
        self.feed = feed

    def inventory_feed(self):
        return self.feed


class FakeHandler:
    def __init__(self, ais):
        self.ais = ais

    def get_aprs_ais(self):
        return self.ais


def make(cfg=None, feed=None):
    cfg = dict(dict(enabled=True, src_aprs_is=True), **(cfg or {}))
    inv = NetInventory(MemoryStore(), cfg=cfg, clock=lambda: NOW, sleep=mock.Mock(), ports=lambda: {1: 'KISS-1'})
    handler = FakeHandler(FakeAis(feed) if feed is not None else None)
    return inv, handler


def batch(src, call, **kw):
    sight = dict(call=call, ts=NOW, port=1 if src == 'ARF' else cat.NO_PORT, how='pos', lat=50.0, lon=8.0)
    sight.update(kw)
    return dict(src=src, time=NOW, sights=[sight], links=[])


class RegisterAprsTest(unittest.TestCase):

    def test_two_sources_and_switches(self):
        feed = FakeFeed()
        inv, handler = make(feed=feed)
        self.assertTrue(register_aprs(inv, handler))
        self.assertEqual(sorted(inv.summary()['sources']), ['AIS', 'ARF'])
        self.assertEqual(feed.sources, {'ARF', 'AIS'})

    def test_aprs_is_off_by_default(self):
        self.assertFalse(cat.DEFAULTS['src_aprs_is'])
        self.assertTrue(cat.DEFAULTS['src_aprs_rf'])
        feed = FakeFeed()
        inv = NetInventory(MemoryStore(), cfg={'enabled': True}, clock=lambda: NOW, sleep=mock.Mock())
        register_aprs(inv, FakeHandler(FakeAis(feed)))
        self.assertEqual(feed.sources, {'ARF'})

    def test_day_max_goes_to_the_feed(self):
        feed = FakeFeed()
        inv, handler = make({'ais_day_max': 500}, feed)
        register_aprs(inv, handler)
        self.assertEqual(feed.day_max, 500)
        old = OldFeed()                         # a feed without it still works
        inv, handler = make(feed=old)
        self.assertTrue(register_aprs(inv, handler))
        self.assertEqual(old.sources, {'ARF', 'AIS'})

    def test_day_max_limits(self):
        from cfg.net_inventory_cfg import normalize_net_inventory_cfg
        self.assertEqual(normalize_net_inventory_cfg({'ais_day_max': 10 ** 6})['ais_day_max'], cat.AIS_DAY_MAX)
        self.assertEqual(normalize_net_inventory_cfg({'ais_day_max': 1})['ais_day_max'], 100)
        self.assertEqual(normalize_net_inventory_cfg({})['ais_day_max'], 10000)

    def test_switched_off_source_is_not_collected(self):
        feed = FakeFeed()
        inv, handler = make({'src_aprs_is': False}, feed)
        register_aprs(inv, handler)
        self.assertEqual(feed.sources, {'ARF'})
        feed = FakeFeed()
        inv, handler = make({'enabled': False}, feed)
        register_aprs(inv, handler)
        self.assertEqual(feed.sources, set())

    def test_take_per_source_reaches_the_store(self):
        feed = FakeFeed()
        inv, handler = make(feed=feed)
        register_aprs(inv, handler)
        feed.batches['ARF'] = [batch('ARF', 'MD2RF')]
        feed.batches['AIS'] = [batch('AIS', 'MD3IS'), batch('ARF', 'MD9BAD')]    # wrong src in the AIS take
        inv.tick()
        st = inv.store.net_station_get(['MD2RF', 'MD3IS', 'MD9BAD'])
        self.assertEqual(sorted(st), ['MD2RF', 'MD3IS'])

    def test_own_calls_are_not_stored(self):
        feed = FakeFeed()
        inv, handler = make(feed=feed)
        register_aprs(inv, handler)
        feed.batches['ARF'] = [batch('ARF', 'MD1APR-9')]
        inv.tick()
        self.assertEqual(inv.store.net_station_get(['MD1APR-9']), {})

    def test_no_aprs_object_gives_nothing(self):
        inv, handler = make()
        self.assertTrue(register_aprs(inv, handler))
        inv.tick()                                  # no error
        handler.ais = FakeAis(None)
        inv.tick()

    def test_new_feed_object_gets_the_sources(self):
        feed = FakeFeed()
        inv, handler = make({'src_aprs_rf': False}, feed)
        register_aprs(inv, handler)
        new = FakeFeed()                            # APRS part restarted
        handler.ais = FakeAis(new)
        inv.tick()
        self.assertEqual(new.sources, {'AIS'})
        self.assertEqual(len(feed.set_calls), 1)    # the old one is not touched again

    def test_stop_switches_collection_off(self):
        feed = FakeFeed()
        inv, handler = make(feed=feed)
        register_aprs(inv, handler)
        inv.stop(timeout=0)
        self.assertEqual(feed.sources, set())

    def test_limits_in_catalog(self):
        self.assertEqual(cat.AIS_DAY_MAX, 10000)
        self.assertEqual(cat.AIS_FILTER_MAX_KM, 1000)
        self.assertLessEqual(cat.AIS_TICK_MAX, cat.DEFAULTS['batch_max_items'] // 2)


if __name__ == '__main__':
    unittest.main()
