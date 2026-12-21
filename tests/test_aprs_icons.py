"""APRS symbol icons: every code of both tables and every overlay yields an image (overlays and missing
symbols drawn at runtime, fnc/aprs_icon_draw.py + fnc/gui_fnc.APRSIconTab)."""
import gc
import os
import tkinter as tk
import unittest

from PIL import Image

from fnc import aprs_icon_draw as draw
from fnc.aprs_icon_draw import OVERLAY_CHARS, SYMBOL_CODES, TABLES, normalize_key

ICON_DIR = os.path.join('data', 'image', 'APRS_icons')
# the remote test hosts get no data/ but data/help: there every symbol must still give an image (placeholders)
HAVE_FILES = os.path.isdir(ICON_DIR)


class TestDraw(unittest.TestCase):

    def test_code_sets(self):
        self.assertEqual(len(SYMBOL_CODES), 94)
        self.assertEqual(len(OVERLAY_CHARS), 36)

    def test_normalize_key(self):
        self.assertEqual(normalize_key(('/', '>')), ('/', '>'))
        self.assertEqual(normalize_key('/B'), ('/', 'B'))
        self.assertEqual(normalize_key(('7', '#')), ('7', '#'))
        for bad in (('a', '#'), ('/', ' '), ('/', '\x7f'), ('//', '>'), '/', '/>x', None, 5, ('/',)):
            with self.subTest(bad=bad):
                self.assertIsNone(normalize_key(bad))

    def test_icon_file_name(self):
        self.assertEqual(draw.icon_file_name('/', '!'), '0-01.png')
        self.assertEqual(draw.icon_file_name('\\', '~'), '1-94.png')

    def test_overlay_and_placeholder_size(self):
        base = Image.new('RGBA', (256, 256), (0, 128, 0, 255))
        for size in ((16, 16), (24, 24), (32, 32)):
            with self.subTest(size=size):
                img = draw.draw_overlay(base, 'A', size)
                self.assertEqual(img.size, size)
                self.assertEqual(img.mode, 'RGBA')
                self.assertEqual(draw.draw_placeholder(size).size, size)
                self.assertEqual(draw.draw_overlay(None, '5', size).size, size)

    def test_overlay_changes_base(self):
        base = Image.new('RGBA', (256, 256), (0, 128, 0, 255))
        img = draw.draw_overlay(base, '8', (32, 32))
        colors = {img.getpixel((x, y))[:3] for x in range(32) for y in range(32)}
        self.assertIn((255, 255, 255), colors)          # the white character is on the icon
        self.assertGreater(len(colors), 2)

    @unittest.skipUnless(HAVE_FILES, 'no icon files in this test copy')
    def test_all_base_files_present(self):
        """ every code of both tables has a file (for the reserved '|' only a bar: the tab draws a placeholder) """
        missing = [(t, c) for t in TABLES for c in SYMBOL_CODES
                   if not os.path.isfile(os.path.join(ICON_DIR, draw.icon_file_name(t, c)))]
        self.assertEqual(missing, [])


class TestIconTab(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from fnc.gui_fnc import build_aprs_icon_tab
        cls.root = tk.Tk()
        cls.root.withdraw()
        cls.tab = build_aprs_icon_tab((16, 16))

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()
        cls.root = cls.tab = None
        gc.collect()

    def test_every_code_of_both_tables(self):
        missing = [(t, c) for t in TABLES for c in SYMBOL_CODES if self.tab.get((t, c)) is None]
        self.assertEqual(missing, [])

    def test_every_overlay(self):
        missing = [(o, c) for o in OVERLAY_CHARS for c in ('#', '&', '>', 'k', '|') if self.tab.get((o, c)) is None]
        self.assertEqual(missing, [])
        self.assertEqual(self.tab.get(('5', '>')).width(), 16)

    def test_drawn_once_and_cached(self):
        self.assertIs(self.tab.get(('Q', 'n')), self.tab.get(('Q', 'n')))
        self.assertIs(self.tab.get(('/', '|')), self.tab.get('/|'))

    @unittest.skipUnless(HAVE_FILES, 'no icon files in this test copy')
    def test_file_icons_and_prerendered_overlays_kept(self):
        self.assertIs(self.tab.get(('/', '>')), dict.__getitem__(self.tab, ('/', '>')))
        self.assertIs(self.tab.get(('S', '#')), dict.__getitem__(self.tab, ('S', '#')))
        self.assertIs(self.tab.get('/>'), dict.__getitem__(self.tab, ('/', '>')))

    def test_no_symbol_gives_default(self):
        marker = object()
        for bad in (('', ''), ('a', '>'), None, ['/', '>'], ('/', ' ')):
            with self.subTest(bad=bad):
                self.assertIs(self.tab.get(bad, marker), marker)

    def test_items_stay_file_table(self):
        # the symbol chooser iterates items(): drawn overlays do not flood it
        self.tab.get(('Z', 'o'))
        self.assertNotIn(('Z', 'o'), dict(self.tab.items()))


if __name__ == '__main__':
    unittest.main()
