"""
KOORDINATION>APRS-32 item 6: APRS symbol of a decoded packet (ax25aprs/aprs_symbol.py) and the own icon drawn
in code (fnc/aprs_icon_draw.draw_own) - no foreign symbol set.
"""
import unittest

import aprslib

from ax25aprs.aprs_symbol import (ALT, CATEGORIES, COLORS, PRIMARY, base_of, category, normalize_key,
                                  overlay_of, symbol_of)

# example calls MD<n>xxx, positions invented
PACKETS = {
    'position': ('MD1AAA>APZPOP,WIDE1-1:!5000.00N/00800.00E>test', ('/', '>')),
    'overlay': ('MD2DIG>APZPOP:!5000.00N200800.00E#digi', ('2', '#')),
    'alt': ('MD3WX>APZPOP:=5000.00N\\00800.00E_wx', (ALT, '_')),
    'object': ('MD4OBJ>APZPOP:;EVENT    *111111z5000.00N/00800.00E-Fest', ('/', '-')),
    'weather': ('MD5WX>APZPOP:@092345z5000.00N/00800.00E_090/000g000t050', ('/', '_')),
    'compressed': ('MD6CMP>APZPOP:!/5L!!<*e7>7P[', ('/', '>')),
}


class TestSymbolOf(unittest.TestCase):
    def test_parsed_packets(self):
        for name, (raw, want) in PACKETS.items():
            with self.subTest(name=name):
                self.assertEqual(symbol_of(aprslib.parse(raw)), want)

    def test_mic_e(self):
        pack = aprslib.parse("MD7MIC>T7SVWY,WIDE1-1:`(_fn\"Oj/]test=")
        key = symbol_of(pack)
        self.assertIsNotNone(key)
        self.assertEqual(key, (pack['symbol_table'], pack['symbol']))

    def test_no_symbol(self):
        self.assertIsNone(symbol_of(aprslib.parse('MD1AAA>APZPOP::MD9OWN   :hallo{1')))
        self.assertIsNone(symbol_of(aprslib.parse('MD1AAA>APZPOP:>status')))
        for bad in (None, 'x', {}, {'symbol': '>'}, {'symbol_table': '/', 'symbol': ' '},
                    {'symbol_table': 'a', 'symbol': '#'}, {'symbol_table': '//', 'symbol': '>'}):
            with self.subTest(bad=bad):
                self.assertIsNone(symbol_of(bad))

    def test_same_rule_as_icon_draw(self):
        from fnc import aprs_icon_draw
        tables = ('/', '\\', '0', 'Z', 'a', ' ', '//')
        codes = [chr(c) for c in range(0x1F, 0x81)]
        for table in tables:
            for code in codes:
                self.assertEqual(normalize_key((table, code)), aprs_icon_draw.normalize_key((table, code)))


class TestGroups(unittest.TestCase):
    def test_base_overlay_category(self):
        self.assertEqual(base_of(('2', '#')), (ALT, '#'))
        self.assertEqual(base_of('/>'), (PRIMARY, '>'))
        self.assertIsNone(base_of('xx'))
        self.assertEqual(overlay_of(('2', '#')), '2')
        self.assertEqual(overlay_of('/>'), '')
        self.assertEqual(category('/>'), 'vehicle')
        self.assertEqual(category('/_'), 'weather')
        self.assertEqual(category(('A', '#')), 'infra')
        self.assertEqual(category('/^'), 'air')
        self.assertEqual(category('/h'), 'emergency')
        self.assertEqual(category('/-'), 'home')
        self.assertEqual(category('/|'), 'other')
        self.assertEqual(category(None), 'other')

    def test_every_symbol_has_a_group_and_colour(self):
        self.assertEqual(set(COLORS), set(CATEGORIES))
        for table in ('/', '\\', '5', 'X'):
            for c in range(0x21, 0x7F):
                self.assertIn(category((table, chr(c))), CATEGORIES)


class TestDrawOwn(unittest.TestCase):
    def test_every_symbol_draws(self):
        from fnc.aprs_icon_draw import draw_own
        for table in ('/', '\\', '7'):
            for c in range(0x21, 0x7F):
                img = draw_own((table, chr(c)))
                self.assertEqual((img.size, img.mode), ((16, 16), 'RGBA'))

    def test_colour_shape_and_fallback(self):
        from fnc.aprs_icon_draw import draw_own
        car = draw_own('/>', size=(32, 32))
        self.assertEqual(car.size, (32, 32))
        # the disc is transparent in the corner, the square of the alternate table is not
        self.assertEqual(car.getpixel((3, 3))[3], 0)
        sq = draw_own('\\>', size=(32, 32))
        self.assertGreater(sq.getpixel((5, 5))[3], 0)
        # the group colour is in the icon
        pixel = car.getpixel((6, 16))
        for got, want in zip(pixel[:3], COLORS['vehicle']):
            self.assertLessEqual(abs(got - want), 4)
        self.assertEqual(draw_own('xx').size, (16, 16))      # placeholder


class TestMonitorLookup(unittest.TestCase):
    """ the monitor path: icon tab of MH/map, own icon only without a file """
    def test_tab_uses_files_and_falls_back_to_own(self):
        import os
        import tkinter as tk
        from unittest import mock
        from fnc import gui_fnc
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        tab = gui_fnc.build_aprs_icon_tab((16, 16))
        key = symbol_of(aprslib.parse(PACKETS['position'][0]))
        if os.path.isdir(os.path.join('data', 'image', 'APRS_icons')):
            self.assertIs(tab.get(key), dict.__getitem__(tab, key))      # the file icon
        with mock.patch.object(gui_fnc, 'draw_own', wraps=gui_fnc.draw_own) as own:
            self.assertIsNotNone(tab.get(('/', '|')))                    # reserved code: no file
            self.assertIsNotNone(tab.get(('/', '|')))                    # cached: drawn once
            own.assert_called_once_with(('/', '|'), (16, 16))
            with mock.patch.object(gui_fnc.Image, 'open', side_effect=OSError):
                self.assertIsNotNone(tab.get(('Q', '~')))                # overlay without base file
            self.assertEqual(own.call_count, 2)


if __name__ == '__main__':
    unittest.main()
