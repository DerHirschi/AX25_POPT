import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Settings > Port > Dire Wolf fits in the themes clam, alt and classic too (GUI-2>DIREWOLF-4, KOORDINATION 23.12.).
Measured before the rebuild on ws (1064x570, all languages): program tab +10 % classic 62 / clam 44 / alt 24 px,
100 % classic 26 / clam 8 px too high; tab 'generated direwolf.conf' +10 % classic 14 px. The restart switch and
the supervisor numbers moved to the status tab, the log there grows with it; FX.25/IL2P and inverted PTT share
rows. Every inner tab, both conf modes, both rooms, 100 % and +10 %, all languages. Geometry under xvfb."""
import re
import unittest
from unittest import mock

from test_gui_port_settings_scroll import _Tk, ROOMS
from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG

THEMES = ('default', 'clam', 'alt', 'classic')


class TestDirewolfTabFitsInThemes(_Tk):

    def test_all_themes_languages_scales(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        old_theme = style.theme_use()
        rows = []
        try:
            for scale in (1.0, 1.1):
                guiCL_fit.scale_fonts(self.root, scale)
                for theme in THEMES:
                    style.theme_use(theme)
                    for lang in sorted(set(LANG_IND.values())):
                        for room in ROOMS:
                            for mode in ('own', 'popt'):
                                with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                                    top = self.window(*room)
                                    tab = self.tab_in(top, 'DIREWOLF')
                                    tab._dw_view._vars['conf_mode'].set(mode)
                                    tab._dw_view._update_mode()
                                    self.settle(top)
                                    for path in guiCL_fit.each_tab(top):
                                        rows += [(scale, theme, lang, room, mode, path, r)
                                                 for r in guiCL_fit.overflow(top)]
                                    top.destroy()
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        worst = {}
        for scale, theme, lang, room, mode, path, (where, dx, dy) in rows:
            key = (scale, theme, mode, re.sub(r'toplevel\d+', 'top', str(where)))
            worst[key] = max(worst.get(key, (0, 0)), (dy, dx))
        self.maxDiff = None
        self.assertEqual(sorted(worst.items()), [], f'{len(rows)} cut')


if __name__ == '__main__':
    unittest.main()
