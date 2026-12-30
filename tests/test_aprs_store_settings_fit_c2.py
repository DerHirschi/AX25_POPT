"""
C2 (R83): the retention page of the APRS settings window got a row (own messages, days) and longer labels
(messages of others). It must fit without a cut widget in every language, +10 % fonts, at the window's own size
(800x690) and at 1200x660, in every theme. Fake core (test_aprs_s2_settings), calls MD<n>xxx. Needs xvfb.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from fit_themes import each_theme
from settings_fit_base import all_langs
from test_aprs_s2_settings import TestSettingsWindow
from test_bbs_settings_bs3 import wider_fonts

SIZES = ((800, 690), (1200, 660))


@each_theme
class StorePageFit(TestSettingsWindow):
    def test_store_page_fit_no_cut(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        rows, seen = [], 0
        with wider_fonts(self.root):
            for lang in all_langs():
                with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                    for w, h in SIZES:
                        win = self.window()
                        win.geometry(f'{w}x{h}')
                        win._tabControl.select(win._tab_list['aprs_store_settings'])
                        for _ in range(3):
                            win.update()
                        self.assertIn('aprs_msg_keep_days_own', win._tab_list['aprs_store_settings'].vars)
                        seen += 1
                        rows += [(lang, (w, h), r) for r in guiCL_fit.overflow(win)]
                        win.destroy()
        self.assertEqual(seen, len(all_langs()) * len(SIZES))
        self.assertEqual(rows, [], "\n".join(str(r)[-160:] for r in rows))


del TestSettingsWindow      # its tests run in their own module

if __name__ == '__main__':
    unittest.main()
