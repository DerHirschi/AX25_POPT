import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Port settings, inner tab 'Expert values' (EAX.25 / DAMA / Acknowledge / Gateway): fits the room of a port tab
in every built-in theme and all eleven languages with 10 % wider fonts (R42 fit audit, DEV-GUI-2).
Two columns were up to 60 px too high in the themes classic/clam; three columns need the group 'Acknowledge' narrow
(its choice under the label)."""
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from tests.test_gui_port_settings_scroll import ROOMS, _Tk

from fit_themes import THEMES  # noqa: E402  GUI-2-101: awdark/awlight where the host has the awthemes
from fit_rest import Tracker  # noqa: E402  GUI-2-145: the tightest rest in px


class TestExpertTabAllThemes(_Tk):
    TRACK = Tracker('Port > protocol > expert values (P181 DAMA slave)')

    @classmethod
    def tearDownClass(cls):
        cls.TRACK.report()
        super().tearDownClass()

    def misfits(self, rooms, themes):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        theme0 = style.theme_use()
        rows = []
        try:
            for theme in [t for t in themes if t in __import__('fit_themes').ready(style)]:      # TESTWACHE-174
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for width, height in rooms:
                            top = self.window(width, height)
                            tab = self.tab_in(top, 'KISSTCP')
                            tab._vars['p_expert'].set(True)
                            tab._show_proto_expert()
                            self.settle(top)
                            for path in guiCL_fit.each_tab(top):
                                self.settle(top)
                                rows += [(theme, lang, width, path, r) for r in guiCL_fit.overflow(top)]
                                self.TRACK.add((theme, lang, width, path), top)
                            top.destroy()
        finally:
            style.theme_use(theme0)
        return rows

    def test_expert_tab_fits_in_every_theme_with_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            rows = self.misfits(ROOMS, THEMES)       # GUI-2-145 (user 29.12.): both sizes in every theme
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])

    def test_acknowledge_choice_under_its_label(self):
        top = self.window(*ROOMS[0])
        tab = self.tab_in(top, 'KISSTCP')
        box = tab._proto_widgets['rx_wait_bypass']
        info = box.grid_info()
        self.assertEqual((int(info['column']), int(info['columnspan'])), (0, 2))
        label = [w for w in box.master.grid_slaves(row=int(info['row']) - 1, column=0)]
        self.assertEqual(len(label), 1)


if __name__ == '__main__':
    unittest.main()
