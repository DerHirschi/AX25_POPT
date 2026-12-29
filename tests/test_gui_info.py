import cli  # noqa: F401  (import order: avoids circular imports)
"""guiCL_info: ⓘ tooltip icon and elide() - a text cut with … to the room left (wider fonts such as DejaVu Sans,
KOORDINATION 22.12.)."""
import os
import unittest
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestInfo(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_info_icon_keeps_text(self):
        from gui.gui_classes.guiCL_info import info_icon, INFO
        icon = info_icon(self.root, 'long help')
        self.assertEqual(icon.cget('text'), INFO)
        self.assertEqual(icon.info_text, 'long help')

    def test_elide_fits_room_and_keeps_short_text(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes.guiCL_info import elide
        label = ttk.Label(self.root)
        text = 'Port is running, 3 stations connected, last frame 12 s ago'
        font = tkfont.nametofont('TkDefaultFont')
        room = font.measure(text) // 2
        shown = elide(label, text, room)
        self.assertTrue(shown.endswith('…'))
        self.assertLessEqual(font.measure(shown), room)
        self.assertEqual(elide(label, 'short', 500), 'short')
        self.assertEqual(label.cget('text'), 'short')


if __name__ == '__main__':
    unittest.main()
