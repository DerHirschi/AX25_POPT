"""Gap audit r53 (KOORDINATION>GUI-2-66 point 6): aprs_ais.aprs_track_points / _age_min / _max. The way existed
already (APRS settings, tab 'Monitor', APRS>WEB-3); r53 adds a help text per field and the 8 missing
languages. Tests: tab round trip into the window's aprs_ais copy and back, read by the reader
(ax25aprs/aprs_track.track_limits), limits clamped, unchanged writes nothing, texts in 11 languages.
The save path aprs.settings_save: tests/test_aprs_s2_settings.py; fit: tests/test_gui_bbs_aprs_nav.py."""
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from types import SimpleNamespace

from ax25aprs.aprs_track import AGE_MIN_RANGE, POINTS_RANGE, TRACK_KEYS, TRACK_MAX_RANGE, track_limits
from fnc.str_fnc import get_strTab

KEYS = ('aprs_set_tracks', 'aprs_set_tracks_points', 'aprs_set_tracks_age', 'aprs_set_tracks_max',
        'aprs_set_tracks_note', 'aprs_set_tracks_points_tip', 'aprs_set_tracks_age_tip', 'aprs_set_tracks_max_tip')


class TextsTest(unittest.TestCase):
    def test_eleven_languages(self):
        for key in KEYS:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            if key.endswith('_tip') or key == 'aprs_set_tracks_note':
                self.assertEqual(len(set(texts)), 11, key)                  # no English stand-in left
        for key in KEYS[5:]:
            for lang in range(11):
                self.assertEqual(get_strTab(key, lang).count('{}'), 2, (key, lang))


class TabTest(unittest.TestCase):
    def setUp(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Monitor import APRSmonitorSettings
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.cfg = {}
        ais = SimpleNamespace(telemetry=None, set_node_limit=lambda _v: None)
        self.win = SimpleNamespace(get_aprs_cfg=lambda: self.cfg,
                                   popt_main_gui=SimpleNamespace(get_AIS_mainGUI=lambda: ais))
        self.make = lambda: APRSmonitorSettings(self.root, self.win)

    def test_round_trip(self):
        tab = self.make()
        self.assertEqual([v.get() for v in tab.track_vars], ['20', '120', '5000'])
        self.assertFalse(tab.save_config())
        self.assertEqual(self.cfg, {})                                       # unchanged: nothing written
        for var, value in zip(tab.track_vars, ('50', '30', '800')):
            var.set(value)
        self.assertFalse(tab.save_config())                                  # never a reinit
        self.assertEqual({k: self.cfg[k] for k in TRACK_KEYS},
                         {'aprs_track_points': 50, 'aprs_track_age_min': 30, 'aprs_track_max': 800})
        self.assertEqual(track_limits(self.cfg), (50, 1800, 800))            # the reader takes it
        tab.destroy()
        again = self.make()                                                   # and back into the tab
        self.assertEqual([v.get() for v in again.track_vars], ['50', '30', '800'])

    def test_limits_clamped(self):
        tab = self.make()
        for var, value in zip(tab.track_vars, (str(POINTS_RANGE[1] + 1), str(AGE_MIN_RANGE[0] - 1),
                                               str(TRACK_MAX_RANGE[1] + 1))):
            var.set(value)
        tab.save_config()
        self.assertEqual([self.cfg[k] for k in TRACK_KEYS], [POINTS_RANGE[1], AGE_MIN_RANGE[0], TRACK_MAX_RANGE[1]])
        self.assertEqual([v.get() for v in tab.track_vars],
                         [str(POINTS_RANGE[1]), str(AGE_MIN_RANGE[0]), str(TRACK_MAX_RANGE[1])])
        tab.track_vars[0].set('x')                                           # bad text: default, shown
        tab.save_config()
        self.assertEqual((self.cfg['aprs_track_points'], tab.track_vars[0].get()), (20, '20'))


if __name__ == '__main__':
    unittest.main()
