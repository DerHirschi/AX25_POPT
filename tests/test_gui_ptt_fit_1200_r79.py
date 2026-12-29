"""KOORDINATION>DIREWOLF-44 (after DIREWOLF-43, 849c7a26f): the AX.25 page of a port in the real settings window at
the factory size 1200x660, +10 % fonts, every language - with the widest PTT / DCD state: DCD source GPIO (its pin
values shown) and a PTT input pin set (active low and debounce shown). test_gui_settings_ftext_hint_r51 checks
the page without a pin. Measured on vps: FR 29 px, then PT 15 px too wide with the debounce label beside its
entry; the PTT block has four rows now, the label over the entry. Fake config (RFC 5737, ports
from 10093), no hardware. Needs a display (xvfb).
GUI-2-152 A1 (fit list R81): every theme (built-in + awthemes on the test hosts, tests/fit_themes) - classic was
36 px, clam 10, awdark/awlight 6 px too high, the module saw only the default theme."""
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


if __name__ == '__main__':
    unittest.main()
