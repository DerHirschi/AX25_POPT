"""KOORDINATION>GUI-2-65 (live find V 2.127.69, dark theme): the list fields of the BBS routing tab were white on
white - _changed() set background='white' on every key. Now the theme's colours are kept (gui/gui_classes/
text_colors.py): text, cursor and greyed fields readable in light and dark. Dark as awthemes does it: Text colours
from the option database. Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from cfg.default_config import getNew_BBS_cfg
from gui.gui_classes import text_colors as tc
from tests.test_bbs_settings_bs3 import _partner, _tk_root

DARK = {'*Text.background': '#33393b', '*Text.foreground': '#ffffff', '*Text.insertBackground': '#ffffff',
        '*Text.selectBackground': '#215d9c'}


def far(widget, a, b, at_least=96) -> bool:
    ra, rb = tc._rgb(widget, a), tc._rgb(widget, b)
    return sum(abs(x - y) for x, y in zip(ra, rb)) >= at_least


class _Theme(unittest.TestCase):
    DARK = False

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        if self.DARK:
            for key, value in DARK.items():
                self.root.option_add(key, value)
            ttk.Style(self.root).configure('TFrame', background='#33393b')
            ttk.Style(self.root).configure('TLabel', foreground='#ffffff', background='#33393b')


class _Routing(_Theme):
    def setUp(self):
        super().setUp()
        cfg = self.cfg = dict(getNew_BBS_cfg(), user='MD1BBS', fwd_bbs_cfg={
            'MD2BBS': _partner('MD2BBS', pn_fwd_h_out=['#HH']),
            'MD4BBS': _partner('MD4BBS', pn_fwd=False),             # PN lists greyed
        })
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root), SimpleNamespace(style=None,
                                                                               get_root_pms_cfg=lambda: cfg))
        self.tab.pack()
        self.addCleanup(self.tab.destroy_win)

    def check_readable(self):
        texts = self.tab._texts
        for field, text in texts.items():
            bg, fg = text.cget('background'), text.cget('foreground')
            self.assertTrue(far(text, bg, fg), f'{field}: text {fg} on {bg}')
            self.assertTrue(far(text, bg, text.cget('insertbackground')), f'{field}: cursor invisible')
        return texts

    def test_typing_keeps_text_and_cursor_visible(self):
        text = self.tab._texts['pn_fwd_h_out']
        text.insert('end', '\nD')
        self.tab._changed()
        self.check_readable()
        self.assertEqual(str(text.cget('state')), 'normal')

    def test_greyed_fields_readable_and_different(self):
        self.tab._select('MD4BBS')
        texts = self.check_readable()
        states = {f: str(t.cget('state')) for f, t in texts.items()}
        off = [f for f, s in states.items() if s == 'disabled']
        on = [f for f, s in states.items() if s == 'normal']
        self.assertTrue(off and on, states)
        self.assertNotEqual(texts[off[0]].cget('background'), texts[on[0]].cget('background'))

    def test_hint_readable(self):
        bg = ttk.Style(self.root).lookup('TFrame', 'background')
        self.assertTrue(far(self.root, tc.hint_fg(self.root), bg, 120))


class TestRoutingLight(_Routing):
    DARK = False


class TestRoutingDark(_Routing):
    DARK = True

    def test_theme_ground_kept(self):
        self.tab._changed()
        text = self.tab._texts['pn_fwd_h_out']
        self.assertEqual(tc._rgb(text, text.cget('background')), tc._rgb(text, DARK['*Text.background']))


def _load_theme(root, name) -> bool:
    """ the theme as guiMain loads it (awthemes from STYLES_AWTHEMES_PATH); False if it is not there """
    import os
    from cfg.constant import STYLES_AWTHEMES_PATH
    style = ttk.Style(root)
    if name == 'default':
        style.theme_use(name)
        return True
    # data/ is not copied to the test machines: a test copy may carry it in tests/ (never versioned)
    # TESTWACHE-174: first the awthemes folder of POPT_FUNK_AWTHEMES_DIR (fit_themes), as on every test host
    path = next((p for p in (__import__('fit_themes').awthemes_dir(), STYLES_AWTHEMES_PATH,
                             os.path.join('tests', '_awthemes-10.4.0')) if p and os.path.isdir(p)), '')
    if not path:
        return False
    try:
        style.tk.call('lappend', 'auto_path', path)
        style.tk.call('package', 'require', 'awthemes')
        style.tk.call('package', 'require', name)
        style.theme_use(name)
    except tk.TclError:
        return False
    return True


class _RealTheme(_Routing):
    """ with the real theme (KOORDINATION: the user runs awdark; awthemes sets *Text colours by option add) """
    THEME = 'default'

    def setUp(self):
        root = _tk_root()
        if not _load_theme(root, self.THEME):
            root.destroy()
            self.skipTest(f'{self.THEME}: awthemes not in data/')
        root.destroy()
        super().setUp()
        _load_theme(self.root, self.THEME)
        self.tab.destroy_win()
        self.tab.destroy()
        from gui.bbs_gui.bbs_settings.guiBBS_Routing_Settings import BBSRoutingSettings
        self.tab = BBSRoutingSettings(ttk.Notebook(self.root), SimpleNamespace(
            style=None, get_root_pms_cfg=lambda: self.cfg))
        self.tab.pack()


class TestRealDefault(_RealTheme):
    THEME = 'default'


class TestRealAwdark(_RealTheme):
    THEME = 'awdark'

    def test_awdark_text_is_light_on_dark(self):
        text = self.tab._texts['pn_fwd_h_out']
        self.tab._changed()
        bg = sum(tc._rgb(text, text.cget('background')))
        self.assertLess(bg, 3 * 128, text.cget('background'))          # the dark ground of awdark stays


class TestHelper(_Theme):
    DARK = True

    def test_cursor_made_visible(self):
        text = tk.Text(self.root, insertbackground='#33393b')         # cursor = ground: invisible
        tc.keep_theme(text)
        self.assertEqual(text.cget('insertbackground'), '#ffffff')

    def test_enable_disable_round_trip(self):
        text = tk.Text(self.root)
        tc.keep_theme(text)
        tc.set_enabled(text, False)
        self.assertEqual(str(text.cget('state')), 'disabled')
        self.assertNotEqual(text.cget('background'), '#33393b')
        tc.set_enabled(text, True)
        self.assertEqual((str(text.cget('state')), text.cget('background')), ('normal', '#33393b'))

    def test_mix(self):
        self.assertEqual(tc.mix(self.root, '#000000', '#ffffff', 0.5), '#808080')
        self.assertEqual(tc.mix(self.root, 'nocolour', '#ffffff', 0.5), 'nocolour')


if __name__ == '__main__':
    unittest.main()
