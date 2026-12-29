"""
POPT_FUNK_FIT_PART='i.n' (fit_parts.env_part, R82, TESTWACHE-166/171: long fit modules in blocks of <= 5 min on the
slow test hosts): the n parts together check exactly the languages and themes of one run - no gap, no overlap;
inside fit_themes.each_theme the themes are sliced and the languages stay whole; a bad value is an error.
Tk-free (the theme loop with a stand-in style).
"""
import os
import unittest
from unittest import mock

import fit_parts
import fit_themes
import settings_fit_base

ENV = fit_parts.ENV


class _Style:
    def __init__(self):
        self.now = 'default'

    def theme_use(self, name=None):
        if name is None:
            return self.now
        self.now = name


class TestFitPartEnv(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(ENV, None)

    def test_without_the_switch_everything(self):
        self.assertIsNone(fit_parts.env_part())
        self.assertEqual(11, len(settings_fit_base.all_langs()))

    def test_parts_cover_the_languages_once(self):
        full = settings_fit_base.all_langs()
        for count in (1, 2, 3, 4, 11, 12):
            seen = []
            for index in range(1, count + 1):
                os.environ[ENV] = f'{index}.{count}'
                seen.extend(settings_fit_base.all_langs())
            with self.subTest(count=count):
                self.assertEqual(sorted(full), sorted(seen))          # every language exactly once
        os.environ[ENV] = '2.4'
        self.assertLess(len(settings_fit_base.all_langs()), 11)       # counter check: the switch slices

    def _themes_run(self, themes, value):
        """ the themes one decorated fit method runs, and the languages it sees inside """
        if value:
            os.environ[ENV] = value
        else:
            os.environ.pop(ENV, None)
        ran, langs = [], []
        style = _Style()

        class Case(unittest.TestCase):
            def test_x_fit(self):
                ran.append(style.theme_use())
                langs.append(settings_fit_base.all_langs())
        Case = fit_themes.each_theme(Case)
        with mock.patch.object(fit_themes, '_style', return_value=style), \
                mock.patch.object(fit_themes, 'ready', return_value=themes):
            result = unittest.TestResult()
            Case('test_x_fit').run(result)
        self.assertEqual([], result.errors + result.failures)
        self.assertEqual('default', style.now)          # set back
        return ran, langs

    def test_parts_cover_the_themes_once_and_keep_the_languages(self):
        themes = ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight')
        self.assertEqual(list(themes), self._themes_run(themes, '')[0])
        for count in (2, 3, 4, 6, 7):
            seen = []
            for index in range(1, count + 1):
                ran, langs = self._themes_run(themes, f'{index}.{count}')
                seen.extend(ran)
                for inner in langs:
                    self.assertEqual(11, len(inner), 'a theme slice keeps every language')
            with self.subTest(count=count):
                self.assertEqual(sorted(themes), sorted(seen))
        self.assertFalse(fit_parts._THEMES_SPLIT)
        os.environ[ENV] = '1.2'
        self.assertLess(len(settings_fit_base.all_langs()), 11)      # outside each_theme the languages again

    def test_bad_values(self):
        for value in ('0.3', '4.3', '2', 'a.b', '2/4', '-1.2'):
            os.environ[ENV] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                fit_parts.env_part()


if __name__ == '__main__':
    unittest.main()
