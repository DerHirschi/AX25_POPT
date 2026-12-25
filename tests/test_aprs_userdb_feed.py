"""N161 (user decision 25.12. via coordination): the core writes positions of APRS stations (RF and APRS-IS)
into the User-DB always, not only while the monitor window is open - valid calls only, existing entries only,
objects/items left out, at most once per 10 min per call. Calls MD<n>xxx only."""
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25aprs import aprs_userdb_feed
from ax25aprs.aprs_userdb_feed import THROTTLE_S, UserDbPositionFeed


def pk(call='MD1AAA', **kw):
    out = {'from': call, 'format': 'uncompressed', 'latitude': 51.5, 'longitude': 7.5, 'locator': 'JO31MM',
           'distance': 12.5, 'port_id': 'I-NET'}
    out.update(kw)
    return out


class _Db:
    def __init__(self, calls=('MD1AAA', 'MD2WXA', 'MD3TEL')):
        self.entries = {c: SimpleNamespace(LOC='', Lat=0.0, Lon=0.0, Distance=-1, TYP='') for c in calls}
        self.asked = []

    def get_entry(self, call, add_new=True):
        self.asked.append((call, add_new))
        return self.entries.get(call)


class TestFeed(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.db = _Db()
        self.feed = UserDbPositionFeed(lambda: self.db, clock=lambda: self.now[0])

    def test_writes_position_and_distance(self):
        self.assertTrue(self.feed.offer(pk()))
        e = self.db.entries['MD1AAA']
        self.assertEqual((e.LOC, e.Lat, e.Lon, e.Distance), ('JO31MM', 51.5, 7.5, 12.5))
        self.assertEqual(self.db.asked, [('MD1AAA', False)])        # never a new entry

    def test_locator_from_coordinates(self):
        self.feed.offer(pk(locator=''))
        self.assertTrue(self.db.entries['MD1AAA'].LOC.startswith('JO31'))

    def test_throttled_per_call(self):
        self.assertTrue(self.feed.offer(pk()))
        self.now[0] += THROTTLE_S - 1
        self.assertFalse(self.feed.offer(pk(latitude=52.0)))
        self.assertEqual(self.db.entries['MD1AAA'].Lat, 51.5)
        self.assertTrue(self.feed.offer(pk('MD2WXA')))                # another call is not held back
        self.now[0] += 2
        self.assertTrue(self.feed.offer(pk(latitude=52.0)))
        self.assertEqual(self.db.entries['MD1AAA'].Lat, 52.0)

    def test_unknown_call_looked_up_once(self):
        self.assertFalse(self.feed.offer(pk('MD9NEW')))
        self.assertFalse(self.feed.offer(pk('MD9NEW')))
        self.assertEqual(self.db.asked, [('MD9NEW', False)])

    def test_left_out(self):
        for pack in (pk(format='object'), pk(format='item'), pk(latitude=None), pk(longitude='x'),
                     pk(latitude=91.0), pk(longitude=float('nan')), pk(call=''), pk(call='MD1AAA-99'),
                     pk(call='Ä1AAA'), None, 'x'):
            with self.subTest(pack=pack):
                self.assertFalse(self.feed.offer(pack))
        self.assertEqual(self.db.asked, [])

    def test_typ_only_when_empty(self):
        self.feed.offer(pk('MD2WXA', weather={'temperature': 5.0}))
        self.feed.offer(pk('MD3TEL', format='telemetry'))
        self.assertEqual((self.db.entries['MD2WXA'].TYP, self.db.entries['MD3TEL'].TYP),
                         ('APRS-WX', 'APRS-TELEMETRIE'))
        self.db.entries['MD1AAA'].TYP = 'BBS'
        self.feed.offer(pk(weather={'temperature': 5.0}))
        self.assertEqual(self.db.entries['MD1AAA'].TYP, 'BBS')

    def test_negative_distance_kept_out(self):
        self.feed.offer(pk(distance=-1))
        self.assertEqual(self.db.entries['MD1AAA'].Distance, -1)

    def test_no_db(self):
        feed = UserDbPositionFeed(lambda: None, clock=lambda: 0.0)
        self.assertFalse(feed.offer(pk()))

    def test_throttle_memory_bounded(self):
        with mock.patch.object(aprs_userdb_feed, 'CALLS_MAX', 4):
            for n in range(10):
                self.now[0] += 1
                self.feed.offer(pk('MD1A%02d' % n))
            self.assertLessEqual(len(self.feed._last), 4)


class TestStationRxPath(unittest.TestCase):
    """ APRSmain._aprs_process_rx offers every packet (RF and APRS-IS); a broken DB never stops the RX path """
    def _station(self, feed):
        from ax25aprs.aprs_station import APRSmain
        st = APRSmain.__new__(APRSmain)
        st.mon_stats = mock.Mock()
        st.ais_loc = ''
        st.ais_rx_buff = []
        st._inv_feed = mock.Mock()
        st._userdb_feed = feed
        st._get_loc = lambda pack: 'JO31MM'
        st._ui_publish = lambda *a, **kw: None
        st._aprs_node_tab = mock.Mock()
        return st

    def _run(self, st, pack):
        try:
            st._aprs_process_rx(aprs_pack=pack)
        except AttributeError:
            pass                        # later steps of the RX path need more of the station; the feed ran before

    def test_offered(self):
        feed = mock.Mock()
        self._run(self._station(feed), pk())
        feed.offer.assert_called_once()

    def test_broken_db_logged_not_raised(self):
        feed = mock.Mock()
        feed.offer.side_effect = RuntimeError('db gone')
        st = self._station(feed)
        with self.assertLogs('PoPT', 'WARNING'):
            self._run(st, pk())
        self.assertEqual(len(st.ais_rx_buff), 1)


if __name__ == '__main__':
    unittest.main()
