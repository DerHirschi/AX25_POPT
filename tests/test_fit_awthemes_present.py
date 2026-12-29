"""
KOORDINATION>GUI-2-101 (user 28.12.): the fit tests run in awdark and awlight too, where the test host has the
awthemes folder (POPT_FUNK_AWTHEMES_DIR, tests/fit_themes.py). Without it: skipped with the reason - never a
silent gap. With it: both themes load at run time and switch.
"""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import fit_themes
from tests.display_ok import display_ok


class TestThemeList(unittest.TestCase):
    def test_without_the_variable_only_built_in(self):
        with mock.patch.dict(os.environ, {fit_themes.ENV: ''}):
            self.assertEqual(fit_themes.awthemes_dir(), '')
            self.assertIn('not set', fit_themes.missing_reason())

    def test_a_name_without_a_folder(self):
        with mock.patch.dict(os.environ, {fit_themes.ENV: 'no-such-awthemes-folder'}):
            self.assertEqual(fit_themes.awthemes_dir(), '')
            self.assertIn('no awthemes folder', fit_themes.missing_reason())

    def test_each_theme_wraps_once_and_keeps_the_name(self):
        @fit_themes.each_theme
        class T(unittest.TestCase):
            def test_fits(self):
                pass

            def test_saves(self):
                pass
        fit_themes.each_theme(T)
        self.assertTrue(T.test_fits._each_theme)
        self.assertEqual(T.test_fits.__name__, 'test_fits')
        self.assertFalse(hasattr(T.test_saves, '_each_theme'))     # not measuring: once, as before


@unittest.skipIf(fit_themes.missing_reason(), fit_themes.missing_reason())
@unittest.skipIf(fit_themes.win_limited(), fit_themes.win_limited())
class TestAwthemesLoad(unittest.TestCase):
    def test_awdark_and_awlight_load_and_switch(self):
        if not display_ok():
            self.skipTest('no display (use xvfb-run)')
        root = tk.Tk()
        try:
            root.withdraw()
            style = ttk.Style(root)
            themes = fit_themes.ready(style)
            for theme in fit_themes.AWTHEMES:
                with self.subTest(theme=theme):
                    self.assertIn(theme, themes)
                    style.theme_use(theme)
                    self.assertEqual(style.theme_use(), theme)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
