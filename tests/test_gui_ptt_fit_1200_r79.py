"""KOORDINATION>DIREWOLF-44 (after DIREWOLF-43, 849c7a26f): the AX.25 page of a port in the real settings window at
the factory size 1200x660, +10 % fonts, every language - with the widest PTT / DCD state: DCD source GPIO (its pin
values shown) and a PTT input pin set (active low and debounce shown). test_gui_settings_ftext_hint_r51 checks
the page without a pin. Measured on vps: FR 29 px, then PT 15 px too wide with the debounce label beside its
entry; the PTT block has four rows now, the label over the entry. Fake config (RFC 5737, ports
from 10093), no hardware. Needs a display (xvfb).
GUI-2-152 A1 (fit list R81): every theme (built-in + awthemes on the test hosts, tests/fit_themes) - classic was
36 px, clam 10, awdark/awlight 6 px too high, the module saw only the default theme.
GUI-2-169 (R82): the full fit of the same page - 11 languages x 6 themes, fonts 1.0 / +10 %, 1280x720 and 1536x810;
the tightest rest (tests/fit_rest) goes to the log (FIT-REST)."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from tkinter import ttk
from unittest.mock import patch

import gui.settings.port_settings.device_model  # noqa: F401  (patched in the nav window)
import test_gui_settings_nav as nav
import fit_themes
from settings_fit_base import all_langs
from test_bbs_settings_bs3 import wider_fonts

SIZE = (1200, 660)


class TestPttPinAt1200(nav._Window):

    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        POPT_CFG._config['port_cfgs'][1].update(parm_dcd_source='gpio', parm_dcd_gpio_pin=27,
                                                 parm_tx_confirm='gpio', parm_ptt_gpio_pin=22)

    def test_ax25_page_with_ptt_pin_no_cut(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        rows, seen = [], 0
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        themes = fit_themes.ready(style)
        self.addCleanup(style.theme_use, theme0)
        with wider_fonts(self.root):
            for theme, lang in ((t, lang) for t in themes for lang in all_langs()):
                style.theme_use(theme)
                with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    win = self.window(lang, SIZE)
                    win._tabControl.select('port')
                    for _ in range(3):
                        win.update()
                    for path in guiCL_fit.each_tab(win._tabControl.page('port')):
                        if not str(path[0]).startswith('1 ') or len(path) < 2:
                            continue
                        for _ in range(2):
                            win.update()
                        tab = win.page('port')._tab_list[1]
                        if path[-1] == tab._get('pset_grp_ax25'):
                            seen += 1
                            self.assertEqual({w.winfo_ismapped() for w in tab._ptt_more}, {1},
                                             'the PTT values are shown')
                        rows += [(theme, lang, path, r) for r in guiCL_fit.overflow(win)]
                    win.destroy()
        self.assertEqual(seen, len(all_langs()) * len(themes), 'the AX.25 page of port 1, every language and theme')
        self.assertEqual(rows, [])


def page_rest(tab) -> tuple:
    """ (px wide, px high) the AX.25 page has beyond what it asks for - the page in the port's inner tab row (the
        settings window itself shrinks its pages, its own rest says nothing about the page) """
    from tkinter import ttk as _ttk
    page = tab._ptt_more[0]
    while page.master is not None and not isinstance(page.master, _ttk.Notebook):
        page = page.master
    page.update_idletasks()
    return page.winfo_width() - page.winfo_reqwidth(), page.winfo_height() - page.winfo_reqheight()


class TestPttPinFullFit(TestPttPinAt1200):
    SIZES = ((1280, 720), (1536, 810))

    def test_ax25_page_with_ptt_pin_no_cut(self):
        """ the page of the 1200 test, full fit: both factors, both sizes (KOORDINATION>GUI-2-169) """
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        from fit_rest import Tracker
        track = Tracker('Port > AX.25 page with PTT pin (rest of the page)')
        rows, seen = [], 0
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        themes = fit_themes.ready(style)
        self.addCleanup(style.theme_use, theme0)
        for factor in (1.0, 1.1):
            with wider_fonts(self.root, factor):
                for theme, lang, size in ((t, n, z) for t in themes for n in all_langs() for z in self.SIZES):
                    style.theme_use(theme)
                    with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.window(lang, size)
                        win._tabControl.select('port')
                        for _ in range(3):
                            win.update()
                        tab = win.page('port')._tab_list[1]
                        for path in guiCL_fit.each_tab(win._tabControl.page('port')):
                            if not str(path[0]).startswith('1 ') or path[-1] != tab._get('pset_grp_ax25'):
                                continue
                            for _ in range(2):
                                win.update()
                            seen += 1
                            where = (theme, lang, f'{size[0]}x{size[1]}', f'x{factor}')
                            rows += [where + (r,) for r in guiCL_fit.overflow(win)]
                            track.rows.append(page_rest(tab) + (where,))
                        win.destroy()
        track.report()
        self.assertEqual(seen, 2 * len(self.SIZES) * len(all_langs()) * len(themes))
        self.assertEqual(rows, [])


if __name__ == '__main__':
    unittest.main()
