"""
    PRIO 66: read-only APRS map snapshot for the web map (ax25aprs/aprs_map.py). Tk-free, no network.
"""
import contextlib
import unittest
from collections import OrderedDict
from datetime import datetime
from unittest import mock

from ax25aprs import aprs_map
from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_node_tab import APRSnodeTab

NOW = 1_800_000_000.0


def _ent(call, age=60, pos=(50.1, 8.6), port='1', **extra):
    ent = {'node_id': call, 'rx_time': datetime.fromtimestamp(NOW - age), 'port_id': port,
           'path': ['MD1DIG*', 'WIDE2-1'], 'position': pos, 'symbol': ('/', '>'), 'comment': 'hello'}
    ent.update(extra)
    return ent


class TestHelpers(unittest.TestCase):
    def test_clean_comment(self):
        self.assertEqual(aprs_map.clean_comment('a\x00b\x1b[31mc\x7f\x85d'), 'ab[31mcd')
        self.assertEqual(len(aprs_map.clean_comment('x' * 500)), aprs_map.COMMENT_MAX)
        self.assertEqual(aprs_map.clean_comment(None), '')
        self.assertEqual(aprs_map.clean_comment(b'raw'), '')

    def test_symbol_icon(self):
        self.assertEqual(aprs_map.symbol_icon(('/', '>')), ('0-30.png', None))
        self.assertEqual(aprs_map.symbol_icon(('\\', '#')), ('1-03.png', None))
        self.assertEqual(aprs_map.symbol_icon(('S', '#')), ('1-03.png', 'S'))
        self.assertEqual(aprs_map.symbol_icon(('', '')), (None, None))
        self.assertEqual(aprs_map.symbol_icon(('x', '>')), (None, None))

    def test_bbox(self):
        self.assertTrue(aprs_map.in_bbox(50, 8, (49, 7, 51, 9)))
        self.assertFalse(aprs_map.in_bbox(50, 10, (49, 7, 51, 9)))
        self.assertFalse(aprs_map.in_bbox(52, 8, (49, 7, 51, 9)))
        # crosses the date line
        self.assertTrue(aprs_map.in_bbox(0, 179.5, (-10, 170, 10, -170)))
        self.assertTrue(aprs_map.in_bbox(0, -175, (-10, 170, 10, -170)))
        self.assertFalse(aprs_map.in_bbox(0, 0, (-10, 170, 10, -170)))


