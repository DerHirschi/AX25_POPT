import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Settings > Port, type TELNET (KOORDINATION 22.12., fit rule): every inner tab of a Telnet port fits the room of a
port tab at 1280x720 and 1536x810 in all eleven languages, with 10 % wider fonts and nine other ports to choose
for links/guests (example ports only), in the themes default, clam, alt and classic (GUI-2>TELNET-1: up to 36 px too
wide with the themes). test_gui_port_settings_scroll checks TELNET in the default language only."""
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from tests.test_direwolf_port_settings import port_cfg
from tests.test_gui_port_settings_scroll import ROOMS, _Tk

from fit_themes import THEMES  # noqa: E402  built in + awdark/awlight where the host has awthemes (GUI-2-101)
OTHER = {pid: port_cfg(pid, 'AXIP', ('', 10093 + pid)) for pid in (0, 2, 3, 4, 5, 6, 7, 8, 9)}


class TestTelnetTabFitsEveryLanguage(_Tk):

    def popt(self, typ):
        popt, setting = super().popt(typ)
        POPT_CFG._config['port_cfgs'].update(OTHER)      # patch.dict in super() restores the dict
        return popt, setting

    def test_telnet_tab_fits_every_language_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in THEMES:
                style.theme_use(theme)
                rows += self._all_languages(guiCL_fit, theme)
        finally:
            style.theme_use('default')
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.maxDiff = None
        self.assertEqual(rows, [])

    def _all_languages(self, guiCL_fit, theme):
        rows = []
        for lang in range(len(LANG_IND)):
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                for width, height in ROOMS:
                    top = self.window(width, height)
                    tab = self.tab_in(top, 'TELNET')
                    self.assertTrue(tab._link_boxes, 'link choices built')
                    for path in guiCL_fit.each_tab(top):
                        self.settle(top)
                        # nothing cut off; the port list (more than five ports) is a list and may scroll
                        # (GUI rule: lists/tables/text only), so form_scrolls is not asked here
                        rows += [(theme, lang, width, path, r) for r in guiCL_fit.overflow(top)]
                    top.destroy()
        return rows


if __name__ == '__main__':
    unittest.main()
