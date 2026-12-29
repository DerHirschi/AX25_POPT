import cli  # noqa: F401  (import order: avoids circular imports)
"""GPIO settings page, R45 tree fit (KOORDINATION>GUI-2, berichte/TREE_FIT_R45.md): the pin list has no horizontal
scrolling, so its columns must not be wider than the list, else the right ones (function, error) are cut off unseen.
Was 1050 px of columns in a list of about 1019 px at the narrow room with +10 % fonts. Same rule as guiCL_fit.tree_cuts:
the shown columns (no '#0', show='headings') against the list width, 4 px tolerance; in every room, language and theme,
with +10 % fonts."""
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest.mock import patch

from settings_fit_base import ROOMS, THEMES, PageFitTest, all_langs

TOLERANCE = 4


def cuts(page):
    tree = page._tree
    total = sum(int(tree.column(c, 'width')) for c in tree['columns'])
    return total - tree.winfo_width()


class TestGPIOTreeFit(PageFitTest):

    def _worst(self, factor):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        from gui.settings.guiGPIO_Settings import GPIOSettings
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        theme0 = style.theme_use()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, factor)
            for theme in [t for t in THEMES if t in style.theme_names()]:
                style.theme_use(theme)
                for lang in all_langs():
                    with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for width, height in ROOMS:
                            top, page = self.build(GPIOSettings, width, height)
                            dx = cuts(page)
                            if dx > TOLERANCE:
                                rows.append((theme, lang, width, dx))
                            top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        return rows

    def test_columns_fit_the_list(self):
        self.assertEqual(self._worst(1.0), [])

    def test_columns_fit_the_list_with_ten_percent_wider_fonts(self):
        self.assertEqual(self._worst(1.1), [])

    def test_function_and_error_take_the_room(self):
        """ a wider room goes to the function and error columns, the others keep their width """
        from gui.settings.guiGPIO_Settings import COLUMNS, STRETCH, GPIOSettings
        width, height = max(ROOMS)
        _top, page = self.build(GPIOSettings, width, height)
        for col, _key, base in COLUMNS:
            got = int(page._tree.column(col, 'width'))
            if col in STRETCH:
                self.assertGreaterEqual(got, base, col)
            else:
                self.assertEqual(got, base, col)


if __name__ == '__main__':
    unittest.main()
