"""APRS as supplier of the network inventory (R41 S4, USERDB>APRS-1). Test data only, never APRS-IS or radio."""
import unittest
from unittest import mock

from core.net_inventory import catalog as cat
from core.net_inventory.validate import CheckResult, check_sight, check_link
from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_inventory import AprsInventoryFeed, is_filter_limited, sight_of, links_of

T0 = 1798000000.0           # 2026-12-23 UTC


def _limits(day=10000, km=1000, tick=2500):
    return mock.patch.multiple(cat, create=True, AIS_DAY_MAX=day, AIS_FILTER_MAX_KM=km, AIS_TICK_MAX=tick)


def _rf(call='MD1ABC', port='1', **kw):
    pack = {'from': call, 'port_id': port, 'raw': f'{call}>APRS:!5000.00N/00800.00E-', 'format': 'uncompressed',
            'latitude': 50.0, 'longitude': 8.0, 'symbol': '-', 'symbol_table': '/', 'path': [], 'distance': 12}
    pack.update(kw)
    return pack


def _is(call='MD2XYZ', **kw):
    return _rf(call, port=APRS_INET_PORT_ID, path=['TCPIP*', 'qAC', 'MD9SRV'], **kw)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class TestFilter(unittest.TestCase):
    def test_limited(self):
        with _limits():
            for text in ('r/50/8/100', 'b/MD1ABC', 'p/MD', 'f/MD1ABC/50', 'o/OBJ', 's/->', 'e/MD9GW',
                         'r/50/8/1000', 'm/200', 't/poimqstunw r/50/8/300', 'r/50/8/300 -b/MD1XXX'):
                self.assertTrue(is_filter_limited(text), text)

    def test_not_limited(self):
        with _limits():
            for text in ('', None, '   ', 'r/0/0/99999', 't/poimqstunw', 'r/50/8/100 r/0/0/20000',
                         'f/MD1ABC/5000 b/MD1ABC', 'm/1001', '-b/MD1ABC', 'a/60/0/40/20', 'r/50/8/x', 'b/'):
                self.assertFalse(is_filter_limited(text), text)

    def test_limit_from_catalog(self):
        with _limits(km=50):
            self.assertFalse(is_filter_limited('r/50/8/100'))
            self.assertTrue(is_filter_limited('r/50/8/50'))


class TestSight(unittest.TestCase):
    def test_position_station_has_no_typ(self):
        s = sight_of(_rf(), T0, 1)
        self.assertEqual((s['call'], s['port'], s['how'], s['frames']), ('MD1ABC', 1, 'pos', 1))
        self.assertNotIn('typ', s)                  # USERDB>APRS-1 2: NODE of NET/ROM keeps its rank
        self.assertEqual((s['lat'], s['lon']), (50.0, 8.0))
        self.assertNotIn('mobile', s)

    def test_wx_igate_mobile(self):
        self.assertEqual(sight_of(_rf(format='wx', weather={'temperature': 1}), T0, 1)['typ'], 'APRS-WX')
        self.assertEqual(sight_of(_rf(symbol='&'), T0, 1)['typ'], 'IGATE')
        self.assertTrue(sight_of(_rf(course=90, speed=30), T0, 1)['mobile'])
        self.assertNotIn('mobile', sight_of(_rf(course=0, speed=0), T0, 1))

    def test_object_only_sender(self):
        s = sight_of(_rf(format='object', object_name='FIELD', symbol='&'), T0, 1)
        self.assertEqual((s['call'], s['how']), ('MD1ABC', 'obj'))
        for key in ('lat', 'lon', 'typ', 'mobile'):
            self.assertNotIn(key, s)

    def test_how(self):
        self.assertEqual(sight_of(_rf(format='message'), T0, 1)['how'], 'msg')
        self.assertEqual(sight_of(_rf(format='status'), T0, 1)['how'], 'status')
        s = sight_of({'from': 'MD1ABC', 'format': 'beacon'}, T0, 1)
        self.assertNotIn('how', s)

    def test_non_finite_position_dropped(self):
        s = sight_of(_rf(latitude=float('nan'), longitude=8.0), T0, 1)
        self.assertNotIn('lat', s)

    def test_inventory_accepts(self):
        res = CheckResult()
        for pack, port in ((_rf(), 1), (_rf(format='wx', weather={}), 1), (_is(), None),
                           (_rf(format='object', object_name='X'), 1)):
            ok = check_sight(sight_of(pack, T0, port), 'ARF' if port else 'AIS', T0, {1: 'P1'}, res)
            self.assertIsNotNone(ok, pack)
        self.assertEqual(sum(res.rejected.values()), 0)


