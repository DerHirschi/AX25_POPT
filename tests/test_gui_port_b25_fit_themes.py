import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""B25 (R83, KOORDINATION>GUI-2-163): the port dialog with the new device fields - serial line format and the KISS
waits (KISS serial), the line format (6PACK), the send timeout beside the connect timeout (KISS TCP, Dire Wolf) -
fits the room of a port tab in every built-in theme, all eleven languages, fonts +10 %, at 1280x720 and 1536x810
(every inner tab of the type). The tightest rest goes to the log (FIT-REST)."""
import tkinter.font as tkfont
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from tests.test_gui_port_settings_scroll import ROOMS, _Tk

from fit_themes import THEMES  # noqa: E402
from fit_rest import Tracker  # noqa: E402

TYPES = ('KISSSER', '6PACK', 'KISSTCP', 'DIREWOLF')


class TestB25FieldsAllThemes(_Tk):
    TRACK = Tracker('Port > connection with the B25 device fields (KISSSER, 6PACK, KISSTCP, DIREWOLF)')

    @classmethod
    def tearDownClass(cls):
        cls.TRACK.report()
        super().tearDownClass()

    def test_fits_in_every_theme_with_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        ready = __import__('fit_themes').ready(style)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in THEMES if t in ready]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for typ in TYPES:
                            for width, height in ROOMS:
                                top = self.window(width, height)
                                self.tab_in(top, typ)
                                self.settle(top)
                                for path in guiCL_fit.each_tab(top):
                                    self.settle(top)
                                    rows += [(theme, lang, typ, width, path, r) for r in guiCL_fit.overflow(top)]
                                    self.TRACK.add((theme, lang, typ, width, path), top)
                                top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])


if __name__ == '__main__':
    __import__('unittest').main()
