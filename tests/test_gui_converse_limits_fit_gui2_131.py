"""
KOORDINATION>GUI-2-131 (R79 fit run 70e01c2f5): Settings > Converse > Limits - the two columns of GUI-2-101 were
13-58 px too wide at the factory size 1200x660 with 10 % wider fonts (DE, NL, RU, ES, UK; NL 990 px for 932). Now
only then the longest names wrap, each column by its share of the excess; with room enough nothing wraps (the
height of GUI-2-101 stays). Counter-checks: 1536x810 wraps nothing; the grid fits its tab at 1200 and in a
narrow 1000 px window, where it wraps on every host (ws2 fits 1200 unwrapped). Needs a
display (xvfb).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest.mock import patch

import gui.settings.port_settings.device_model  # noqa: F401  (patched in the nav window)
import test_gui_settings_nav as nav
from test_bbs_settings_bs3 import wider_fonts


class TestLimitsFit(nav._Window):
    def _limits(self, lang, size):
        from cfg.popt_config import POPT_CFG
        with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
            win = self.window(lang, size)
            win._tabControl.select('converse_settings')
            for _ in range(3):
                win.update()
            page = win._tabControl.page('converse_settings')
            page._inner.select(2)
            for _ in range(4):
                win.update()
            names = page._lim_names[0] + page._lim_names[4]
            wraps = [int(float(str(n.cget('wraplength') or 0))) for n in names]
            tab = page._lim_grid.master
            return wraps, page._lim_grid.winfo_reqwidth(), tab.winfo_width() - 8

    def test_fits_and_wraps_only_when_too_narrow(self):
        """ host independent (KOORDINATION R79: on ws2 NL fits at 1200 without wrapping - other font metrics): at
        each size the grid fits its tab, and a name wraps only where the room is too small """
        with wider_fonts(self.root):
            for size in ((1200, 660), (1536, 810)):
                wraps, grid_w, room = self._limits(2, size)
                self.assertLessEqual(grid_w, room, size)            # before: NL 990 > 932 at 1200 (vps)
                self.assertLess(sum(1 for w in wraps if w), len(wraps), size)    # never all of them
            self.assertEqual(wraps, [0] * len(wraps))               # 1536: room enough on every host, nothing wraps

    def test_narrow_window_wraps_and_fits(self):
        """ the wrapping proven where it is needed on every host: 1000 px leaves far less room than the two columns
        ask for (NL 900-990 px) - the longest names wrap, the grid fits """
        with wider_fonts(self.root):
            wraps, grid_w, room = self._limits(2, (1000, 660))
        self.assertTrue(any(wraps), wraps)
        self.assertLessEqual(grid_w, room)

if __name__ == '__main__':
    unittest.main()
