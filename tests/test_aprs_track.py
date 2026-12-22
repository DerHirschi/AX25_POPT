"""
    APRS>WEB-3: tracks for the web map (ax25aprs/aprs_track.py, aprs_map.aprs_map_tracks).
    Bounded: points per station, age, stations in total. Received data only. Calls MD<n>xxx.
"""
import unittest
from datetime import datetime

from ax25aprs.aprs_map import TRACK_IDS_MAX, aprs_map_track, aprs_map_tracks
from ax25aprs.aprs_track import TrackStore, track_limits, track_limits_from_text
from tests.aprs_fakes import CfgStore, ais_cfg, aprs_cfg_patch, make_aprs_main


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class TestTrackStore(unittest.TestCase):
    def test_points_age_and_same_position(self):
        clock = Clock()
        store = TrackStore(points=3, age_s=600, max_ids=10, clock=clock)
        for i in range(5):
            store.add('MD1ABC', clock.t + i * 60, 50.0 + i * 0.01, 8.0)
        track = store.track('MD1ABC', now=clock.t + 240)
        self.assertEqual([round(p[1], 2) for p in track], [50.02, 50.03, 50.04])      # only 3 points
        store.add('MD1ABC', clock.t + 300, 50.04, 8.0)                               # same place
        self.assertEqual(len(store.track('MD1ABC', now=clock.t + 300)), 3)
        self.assertEqual(store.track('MD1ABC', now=clock.t + 300)[-1][0], clock.t + 300)  # time moved on
        self.assertEqual(len(store.track('MD1ABC', now=clock.t + 300 + 500)), 1)      # older than 600 s hidden
        self.assertEqual(store.track('MD1ABC', max_age_s=60, now=clock.t + 300)[0][0], clock.t + 300)
        self.assertEqual(store.purge(now=clock.t + 2000), 3)
        self.assertEqual(len(store), 0)

    def test_max_ids_and_invalid(self):
        store = TrackStore(points=5, age_s=600, max_ids=3, clock=Clock())
        for n in range(5):
            store.add(f'MD2B{n}', 1_000_000, 50.0, 8.0 + n)
        self.assertEqual(len(store), 3)
        self.assertEqual(store.track('MD2B0'), [])                       # longest unheard went first
        store.add('MD3C', 1_000_000, 0.0, 0.0)                           # no position
        store.add('MD3C', 1_000_000, 95.0, 8.0)                          # out of range
        store.add('', 1_000_000, 50.0, 8.0)
        self.assertEqual(store.track('MD3C'), [])

    def test_limits_and_off(self):
        self.assertEqual(track_limits({}), (20, 7200, 5000))
        self.assertEqual(track_limits({'aprs_track_points': 9999, 'aprs_track_age_min': 1, 'aprs_track_max': 'x'}),
                         (500, 300, 5000))
        values, bad = track_limits_from_text('0', '60', '99')
        self.assertEqual(values, {'aprs_track_points': 0, 'aprs_track_age_min': 60, 'aprs_track_max': 100})
        self.assertEqual(bad, [])
        store = TrackStore(points=5, age_s=600, max_ids=10, clock=Clock())
        store.add('MD1ABC', 1_000_000, 50.0, 8.0)
        store.set_limits((0, 600, 10))                                   # 0 points = off, memory freed
        self.assertFalse(store.enabled)
        self.assertEqual(len(store), 0)
        store.add('MD1ABC', 1_000_000, 50.0, 8.0)
        self.assertEqual(len(store), 0)


