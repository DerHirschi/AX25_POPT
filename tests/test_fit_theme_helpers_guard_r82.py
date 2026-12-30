"""
KOORDINATION>TESTWACHE-174 (R82): a fit helper that looks for the awthemes in data/ (STYLES_AWTHEMES_PATH) finds
none on the test hosts and measures 4 instead of 6 themes without a word (test_gui_side_pages._themes did, for
msgcenter, routing_check, prp_side, side_kanal_mon, side_mon_tabs). Guard:
- no test file loads the awthemes itself ('package require' of awthemes/awdark/awlight, STYLES_AWTHEMES_PATH) unless
  it goes through fit_themes (ready / awthemes_dir) - one place that finds them on every host;
- no test file loops over the built-in themes only ('default', 'clam', 'alt', 'classic' written out, or THEMES
  filtered by style.theme_names() before fit_themes.ready loaded the awthemes): fit_themes.ready(style) gives all;
- with POPT_FUNK_AWTHEMES_DIR set, the theme list of the fit rule is all 6 and every shared helper returns all
  of them - red, not a skip, when the awthemes are missing there.
"""
import os
import re
import tkinter as tk
import unittest
from tkinter import ttk

import fit_themes

HERE = os.path.dirname(os.path.abspath(__file__))
LOADS = re.compile(r"STYLES_AWTHEMES_PATH|'package',\s*'require',\s*'aw(?:themes|dark|light)'")
VIA = re.compile(r"fit_themes")
BUILT_IN_ONLY = re.compile(r"\('default', 'clam', 'alt', 'classic'\)|if t in [\w.]+\.theme_names\(\)")
# a deliberate subset, not a fit loop: file -> reason
SUBSET = {'test_gui_r65_fit_f3.py': "('default', 'classic'): the wrap of the bar in two themes of other padding"}


def loaders() -> dict:
    """ {test file: loads the awthemes through fit_themes} for every file that loads them """
    out = {}
    for name in sorted(os.listdir(HERE)):
        if not name.endswith('.py') or name in ('fit_themes.py', os.path.basename(__file__)):
            continue
        with open(os.path.join(HERE, name), encoding='utf-8') as fh:
            text = fh.read()
        if LOADS.search(text):
            out[name] = bool(VIA.search(text))
    return out


class TestNoOwnAwthemesLookup(unittest.TestCase):
    def test_every_loader_goes_through_fit_themes(self):
        alone = sorted(n for n, via in loaders().items() if not via)
        self.assertEqual([], alone, 'loads the awthemes itself (data/ is not on the test hosts): use '
                                    'fit_themes.ready(style) / fit_themes.awthemes_dir()')

    def test_no_built_in_only_theme_loop(self):
        found = []
        for name in sorted(os.listdir(HERE)):
            if not name.endswith('.py') or name in ('fit_themes.py', os.path.basename(__file__)):
                continue
            with open(os.path.join(HERE, name), encoding='utf-8') as fh:
                for no, line in enumerate(fh, 1):
                    if BUILT_IN_ONLY.search(line) and not line.lstrip().startswith('#'):
                        found.append(f'{name}:{no}')
        self.assertEqual([], found, 'a theme loop over the built-in themes only (awdark/awlight left out without a '
                                    'word): use fit_themes.ready(style)')
        self.assertEqual(['test_gui_r65_fit_f3.py'], sorted(SUBSET))      # the subsets only shrink

    def test_counter_sample(self):
        self.assertTrue(LOADS.search("root.tk.call('package', 'require', 'awdark')"))
        self.assertTrue(LOADS.search("from cfg.constant import STYLES_AWTHEMES_PATH"))
        self.assertFalse(LOADS.search("style.theme_use('awdark')"))
        self.assertTrue(BUILT_IN_ONLY.search("for theme in ('default', 'clam', 'alt', 'classic'):"))
        self.assertTrue(BUILT_IN_ONLY.search("[t for t in THEMES if t in style.theme_names()]"))
        self.assertFalse(BUILT_IN_ONLY.search("for theme in fit_themes.ready(style):"))


@unittest.skipUnless(os.environ.get(fit_themes.ENV, '').strip(),
                     f'{fit_themes.ENV} not set: this host does not test awdark/awlight')
@unittest.skipIf(fit_themes.win_limited(), fit_themes.win_limited())
class TestSixThemesWhereSet(unittest.TestCase):
    """ the variable is set: a missing awthemes folder is an error here, not a skip """
    def test_theme_list_has_six(self):
        self.assertEqual('', fit_themes.missing_reason())
        self.assertEqual(6, len(fit_themes.THEMES), fit_themes.THEMES)

    def test_shared_helpers_return_six(self):
        if not os.environ.get('DISPLAY'):
            self.skipTest('no display (use xvfb-run)')
        root = tk.Tk()
        try:
            root.withdraw()
            from test_gui_side_pages import _themes as side
            from test_gui_icon_bar_slim import _themes as icon
            from test_ft_pacsat_gui import aw_themes
            for name, got in (('test_gui_side_pages._themes', side(root)),
                              ('test_gui_icon_bar_slim._themes', icon(root)),
                              ('fit_themes.ready', fit_themes.ready(ttk.Style(root)))):
                with self.subTest(helper=name):
                    self.assertEqual(sorted(fit_themes.THEMES), sorted(got))
            self.assertEqual(sorted(fit_themes.AWTHEMES), sorted(aw_themes(ttk.Style(root))))
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
