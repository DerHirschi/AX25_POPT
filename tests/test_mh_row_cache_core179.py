""" KOORDINATION>CORE-179 (GUI-516): the UserDB cells of mh.list rows are kept per call USERDB_ROW_TTL_S """
import unittest
from types import SimpleNamespace

import ax25.ax25_util.mh_ui_port as mp


class FakeUserDB:
    def __init__(self):
        self.reads = 0
        self.loc = {'MD1AAA': 'JO31AB'}

    def _count(self):
        self.reads += 1

    def get_locator(self, call):
        self._count()
        return self.loc.get(call, '')

    def get_distance(self, call):
        self._count()
        return 12.5 if call in self.loc else -1

    def get_qth(self, call):
        self._count()
        return 'Ort' if call in self.loc else ''

    def get_location(self, call):
        self._count()
        return (50.5, 7.25, self.loc[call]) if call in self.loc else (0, 0, '')

    def get_typ(self, call):
        self._count()
        if call == 'MD9BAD':
            raise RuntimeError('odd entry')
        return 'NODE' if call in self.loc else ''


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestUserRows(unittest.TestCase):
    def setUp(self):
        self.db = FakeUserDB()
        self.core = SimpleNamespace(get_userDB=lambda: self.db)
        self.clock = Clock()
        self.rows = mp._UserRows(ttl=5.0, max_n=4, clock=self.clock)

    def test_fields_as_before(self):
        self.assertEqual(self.rows.fields(self.core, 'MD1AAA'),
                         {'locator': 'JO31AB', 'distance': 12.5, 'qth': 'Ort', 'lat': 50.5, 'lon': 7.25,
                          'typ': 'NODE'})
        self.assertEqual(self.rows.fields(self.core, 'MD2BBB'),
                         {'locator': '', 'distance': -1, 'qth': '', 'lat': None, 'lon': None, 'typ': ''})

    def test_kept_within_ttl(self):
        self.rows.fields(self.core, 'MD1AAA')
        self.rows.fields(self.core, 'MD1AAA')
        self.clock.now += 4.9
        self.rows.fields(self.core, 'MD1AAA')
        self.assertEqual(self.db.reads, 5)

    def test_change_shows_after_ttl(self):
        self.rows.fields(self.core, 'MD1AAA')
        self.db.loc['MD1AAA'] = 'JO40AA'
        self.assertEqual(self.rows.fields(self.core, 'MD1AAA')['locator'], 'JO31AB')
        self.clock.now += 5.0
        self.assertEqual(self.rows.fields(self.core, 'MD1AAA')['locator'], 'JO40AA')

    def test_fresh_reads_now(self):
        self.rows.fields(self.core, 'MD1AAA')
        self.db.loc['MD1AAA'] = 'JO40AA'
        self.assertEqual(self.rows.fields(self.core, 'MD1AAA', fresh=True)['locator'], 'JO40AA')
        self.assertEqual(self.rows.fields(self.core, 'MD1AAA')['locator'], 'JO40AA')

    def test_clock_backwards_reads_again(self):
        self.rows.fields(self.core, 'MD1AAA')
        self.clock.now -= 1.0
        self.rows.fields(self.core, 'MD1AAA')
        self.assertEqual(self.db.reads, 10)

    def test_new_userdb_starts_empty(self):
        self.rows.fields(self.core, 'MD1AAA')
        other = FakeUserDB()
        other.loc['MD1AAA'] = 'IO91WM'
        core2 = SimpleNamespace(get_userDB=lambda: other)
        self.assertEqual(self.rows.fields(core2, 'MD1AAA')['locator'], 'IO91WM')

    def test_bounded(self):
        for i in range(30):
            self.rows.fields(self.core, f'MD{i % 9}X{i:02d}')
            self.assertLessEqual(len(self.rows._rows), 4)

    def test_no_userdb_and_odd_entry(self):
        core = SimpleNamespace(get_userDB=lambda: None)
        self.assertEqual(self.rows.fields(core, 'MD1AAA')['distance'], -1)
        self.assertEqual(self.rows.fields(self.core, 'MD9BAD')['typ'], '')

    def test_userdb_getter_raises(self):
        def broken():
            raise RuntimeError('no db')
        self.assertEqual(self.rows.fields(SimpleNamespace(get_userDB=broken), 'MD1AAA')['locator'], '')


class TestRowUsesCache(unittest.TestCase):
    def setUp(self):
        self.db = FakeUserDB()
        self.core = SimpleNamespace(get_userDB=lambda: self.db, get_aprs_ais=lambda: None)
        self.mh = SimpleNamespace(is_dx_alarm_f_call=lambda call: False)
        self.ent = SimpleNamespace(own_call='MD1AAA', port_id=1, port='P1', pac_n=3, rej_n=0, route=[],
                                   first_seen=None, last_seen=None)
        mp.USER_ROWS.clear()
        self.addCleanup(mp.USER_ROWS.clear)

    def test_second_read_without_userdb(self):
        first = mp.row(self.core, self.mh, self.ent)
        reads = self.db.reads
        self.assertEqual(mp.row(self.core, self.mh, self.ent), first)
        self.assertEqual(self.db.reads, reads)
        self.assertEqual(first['locator'], 'JO31AB')

    def test_row_fresh(self):
        mp.row(self.core, self.mh, self.ent)
        self.db.loc['MD1AAA'] = 'JO40AA'
        self.assertEqual(mp.row(self.core, self.mh, self.ent, fresh=True)['locator'], 'JO40AA')


if __name__ == '__main__':
    unittest.main()