class TestMapTracks(unittest.TestCase):
    def test_query(self):
        clock = Clock()
        main = type('M', (), {})()
        main.tracks = TrackStore(points=5, age_s=7200, max_ids=10, clock=clock)
        main.tracks.add('MD1ABC', clock.t - 100, 50.0, 8.0)
        main.tracks.add('MD1ABC', clock.t - 50, 50.1, 8.1)
        res = aprs_map_tracks(main, ['MD1ABC', 'MD9NIX'], now=clock.t)
        self.assertEqual(res, {'enabled': True, 'tracks': {'MD1ABC': [[int(clock.t - 100), 50.0, 8.0],
                                                                       [int(clock.t - 50), 50.1, 8.1]]}})
        self.assertEqual(aprs_map_tracks(main, 'MD1ABC', max_age_s=60, now=clock.t)['tracks']['MD1ABC'],
                         [[int(clock.t - 50), 50.1, 8.1]])                # max_age_s at least 60
        self.assertEqual(aprs_map_tracks(None, ['MD1ABC']), {'enabled': False, 'tracks': {}})
        many = [f'MD{n}' for n in range(TRACK_IDS_MAX + 50)]
        self.assertEqual(aprs_map_tracks(main, many, now=clock.t)['tracks'], {})

    def test_single_track(self):
        clock = Clock()
        main = type('M', (), {})()
        main.tracks = TrackStore(points=300, age_s=86400, max_ids=10, clock=clock)
        for i in range(250):
            main.tracks.add('MD1ABC', clock.t - 1000 + i, 50.0 + i * 0.001, 8.0)
        res = aprs_map_track(main, 'MD1ABC', now=clock.t)
        self.assertEqual((res['call'], len(res['points']), res['truncated']), ('MD1ABC', 200, True))
        self.assertEqual(res['points'][-1], (int(clock.t - 1000 + 249), 50.249, 8.0))      # newest kept
        self.assertLess(res['points'][0][0], res['points'][-1][0])                         # oldest first
        res = aprs_map_track(main, 'MD1ABC', max_points=999, now=clock.t)
        self.assertEqual(len(res['points']), 200)                                          # capped at 200
        res = aprs_map_track(main, 'MD1ABC', max_points=5, now=clock.t)
        self.assertEqual((len(res['points']), res['truncated']), (5, True))
        self.assertEqual(aprs_map_track(main, 'MD9NIX', now=clock.t),
                         {'call': 'MD9NIX', 'points': [], 'truncated': False})
        self.assertEqual(aprs_map_track(None, 'MD1ABC')['points'], [])


class TestStationWiring(unittest.TestCase):
    def test_rx_builds_track(self):
        with aprs_cfg_patch(CfgStore(ais=ais_cfg(aprs_track_points=4))):
            aprs, handler = make_aprs_main()
            for i in range(6):
                aprs._aprs_process_rx({'from': 'MD1ABC', 'to': 'APRS', 'format': 'uncompressed',
                                       'latitude': 50.0 + i * 0.01, 'longitude': 8.0, 'path': [],
                                       'raw': 'MD1ABC>APRS:!', 'port_id': '0', 'rx_time': datetime.now()})
            aprs._aprs_process_rx({'from': 'MD2BBB', 'to': 'APRS', 'format': 'object', 'object_name': 'MD2OBJ',
                                   'latitude': 51.0, 'longitude': 9.0, 'path': [], 'raw': 'MD2BBB>APRS:;',
                                   'port_id': '0', 'rx_time': datetime.now(), 'alive': True})
            res = aprs.map_tracks(['MD1ABC', 'MD2OBJ', 'MD2BBB'])
            self.assertEqual(len(res['tracks']['MD1ABC']), 4)
            self.assertIn('MD2OBJ', res['tracks'])                       # objects by their name
            self.assertNotIn('MD2BBB', res['tracks'])
            self.assertEqual([p.sent for p in handler.ports.values()], [[]])     # nothing sent
            self.assertEqual(len(aprs.map_track('MD1ABC')['points']), 4)
            aprs.set_track_limits((0, 7200, 5000))
            self.assertEqual(aprs.map_tracks(['MD1ABC']), {'enabled': False, 'tracks': {}})


if __name__ == '__main__':
    unittest.main()