class TestLinks(unittest.TestCase):
    def test_used_digis_only(self):
        pack = _rf(path=['MD3DI*', 'WIDE1*', 'MD4DI*', 'WIDE2-1'])
        self.assertEqual([(x['a'], x['b']) for x in links_of(pack, T0, 1)], [('MD1ABC', 'MD3DI'), ('MD3DI', 'MD4DI')])
        self.assertTrue(all(x['kind'] == 'aprs_path' and x['port'] == 1 for x in links_of(pack, T0, 1)))

    def test_no_links(self):
        self.assertEqual(links_of(_rf(path=['WIDE1-1', 'WIDE2-2']), T0, 1), [])
        self.assertEqual(links_of(_rf(path=['MD3DI', 'WIDE2-1']), T0, 1), [])     # not used yet
        self.assertEqual(links_of(_rf(path=['WIDE2*']), T0, 1), [])
        got = links_of(_rf(path=['MD5GW*', 'qAR', 'MD6GW']), T0, 1)    # nothing after the q-construct
        self.assertEqual([(x['a'], x['b']) for x in got], [('MD1ABC', 'MD5GW')])

    def test_inventory_accepts(self):
        res = CheckResult()
        for x in links_of(_rf(path=['MD3DI*', 'MD4DI*']), T0, 1):
            self.assertIsNotNone(check_link(x, 'ARF', T0, {1: 'P1'}, res), x)
        self.assertEqual(sum(res.rejected.values()), 0)


