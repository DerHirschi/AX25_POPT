import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G8: ANSI colours for the QSO window - SGR only, everything else removed (Tk-free model)."""
import unittest

from gui.gui_classes.ansi_model import (AnsiDecoder, strip_ansi, style_tag, parse_style_tag, tag_options, PALETTE,
                                        CSI_MAX, STR_MAX, wrap_segments, contrast)
from fnc.str_fnc import zeilenumbruch_lines

E = '\x1b'


class TestSgr(unittest.TestCase):
    def test_colours_bold_reset(self):
        d = AnsiDecoder()
        out = d.feed(f'a{E}[1;31mred{E}[0m b{E}[94;42mx{E}[39my{E}[22;49mz')
        self.assertEqual(out, [('a', None), ('red', (1, None, True)), (' b', None), ('x', (12, 2, False)),
                               ('y', (None, 2, False)), ('z', None)])

    def test_empty_sgr_is_reset_and_state_carries_over(self):
        d = AnsiDecoder()
        self.assertEqual(d.feed(f'{E}[32mgreen'), [('green', (2, None, False))])
        self.assertEqual(d.feed('still'), [('still', (2, None, False))])        # next packet, same colour
        self.assertEqual(d.feed(f'{E}[mplain'), [('plain', None)])

    def test_extended_colours(self):
        """ GUI-2-161 (R82): 256 colours and RGB are shown now (before: consumed and ignored) """
        d = AnsiDecoder()
        self.assertEqual(d.feed(f'{E}[38;5;196;1mA{E}[48;2;1;2;3;33mB'),
                         [('A', (196, None, True)), ('B', (3, '#000000', True))])

    def test_split_over_packets(self):
        d = AnsiDecoder()
        self.assertEqual(d.feed(f'x{E}[3'), [('x', None)])
        self.assertEqual(d.feed('1mred'), [('red', (1, None, False))])
        self.assertEqual(d.feed(f'{E}'), [])
        self.assertEqual(d.feed('[0mok'), [('ok', None)])


class TestRemoved(unittest.TestCase):
    def test_other_sequences_removed(self):
        text = (f'A{E}[2J{E}[10;5H{E}[6n{E}[?25lB{E}]0;title{chr(7)}C{E}]8;;http://x{E}\\D'
                f'{E}P1$r{E}\\E{E}cF{E}7G')
        self.assertEqual(strip_ansi(text), 'ABCDEFG')
        self.assertEqual(AnsiDecoder().feed(text), [('ABCDEFG', None)])

    def test_broken_and_too_long(self):
        self.assertEqual(strip_ansi(f'a{E}[1\nb'), 'a\nb')                    # broken CSI dropped, text kept
        long_csi = f'{E}[' + '1;' * CSI_MAX + 'mX'
        self.assertNotIn(E, strip_ansi(long_csi))
        self.assertTrue(strip_ansi(long_csi).endswith('X'))
        d = AnsiDecoder()
        d.feed(f'{E}[' + '1;' * 20 + '31m')                                  # more than 16 parameters
        self.assertIsNone(d.style)
        d.feed(f'{E}[1234m')                                                 # more than 3 digits
        self.assertIsNone(d.style)
        long_osc = f'{E}]' + 'x' * (STR_MAX + 10) + 'Y'
        self.assertNotIn(E, strip_ansi(long_osc))

    def test_unfinished_tail_is_not_shown(self):
        d = AnsiDecoder()
        self.assertEqual(d.feed(f'ok{E}]0;tit'), [('ok', None)])
        self.assertEqual(d.feed(f'le{chr(7)}go'), [('go', None)])


class TestTags(unittest.TestCase):
    def test_roundtrip(self):
        self.assertEqual(style_tag('RX-MD1TES', None), 'RX-MD1TES')
        for style in ((1, None, True), (None, 4, False), (15, 0, True)):
            tag = style_tag('RX-MD1TES', style)
            self.assertEqual(parse_style_tag(tag), ('RX-MD1TES', style))
        self.assertEqual(parse_style_tag('RX-MD1TES'), ('RX-MD1TES', None))
        self.assertEqual(parse_style_tag('RX~a256..0'), ('RX~a256..0', None))     # out of range: no style (R82: 256)

    def test_options(self):
        opts = tag_options((1, None, True), '#aaaaaa', '#000001')
        self.assertEqual(opts['foreground'], PALETTE[1])
        self.assertEqual(opts['background'], '#000001')


class TestSecurity(unittest.TestCase):
    """Additions of DEV-Security (SECURITY>GUI-2)."""
    def test_c1_8bit_controls(self):
        d = AnsiDecoder()
        self.assertEqual(d.feed('a\x9b31mb\x9b0mc'), [('a', None), ('b', (1, None, False)), ('c', None)])
        self.assertEqual(strip_ansi('x\x9d0;title\x9cy\x9d52;c;SGVsbG8=\x07z\x906n\x9cw\x9b6nv'), 'xyzwv')

    def test_hidden_text_gets_visible_colour(self):
        opts = tag_options((0, 0, False), '#123456', '#000011')          # 30 on 40
        # R82 MIN_CONTRAST 3.0: the station colour #123456 is too dark on black as well - white then
        self.assertEqual(opts['foreground'], '#ffffff')
        opts = tag_options((0, 0, False), '#c0c0c0', '#000011')          # a readable station colour stays
        self.assertEqual(opts['foreground'], '#c0c0c0')
        opts = tag_options((0, None, False), '#00ff00', '#000000')       # black text on a black theme
        self.assertEqual(opts['foreground'], '#00ff00')
        opts = tag_options((None, 2, False), PALETTE[2], '#000000')      # background = station text colour
        self.assertGreaterEqual(contrast(opts['foreground'], opts['background']), 3.0)
        opts = tag_options((1, 7, True), '#ffffff', '#000000')            # normal colours stay
        self.assertEqual((opts['foreground'], opts['background']), (PALETTE[1], PALETTE[7]))

    def test_contrast(self):
        self.assertEqual(contrast('#000000', '#000000'), 1.0)
        self.assertAlmostEqual(contrast('#000000', '#ffffff'), 21.0, places=1)
        self.assertEqual(contrast('red', 'black'), 21.0)                  # named colours: not judged


class TestWrap(unittest.TestCase):
    def test_wrap_segments(self):
        segs = [('aaaa bbbb ', None), ('cccccccccccc dd', (1, None, True)), (' e\nffff', None)]
        wrapped = zeilenumbruch_lines(''.join(s for s, _ in segs), 6, '\n')
        out = wrap_segments(segs, wrapped)
        self.assertEqual(''.join(s for s, _ in out), wrapped)
        self.assertEqual(out, [('aaaa\nbbbb\n', None), ('cccccc\ncccccc\ndd', (1, None, True)), (' e\nffff', None)])


if __name__ == '__main__':
    unittest.main()
