"""
B3 (audit N8/10, R82): a new beacon of the settings window is kept to >= 10 min and <= 2 hops (WIDE2-2), a
stored one is never changed, only warned. Calls MD<n>xxx; nothing is sent.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from unittest import mock

import test_aprs_r69_port0 as r69     # module, not class: its tests stay there

from ax25aprs.aprs_beacon_limits import beacon_problems, enforce_new_beacon


def cfg(rep=30, via='', wide=0, on=True):
    return {'be_from': 'MD1ABC', 'be_via': via, 'be_wide': wide, 'be_enabled': on,
            'be_scheduler_cfg': {'repeat_min': rep}}


class Problems(unittest.TestCase):
    def test_inside(self):
        for c in (cfg(10, '', 2), cfg(30, 'WIDE1-1', 1), cfg(0, '', 0), cfg(60, 'MD2DIG', 1)):
            with self.subTest(c=c):
                self.assertEqual(beacon_problems(c), [])

    def test_outside(self):
        self.assertEqual(beacon_problems(cfg(5, '', 2)), [('interval', 5)])
        self.assertEqual(beacon_problems(cfg(30, '', 3)), [('hops', 3)])
        self.assertEqual(beacon_problems(cfg(1, 'WIDE1-1', 7)), [('interval', 1), ('hops', 8)])


class Enforce(unittest.TestCase):
    def test_interval_and_wide(self):
        c = cfg(2, 'WIDE1-1', 7)
        self.assertEqual(enforce_new_beacon(c), [('interval', 2), ('wide', 7)])
        self.assertEqual((c['be_scheduler_cfg']['repeat_min'], c['be_wide'], c['be_enabled']), (10, 1, True))
        self.assertEqual(beacon_problems(c), [])

    def test_via_alone_too_wide_is_saved_off(self):
        c = cfg(30, 'WIDE3-3', 2)
        self.assertEqual(enforce_new_beacon(c), [('wide', 2), ('off', 3)])
        self.assertEqual((c['be_via'], c['be_wide'], c['be_enabled']), ('WIDE3-3', 0, False))

    def test_inside_unchanged(self):
        c = cfg(10, '', 2)
        self.assertEqual(enforce_new_beacon(c), [])
        self.assertEqual(c, cfg(10, '', 2))


class Window(unittest.TestCase):
    """ the real settings window: a stored wide beacon stays and warns, a new one is brought in (window set-up
    of test_aprs_r69_port0, without its tests) """
    setUp = r69.TestSettingsBeaconTab.setUp
    window = r69.TestSettingsBeaconTab.window
    saved_beacons = r69.TestSettingsBeaconTab.saved_beacons

    def save(self, win):
        with mock.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Beacon.showwarning', create=True) as warn:
            beacons = self.saved_beacons(win)
        return beacons, [c.args[1] for c in warn.call_args_list]

    @staticmethod
    def new_beacon(tab, call):
        tab._add_new_tab()
        tab._tabctl.select(len(tab._tabctl.tabs()) - 1)
        tab._tab_vars['NOCALL']['be_from_var'].set(call)
        tab._set_tab_key()
        tab._tab_vars[call]['be_wide_var'].set('7')
        tab._tab_vars[call]['be_enabled_var'].set(True)

    def test_renamed_stored_beacon_stays_stored(self):
        """ a stored beacon under a new call is no new beacon: unchanged, warned """
        self.store['aprs_ais']['aprs_beacons']['MD9OWN']['be_wide'] = 7
        win, tab = self.window()
        tab._tabctl.select(0)
        tab._tab_vars['MD9OWN']['be_from_var'].set('MD9OTH')
        tab._set_tab_key()
        beacons, warned = self.save(win)
        self.assertEqual(beacons['MD9OTH']['be_wide'], 7)
        self.assertEqual(len(warned), 1)

    def test_stored_beacon_unchanged_and_warned(self):
        old = self.store['aprs_ais']['aprs_beacons']['MD9OWN']
        old.update(be_wide=7, be_scheduler_cfg={'repeat_min': 2})
        win, _tab = self.window()
        beacons, warned = self.save(win)
        self.assertEqual((beacons['MD9OWN']['be_wide'], beacons['MD9OWN']['be_scheduler_cfg']['repeat_min'],
                          beacons['MD9OWN']['be_enabled']), (7, 2, True))
        self.assertEqual(len(warned), 1)
        self.assertIn('MD9OWN', warned[0])

    def test_stored_beacon_inside_no_warning(self):
        win, _tab = self.window()
        _beacons, warned = self.save(win)
        self.assertEqual(warned, [])

    def test_new_beacon_brought_in(self):
        win, tab = self.window()
        self.new_beacon(tab, 'MD2NEW')
        beacons, warned = self.save(win)
        self.assertEqual(beacons['MD2NEW']['be_wide'], 2)
        self.assertTrue(beacons['MD2NEW']['be_enabled'])
        self.assertEqual(beacons['MD9OWN']['be_wide'], 0)       # the stored one untouched
        self.assertEqual(len(warned), 1)
        self.assertIn('MD2NEW', warned[0])


if __name__ == '__main__':
    unittest.main()