class TestFeed(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.feed = AprsInventoryFeed(own_calls_fn=lambda: ['md1own'], clock=self.clock)

    def test_nothing_without_sources(self):
        with _limits():
            self.feed.set_ais_filter('r/50/8/100')
            self.feed.offer(_rf())
            self.feed.offer(_is())
            self.assertEqual(self.feed.take('ARF') + self.feed.take('AIS'), [])

    def test_rf_and_is_apart(self):
        with _limits():
            self.feed.set_sources({'ARF', 'AIS'})
            self.feed.set_ais_filter('r/50/8/100')
            self.feed.offer(_rf(path=['MD3DI*']))
            self.feed.offer(_is())
            arf, = self.feed.take('ARF')
            ais, = self.feed.take('AIS')
            self.assertEqual((arf['src'], [s['call'] for s in arf['sights']], len(arf['links'])), ('ARF', ['MD1ABC'], 1))
            self.assertEqual((ais['src'], [s['call'] for s in ais['sights']], ais['links']), ('AIS', ['MD2XYZ'], []))
            self.assertEqual(ais['sights'][0]['port'], cat.NO_PORT)
            self.assertEqual(self.feed.take('ARF'), [])         # taken
            self.assertEqual(self.feed.take('XYZ'), [])

    def test_is_needs_limiting_filter(self):
        with _limits():
            self.feed.set_sources({'AIS'})
            self.feed.offer(_is())                              # before login: no filter
            self.feed.set_ais_filter('r/0/0/99999')             # factory filter: worldwide
            self.feed.offer(_is())
            self.assertEqual(self.feed.take('AIS'), [])
            self.assertEqual(self.feed.counts['ais_no_filter'], 2)
            self.feed.set_ais_filter('r/50/8/200')
            self.feed.offer(_is())
            self.assertEqual(len(self.feed.take('AIS')), 1)

    def test_day_limit_and_reset(self):
        with _limits(day=3), self.assertLogs('PoPT', 'WARNING') as logs:
            self.feed.set_sources({'AIS'})
            self.feed.set_ais_filter('b/MD*')
            for i in range(6):
                self.feed.offer(_is(f'MD{i}AA'))
            self.feed.offer(_is('MD0AA'))                       # known today: still taken
            self.feed.offer(_is('MD9AA'))
            calls = [s['call'] for s in self.feed.take('AIS')[0]['sights']]
            self.assertEqual(calls, ['MD0AA', 'MD1AA', 'MD2AA', 'MD0AA'])
            self.assertEqual(self.feed.counts['ais_day_full'], 4)
            self.clock.t += 86400                               # next UTC day
            self.feed.offer(_is('MD5AA'))
            self.assertEqual([s['call'] for s in self.feed.take('AIS')[0]['sights']], ['MD5AA'])
        self.assertEqual(len([r for r in logs.records if 'APRS-IS calls today' in r.getMessage()]), 1)

    def test_tick_limit(self):
        with _limits(tick=2):
            self.feed.set_sources({'ARF', 'AIS'})
            self.feed.set_ais_filter('b/MD*')
            for i in range(5):
                self.feed.offer(_is(f'MD{i}AA'))
                self.feed.offer(_rf(f'MD{i}BB'))
            self.assertEqual(len(self.feed.take('AIS')[0]['sights']), 2)
            self.assertEqual(len(self.feed.take('ARF')[0]['sights']), 2)
            self.assertEqual((self.feed.counts['ais_tick_full'], self.feed.counts['arf_tick_full']), (3, 3))

    def test_switch_off_forgets(self):
        with _limits():
            self.feed.set_sources({'ARF'})
            self.feed.offer(_rf())
            self.feed.set_sources(set())
            self.assertEqual(self.feed.take('ARF'), [])

    def test_broken_packets(self):
        with _limits():
            self.feed.set_sources({'ARF'})
            for pack in (None, {}, {'from': ''}, _rf(path=42), _rf(port_id='x')):
                self.feed.offer(pack)
            self.feed.offer(_rf(latitude='nan', raw=None))

    def test_own_calls(self):
        self.assertEqual(self.feed.own_calls(), ('md1own',))
        self.assertEqual(AprsInventoryFeed(own_calls_fn=lambda: 1 / 0).own_calls(), ())


class TestAlarmHook(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.feed = AprsInventoryFeed(clock=Clock())
        self.feed.set_alarm_hook(lambda *a: self.calls.append(a))

    def test_rf_calls_with_distance_and_direct(self):
        self.feed.offer(_rf(distance=160))
        self.feed.offer(_rf('MD7AB', path=['MD3DI*'], distance=-1))
        self.assertEqual(self.calls, [('MD1ABC', 'ARF', 1, T0, 160.0, True), ('MD7AB', 'ARF', 1, T0, None, False)])

    def test_is_never_calls(self):
        """ user decision F2: APRS-IS never raises a station alarm, no option """
        with _limits():
            self.feed.set_sources({'ARF', 'AIS'})
            self.feed.set_ais_filter('b/MD*')
            for _ in range(3):
                self.feed.offer(_is())
        self.assertEqual(self.calls, [])

    def test_hook_error_does_not_break(self):
        with _limits():
            self.feed.set_alarm_hook(lambda *a: 1 / 0)
            self.feed.set_sources({'ARF'})
            self.feed.offer(_rf())
            self.assertEqual(self.feed.counts['alarm_error'], 1)
            self.assertEqual(len(self.feed.take('ARF')), 1)


class TestDayMaxSetting(unittest.TestCase):
    """ coordinator R41: the APRS-IS amount is a setting (net_inventory.ais_day_max), never above the hard limit """
    def test_setting_and_hard_limit(self):
        feed = AprsInventoryFeed(clock=Clock())
        with _limits(day=5):
            self.assertEqual(feed.ais_day_max(), 5)
            for value, want in ((2, 2), (50, 5), (0, 1), (-3, 1), ('x', 5), (None, 5), (True, 5), ('3', 3)):
                feed.set_ais_day_max(value)
                self.assertEqual(feed.ais_day_max(), want, value)

    def test_setting_limits_the_feed(self):
        feed = AprsInventoryFeed(clock=Clock())
        with _limits(day=100), self.assertLogs('PoPT', 'WARNING'):
            feed.set_sources({'AIS'})
            feed.set_ais_filter('b/MD*')
            feed.set_ais_day_max(2)
            for i in range(4):
                feed.offer(_is(f'MD{i}AA'))
            self.assertEqual(len(feed.take('AIS')[0]['sights']), 2)


class TestSettingsHint(unittest.TestCase):
    """ APRS-IS settings tab: the hint under the filter follows the typing """
    def test_hint_follows_filter(self):
        import tkinter as tk
        from tkinter import ttk
        from cfg.string_tab_aprs import STR_TABLE_APRS
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_AIS import APRSaisSettings
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        try:
            win = mock.Mock()
            win.style = ttk.Style(root)
            win.get_aprs_cfg.return_value = {'ais_filter': 'r/0/0/99999'}
            with _limits():
                tab = APRSaisSettings(ttk.Notebook(root), win)
                texts = {k: set(STR_TABLE_APRS[k]) for k in ('aprs_ais_inv_ok', 'aprs_ais_inv_wide')}
                self.assertIn(tab._inv_hint.cget('text'), texts['aprs_ais_inv_wide'])
                tab._ais_filter_var.set('r/50/8/150')
                self.assertIn(tab._inv_hint.cget('text'), texts['aprs_ais_inv_ok'])
                tab._ais_filter_var.set('')
                self.assertIn(tab._inv_hint.cget('text'), texts['aprs_ais_inv_wide'])
        finally:
            root.destroy()


class TestStationAlarmWiring(unittest.TestCase):
    """ APRSmain._station_alarm -> MH.station_alarm_heard (STATISTIK>APRS-15) """
    def _station(self, mh):
        from ax25aprs.aprs_station import APRSmain
        class Core:             # like core/popt_core.py: get_MH is a property (STATISTIK>APRS-16)
            @property
            def get_MH(self):
                return mh
        st = APRSmain.__new__(APRSmain)
        st._port_handler = Core()
        return st

    def test_calls_mh(self):
        mh = mock.Mock(spec=['station_alarm_heard'])
        mh.station_alarm_heard.return_value = True
        st = self._station(mh)
        self.assertTrue(st._station_alarm('MD1ABC', 'ARF', 1, T0, 160.0, True))
        mh.station_alarm_heard.assert_called_once_with('MD1ABC', 'aprs_rf', port_id=1, ts=T0, km=160.0, direct=True)
        st._station_alarm('MD1ABC', 'ARF', 1, T0, 0.0, False)
        self.assertIsNone(mh.station_alarm_heard.call_args[1]['km'])

    def test_never_for_is_and_old_mh(self):
        mh = mock.Mock(spec=['station_alarm_heard'])
        self.assertFalse(self._station(mh)._station_alarm('MD1ABC', 'AIS', None, T0, 10.0, True))
        mh.station_alarm_heard.assert_not_called()
        self.assertFalse(self._station(object())._station_alarm('MD1ABC', 'ARF', 1, T0, 10.0, True))


if __name__ == '__main__':
    unittest.main()