class TestBuildSnapshot(unittest.TestCase):
    def _snap(self, nodes, objects=(), **kw):
        return aprs_map.build_snapshot(list(nodes), list(objects), now=NOW, **kw)

    def test_fields_and_privacy(self):
        snap = self._snap([_ent('MD1ABC', comment='hi\x07 there', course=90, speed=12.5, altitude=100.0)])
        self.assertTrue(snap['enabled'])
        self.assertFalse(snap['truncated'])
        item = snap['items'][0]
        self.assertEqual(set(item), {'id', 'kind', 'lat', 'lon', 'sym', 'icon', 'overlay', 'last', 'via',
                                     'reporter', 'course', 'speed', 'alt', 'wx', 'comment'})
        self.assertEqual((item['id'], item['kind'], item['via']), ('MD1ABC', 'station', 'rf'))
        self.assertEqual((item['course'], item['speed'], item['alt']), (90.0, 12.5, 100.0))
        self.assertEqual(item['comment'], 'hi there')
        self.assertAlmostEqual(item['last'], NOW - 60)
        self.assertIsNone(item['reporter'])
        self.assertNotIn('MD1DIG', repr(snap))          # no paths

    def test_via_is_and_wx(self):
        weather = {'temperature': 3.5, 'wind_speed': 2.0, 'humidity': 80, 'pressure': float('nan')}
        snap = self._snap([_ent('MD2WX', port=APRS_INET_PORT_ID, weather=weather)])
        item = snap['items'][0]
        self.assertEqual((item['kind'], item['via']), ('wx', 'is'))
        self.assertEqual(item['wx'], {'temp': 3.5, 'wind': 2.0, 'gust': None, 'dir': None, 'rain_1h': None,
                                      'press': None, 'hum': 80.0})

    def test_wx_with_position_wind_not_course(self):
        # Browser check (KOORDINATION, APRS im Web): a weather report with position carries wind
        # direction/speed (mph) in the course/speed field; aprslib reads it as course and speed (km/h).
        import aprslib
        pack = aprslib.parse('MD3WX>APRS:@092345z5007.57N/01253.71E_220/005g010t050r000p000h55b10150')
        ent = _ent('MD3WX', weather=pack['weather'], symbol=('/', '_'), course=pack['course'],
                   speed=pack['speed'])
        item = self._snap([ent])['items'][0]
        self.assertEqual(item['kind'], 'wx')
        self.assertEqual((item['course'], item['speed']), (None, None))
        self.assertEqual(item['wx']['dir'], 220.0)
        self.assertAlmostEqual(item['wx']['wind'], 5 * 0.44704, places=2)      # 5 mph
        self.assertAlmostEqual(item['wx']['gust'], 10 * 0.44704, places=2)

    def test_wx_wind_fields_win_and_moving_station_keeps_course(self):
        weather = {'temperature': 3.5, 'wind_speed': 2.0, 'wind_direction': 90}
        item = self._snap([_ent('MD3WX', weather=weather, symbol=('/', '_'), course=180, speed=20.0)])['items'][0]
        self.assertEqual((item['wx']['dir'], item['wx']['wind']), (90.0, 2.0))
        self.assertEqual((item['course'], item['speed']), (None, None))
        car = self._snap([_ent('MD1CAR', weather=weather, symbol=('/', '>'), course=180, speed=20.0)])['items'][0]
        self.assertEqual((car['course'], car['speed']), (180.0, 20.0))     # not a WX symbol: a real course

    def test_filters_age_position_killed(self):
        nodes = [_ent('MD1OLD', age=3 * 3600), _ent('MD1NOP', pos=(0.0, 0.0)), _ent('MD1BAD', pos=(95, 8)),
                 _ent('MD1NEW', age=10)]
        objects = [_ent('OBJ1', reporter='MD1ABC'), _ent('OBJ2', alive=False, reporter='MD1ABC')]
        snap = self._snap(nodes, objects)
        self.assertEqual([i['id'] for i in snap['items']], ['MD1NEW', 'OBJ1'])
        obj = snap['items'][1]
        self.assertEqual((obj['kind'], obj['reporter']), ('object', 'MD1ABC'))

    def test_newest_first_limit_truncated(self):
        nodes = [_ent(f'MD{n}ABC', age=100 + n) for n in range(5)]
        snap = self._snap(nodes, limit=3)
        self.assertEqual([i['id'] for i in snap['items']], ['MD0ABC', 'MD1ABC', 'MD2ABC'])
        self.assertTrue(snap['truncated'])

    def test_bbox_and_bad_bbox(self):
        nodes = [_ent('MD1IN', pos=(50, 8)), _ent('MD1OUT', pos=(40, 8))]
        self.assertEqual([i['id'] for i in self._snap(nodes, bbox=(49, 7, 51, 9))['items']], ['MD1IN'])
        with self.assertRaises(ValueError):
            self._snap(nodes, bbox=(1, 2, 3))

    def test_max_age_clamped(self):
        nodes = [_ent('MD1ABC', age=30)]
        self.assertEqual(self._snap(nodes, max_age_s=1)['items'][0]['id'], 'MD1ABC')     # clamped to 60 s
        self.assertEqual(self._snap(nodes, max_age_s='x')['items'][0]['id'], 'MD1ABC')   # default


class TestEntryPoints(unittest.TestCase):
    def test_aprs_off(self):
        self.assertEqual(aprs_map.aprs_map_snapshot(None), aprs_map.empty_snapshot())
        self.assertFalse(aprs_map.aprs_map_snapshot(None)['enabled'])

    def test_with_main(self):
        main = mock.Mock(spec=['map_rows', 'ais_loc'])
        main.map_rows.return_value = ([_ent('MD1ABC')], [])
        main.ais_loc = ''
        snap = aprs_map.aprs_map_snapshot(main, now=NOW)
        self.assertIsNone(snap['own'])
        self.assertEqual(len(snap['items']), 1)

    def test_error_raises(self):
        main = mock.Mock(spec=['map_rows', 'ais_loc'])
        main.map_rows.side_effect = RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            aprs_map.aprs_map_snapshot(main)

    def test_node_tab_map_rows_copies_under_lock(self):
        tab = APRSnodeTab.__new__(APRSnodeTab)
        held = []

        class _Store:
            @contextlib.contextmanager
            def locked(self):
                held.append(True)
                yield {}

        tab._store = _Store()
        tab._node_tab = OrderedDict(MD1ABC=_ent('MD1ABC'))
        tab._object_tab = OrderedDict(OBJ1=_ent('OBJ1'))
        nodes, objects = tab.map_rows()
        self.assertEqual(held, [True])
        nodes[0]['comment'] = 'changed'
        self.assertEqual(tab._node_tab['MD1ABC']['comment'], 'hello')
        self.assertEqual(objects[0]['node_id'], 'OBJ1')


if __name__ == '__main__':
    unittest.main()
