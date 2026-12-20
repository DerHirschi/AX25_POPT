"""
Port group TX mode 'distance' (PLAN_PROTOKOLL P5, idea.txt line 115): the member whose distance band
holds the station sends to it, e.g. a small omni antenna for 0-30 km, a big beam for 30 km and more.
Unknown locator or no band fits -> distance_fallback (user decision P-10: default 'last_rx').
Virtual clock, distances from a stub resolver; station_distance_km() with patched config/user DB.
"""
import unittest
from unittest import mock

from ax25.ax25_ports import port_group as pg
from ax25.ax25_ports.port_group import (PortGroup, normalize_group_cfg, dualport_cfg_from_portgroup,
                                        merge_dualport_edit, station_distance_km, DIST_CACHE_S)


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Resolver:
    """ distance stub: km per call, counts the calls (cache check) """
    def __init__(self, km: dict):
        self.km = dict(km)
        self.asked = []

    def __call__(self, call):
        self.asked.append(call)
        return self.km.get(call)


def group(clock, resolver, **cfg):
    base = dict(primary=1, members=[1, 2, 3], tx_mode='distance',
                dist_km={1: [0, 30], 2: [30, 0]}, hold_idle_s=0)
    base.update(cfg)
    return PortGroup(base, clock=clock, distance_fn=resolver)


class TestConfig(unittest.TestCase):
    def test_defaults_and_cleanup(self):
        cfg = normalize_group_cfg(dict(primary=1, members=[1, 2], tx_mode='distance',
                                       dist_km={'1': ['0', '30'], 2: [30, None], 9: [0, 5], 3: 'x'},
                                       distance_fallback='nonsense'))
        self.assertEqual(cfg['tx_mode'], 'distance')
        self.assertEqual(cfg['dist_km'], {1: [0.0, 30.0], 2: [30.0, 0.0]})    # 9 no member, 3 broken
        self.assertEqual(cfg['distance_fallback'], 'last_rx')
        self.assertEqual(normalize_group_cfg({})['dist_km'], {})

    def test_old_dualport_window_keeps_distance(self):
        """ the old window shows 'distance' as auto TX / last heard and must not overwrite it """
        groups = {1: dict(primary=1, members=[1, 2], tx_mode='distance', dist_km={1: [0, 30]})}
        shown = dualport_cfg_from_portgroup(groups)
        self.assertEqual((shown[1]['auto_tx'], shown[1]['auto_tx_mode']), (True, 1))
        edit = {1: dict(shown[1], secondary_port_id=3)}
        merged = merge_dualport_edit(groups, edit)
        self.assertEqual(merged[1]['tx_mode'], 'distance')
        self.assertEqual(merged[1]['dist_km'], {1: [0.0, 30.0]})


class TestDistanceChoice(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.res = Resolver({'MD1NAH': 12.0, 'MD2FER': 85.5, 'MD3GRZ': 30.0, 'MD4NUL': 0.0})

    def test_bands(self):
        g = group(self.clock, self.res)
        self.assertEqual(g.choose_tx('MD1NAH'), (1, 'distance'))
        self.assertEqual(g.choose_tx('MD2FER'), (2, 'distance'))
        self.assertEqual(g.choose_tx('MD3GRZ'), (2, 'distance'))      # lower limit belongs to the band
        self.assertEqual(g.choose_tx('MD4NUL'), (1, 'distance'))

    def test_unknown_locator_falls_back_to_last_rx(self):
        g = group(self.clock, self.res)
        g.rx_in(b'f1', 3, call='MD9UNB')                     # first heard on member 3
        self.assertEqual(g.choose_tx('MD9UNB'), (3, 'last_rx'))
        self.assertEqual(g.choose_tx('MD8NIE'), (1, 'primary'))    # never heard: primary

    def test_no_band_fits_uses_fallback(self):
        g = group(self.clock, self.res, dist_km={1: [0, 10]}, distance_fallback='primary')
        g.rx_in(b'f1', 2, call='MD2FER')
        self.assertEqual(g.choose_tx('MD2FER'), (1, 'primary'))

    def test_member_order_decides_overlap(self):
        g = group(self.clock, self.res, dist_km={2: [0, 50], 1: [0, 100]})
        self.assertEqual(g.choose_tx('MD1NAH'), (1, 'distance'))     # member order 1, 2, 3

    def test_rx_only_member_never_chosen(self):
        g = group(self.clock, self.res, rx_only=[2], dist_km={2: [30, 0], 3: [30, 0]})
        self.assertEqual(g.choose_tx('MD2FER'), (3, 'distance'))

    def test_held_per_link(self):
        """ a running link stays on its member even if the distance changes (B6) """
        g = group(self.clock, self.res, hold_idle_s=10)
        self.assertEqual(g.choose_tx('MD1NAH'), (1, 'distance'))
        self.res.km['MD1NAH'] = 70.0
        g._dist_cache.clear()
        self.assertEqual(g.choose_tx('MD1NAH', busy=True), (1, 'held'))
        self.clock.now += 11
        self.assertEqual(g.choose_tx('MD1NAH'), (2, 'distance'))

    def test_station_tx_wins(self):
        g = group(self.clock, self.res, station_tx={'MD1NAH': 3})
        self.assertEqual(g.choose_tx('MD1NAH'), (3, 'station'))

    def test_cache(self):
        g = group(self.clock, self.res)
        for _ in range(5):
            g.choose_tx('MD1NAH')
        self.assertEqual(self.res.asked, ['MD1NAH'])
        self.clock.now += DIST_CACHE_S + 1
        g.choose_tx('MD1NAH')
        self.assertEqual(self.res.asked, ['MD1NAH', 'MD1NAH'])
        g.choose_tx('MD9UNB')                                 # unknown is cached too
        g.choose_tx('MD9UNB')
        self.assertEqual(self.res.asked.count('MD9UNB'), 1)

    def test_resolver_not_asked_in_other_modes(self):
        g = group(self.clock, self.res, tx_mode='primary')
        g.choose_tx('MD1NAH')
        self.assertEqual(self.res.asked, [])

    def test_resolver_error_is_unknown(self):
        def broken(_call):
            raise RuntimeError('db')
        g = group(self.clock, broken)
        self.assertEqual(g.choose_tx('MD1NAH'), (1, 'primary'))

    def test_resolver_runs_outside_the_lock(self):
        seen = []
        g = None

        def resolver(call):
            seen.append(g._lock.locked())
            return 5.0
        g = group(self.clock, resolver)
        g.choose_tx('MD1NAH')
        self.assertEqual(seen, [False])

    def test_digi_is_the_reference(self):
        """ the port asks with the next hop (first digi not repeated yet): its distance counts """
        g = group(self.clock, Resolver({'MD5DIG': 60.0, 'MD1NAH': 5.0}))
        self.assertEqual(g.choose_tx('MD5DIG'), (2, 'distance'))

    def test_station_rows_show_km(self):
        g = group(self.clock, self.res)
        g.rx_in(b'f1', 2, call='MD2FER')
        g.rx_in(b'f2', 2, call='MD9UNB')
        g.choose_tx('MD2FER')
        g.choose_tx('MD9UNB')
        rows = {r['call']: r for r in g.station_rows()}
        self.assertEqual((rows['MD2FER']['tx_port'], rows['MD2FER']['tx_reason'], rows['MD2FER']['dist_km']),
                         (2, 'distance', 85.5))
        self.assertEqual((rows['MD9UNB']['tx_reason'], rows['MD9UNB']['dist_km']), ('last_rx', None))


class _Cfg:
    def __init__(self, loc):
        self.loc = loc

    def get_guiCFG_locator(self):
        return self.loc


class _DB:
    def __init__(self, locs):
        self.locs = locs

    def get_locator(self, call):
        return self.locs.get(call, '')


class TestStationDistance(unittest.TestCase):
    def km(self, own, locs, call):
        with mock.patch('cfg.popt_config.POPT_CFG', _Cfg(own)), \
                mock.patch('UserDB.UserDBmain.USER_DB', _DB(locs)):
            return station_distance_km(call)

    def test_distance(self):
        km = self.km('JO61', {'MD1NAH': 'JO62'}, 'MD1NAH')        # one square north: ~111 km
        self.assertAlmostEqual(km, 111.2, delta=1.0)
        self.assertEqual(self.km('jo61aa', {'MD1NAH': 'JO61AA'}, 'MD1NAH'), 0.0)

    def test_unknown_or_invalid(self):
        self.assertIsNone(self.km('', {'MD1NAH': 'JO62'}, 'MD1NAH'))
        self.assertIsNone(self.km('JO61', {}, 'MD1NAH'))
        self.assertIsNone(self.km('JO61', {'MD1NAH': 'ZZ99'}, 'MD1NAH'))
        self.assertIsNone(self.km('JO61', {'MD1NAH': 'hallo'}, 'MD1NAH'))

    def test_default_resolver(self):
        self.assertIs(PortGroup(dict(primary=1, members=[1, 2]))._distance_fn, pg.station_distance_km)


if __name__ == '__main__':
    unittest.main()
