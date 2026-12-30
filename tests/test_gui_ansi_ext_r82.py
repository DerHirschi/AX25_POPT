"""KOORDINATION>GUI-2-161 (R82, user wish): more ANSI in the QSO window - styles, 256 colours, RGB (Tk-free model).

  * SGR 2 dim, 3 italic, 4 underline, 7 inverse, 9 crossed out and their resets 22/23/24/27/29; 5/6/25 (blink), 8
    (hidden), 21, 28 swallowed without an error
  * 38;5;n / 48;5;n: the xterm 256 colours; 38;2;r;g;b / 48;2;r;g;b: #rrggbb (rounded to RGB_STEP)
  * broken extended colours (n > 255, too few parameters, colon form) change nothing and show no text
  * every new kind split over packets
  * the tag names: round trip, the tags of older versions parse the same, broken codes are no style
  * tag_options: inverse, dim, underline, overstrike; hidden text stays impossible (contrast())
  * TagBudget: a long run of different RGB colours never gives more than TAGS_MAX + COARSE_MAX tags; what is no
    longer live is given back; CSI_MAX 64 (the longest SGR, 63 chars, applies), SGR_MAX_PARAMS 16
  * MIN_CONTRAST 3.0 (SECURITY>GUI-2-31): the measured cases of the visual check reach it
Calls MD<n>xxx.
"""
import unittest

from gui.gui_classes import ansi_model as am
from gui.gui_classes.ansi_model import (AnsiDecoder, BOLD, DIM, INVERSE, ITALIC, STRIKE, UNDERLINE, TagBudget,
                                        contrast, parse_style_tag, style_tag, tag_options, xterm_colour)

E = '\x1b'


def feed(*packets):
    d = AnsiDecoder()
    out = []
    for p in packets:
        out += d.feed(p)
    return out


class TestStyles(unittest.TestCase):
    def test_set_and_reset_each(self):
        for on, off, flag in ((1, 22, BOLD), (2, 22, DIM), (3, 23, ITALIC), (4, 24, UNDERLINE), (7, 27, INVERSE),
                              (9, 29, STRIKE)):
            with self.subTest(on=on):
                self.assertEqual(feed(f'{E}[{on}mA{E}[{off}mB'), [('A', (None, None, flag)), ('B', None)])

    def test_combined_and_22_clears_bold_and_dim(self):
        self.assertEqual(feed(f'{E}[1;2;3;4;7;9;31mA{E}[22mB{E}[0mC'),
                         [('A', (1, None, 63)), ('B', (1, None, 60)), ('C', None)])

    def test_swallowed(self):
        self.assertEqual(feed(f'{E}[5mA{E}[6;25mB{E}[8mC{E}[21;28mD'), [('ABCD', None)])
        self.assertEqual(feed(f'{E}[5;31mA'), [('A', (1, None, 0))])

    def test_split_over_packets(self):
        self.assertEqual(feed('a', f'{E}[', '3', ';4m', 'b', f'{E}[2', '3mc'),
                         [('a', None), ('b', (None, None, ITALIC | UNDERLINE)), ('c', (None, None, UNDERLINE))])


class TestColours(unittest.TestCase):
    def test_xterm_table(self):
        self.assertEqual([xterm_colour(n) for n in (1, 16, 21, 46, 196, 208, 226, 231, 232, 255)],
                         [am.PALETTE[1], '#000000', '#0000ff', '#00ff00', '#ff0000', '#ff8700', '#ffff00',
                          '#ffffff', '#080808', '#eeeeee'])

    def test_256_and_rgb(self):
        self.assertEqual(feed(f'{E}[38;5;208mA{E}[48;5;21mB{E}[38;2;255;0;128mC{E}[48;2;0;64;0mD{E}[0m'),
                         [('A', (208, None, 0)), ('B', (208, 21, 0)), ('C', ('#ff0088', 21, 0)),
                          ('D', ('#ff0088', '#004400', 0))])

    def test_rgb_rounded(self):
        self.assertEqual(am.rgb_colour(0, 128, 255), '#0088ff')
        self.assertEqual(am.rgb_colour(8, 9, 250), '#0011ff')

    def test_split_over_packets(self):
        self.assertEqual(feed(f'{E}[38;2;1', '0;20;30', 'mA', f'{E}[48;5', ';9mB'),
                         [('A', ('#111122', None, 0)), ('B', ('#111122', 9, 0))])

    def test_broken_extended_changes_nothing(self):
        for seq in ('38;5;256', '38;5', '38;2;1;2', '48;2;300;0;0', '38;7;1', '38;7;1;31', '38', '38:2::1:2:3',
                    '38;5;1234'):
            with self.subTest(seq=seq):
                self.assertEqual(feed(f'{E}[{seq}mA'), [('A', None)])
        self.assertEqual(feed(f'{E}[38;5;300;1mA'), [('A', (None, None, BOLD))])      # the rest still counts

    def test_limits_unchanged(self):
        self.assertEqual((am.CSI_MAX, am.SGR_MAX_PARAMS), (64, 16))
        # fore- and background RGB in one sequence fit (29 of CSI_MAX; SGR_MAX_PARAMS: test_gui_ansi_model)
        self.assertEqual(feed(f'{E}[38;2;255;128;0;48;2;10;20;30mA'), [('A', ('#ff8800', '#111122', 0))])

    def test_longest_sgr_applies_longer_is_text(self):
        """ SECURITY>GUI-2-31: 16 parameters of 3 digits = 63 chars apply; 65 chars are dropped, the rest is text
            without ESC """
        sgr = ';'.join(['100'] * 15 + ['107'])
        self.assertEqual(len(sgr), 63)
        self.assertEqual(feed(f'{E}[{sgr}mA'), [('A', (None, 15, 0))])
        self.assertEqual(feed(f'{E}[1;3;4;9;38;2;255;128;0;48;2;10;20;30mA'),
                         [('A', ('#ff8800', '#111122', BOLD | ITALIC | UNDERLINE | STRIKE))])
        long = '1;' * 32 + '31'                                         # 66 chars
        self.assertEqual(len(long[:65]), 65)
        out = feed(f'{E}[{long[:65]}mA')
        text = ''.join(seg for seg, _s in out)
        self.assertNotIn(E, text)
        self.assertTrue(text.endswith('mA'))
        self.assertTrue(all(style is None for _seg, style in out))
        self.assertEqual(feed(f'{E}[' + ';'.join(['1'] * 17) + 'mA'), [('A', None)])   # 17 parameters


class TestTags(unittest.TestCase):
    def test_round_trip(self):
        for style in ((196, None, BOLD), ('#ff8800', 3, 63), (None, '#004400', ITALIC), (15, 0, 0), (None, None, 1)):
            with self.subTest(style=style):
                self.assertEqual(parse_style_tag(style_tag('RX-MD2ABC', style)), ('RX-MD2ABC', style))

    def test_older_tags_parse_the_same(self):
        self.assertEqual(parse_style_tag('RX-MD2ABC~a1..1'), ('RX-MD2ABC', (1, None, True)))
        self.assertEqual(parse_style_tag('RX-MD2ABC~a.4.0'), ('RX-MD2ABC', (None, 4, False)))

    def test_broken_codes_no_style(self):
        for code in ('256..0', 'xff..0', 'xgg0000..0', '1..64', '1..', '1.2', '-1..0', '1..x', 'x12345678..0'):
            with self.subTest(code=code):
                self.assertEqual(parse_style_tag('RX~a' + code), ('RX~a' + code, None))


class TestOptions(unittest.TestCase):
    def test_inverse_dim_lines(self):
        opts = tag_options((None, None, INVERSE), '#e0e0e0', '#101010')
        self.assertEqual((opts['foreground'], opts['background']), ('#101010', '#e0e0e0'))
        opts = tag_options((15, 0, DIM), '#e0e0e0', '#101010')
        self.assertEqual(opts['foreground'], am.mix('#ffffff', '#000000', am.DIM_MIX))
        opts = tag_options((None, None, UNDERLINE | STRIKE), '#e0e0e0', '#101010')
        self.assertEqual((opts['underline'], opts['overstrike']), (1, 1))
        self.assertNotIn('underline', tag_options((1, None, BOLD), '#e0e0e0', '#101010'))

    def test_measured_cases_reach_3(self):
        """ the tightest cases of the visual check (berichte/ansi_r82): green station text on ANSI ground 42,
            33 on a white window, blue 21 on the dark window """
        self.assertEqual(am.MIN_CONTRAST, 3.0)
        for style, base_fg, base_bg in (((None, 2, 0), '#00ff06', '#121212'), ((3, None, 0), '#000000', '#ffffff'),
                                        ((21, None, 0), '#00ff06', '#121212'), ((None, 208, 0), '#00ff06', '#121212')):
            o = tag_options(style, base_fg, base_bg)
            self.assertGreaterEqual(contrast(o['foreground'], o['background']), 3.0, style)

    def test_never_hidden(self):
        """ every colour pair of the 256 colours with every flag: the text stays readable """
        worst = 99.0
        for flags in (0, DIM, INVERSE, DIM | INVERSE):
            for fg in list(range(256)) + ['#000000', '#ffffff', None]:
                for bg in (0, 7, 15, 16, 21, 196, 231, 244, '#808080', None):
                    for base_fg, base_bg in (('#000000', '#ffffff'), ('#ffffff', '#000000'), ('#00ff00', '#000000')):
                        o = tag_options((fg, bg, flags), base_fg, base_bg)
                        worst = min(worst, contrast(o['foreground'], o['background']))
        self.assertGreaterEqual(worst, am.MIN_CONTRAST)


class TestBudget(unittest.TestCase):
    def test_long_run_bounded(self):
        """ 100000 RGB styles (a rainbow, every char its own colour), all still on screen: never more than
            TAGS_MAX + COARSE_MAX tags, beyond them plain text; the same with nothing live: bounded too """
        for keep in (True, False):
            tags = set()
            budget = TagBudget(live=lambda: tags if keep else ())
            for i in range(100000):
                h = (i * 2654435761) & 0xffffffff                 # spread: colours, backgrounds, styles
                rgb = am.rgb_colour(h & 0xff, (h >> 8) & 0xff, (h >> 16) & 0xff)
                tags.add(budget.tag('RX-MD2ABC', (rgb, (h >> 20) & 0xff, (h >> 26) & 63)))
                self.assertLessEqual(len(budget), am.TAGS_MAX + am.COARSE_MAX)
            if keep:
                self.assertLessEqual(len(tags), am.TAGS_MAX + am.COARSE_MAX + 1)      # + the base tag
                self.assertIn('RX-MD2ABC', tags)
                self.assertLess(budget.prunes, 100000 // am.PRUNE_EVERY * 2 + 4)       # live() not per char

    def test_given_back_when_no_longer_live(self):
        live = set()
        budget = TagBudget(limit=3, coarse_max=2, live=lambda: live)
        first = [budget.tag('RX', (n, None, 0)) for n in range(16, 19)]
        self.assertEqual(len(set(first)), 3)
        live.update(first)                                              # all on screen: the pool is full
        self.assertEqual(budget.tag('RX', (100, None, 0)), style_tag('RX', am.coarse((100, None, 0))))
        live.difference_update(first[1:])                               # two of them scrolled away
        got = [budget.tag('RX', (101, None, 0)) for _ in range(am.PRUNE_EVERY + 1)]  # at the next prune at latest
        self.assertEqual(got[-1], style_tag('RX', (101, None, 0)))
        self.assertEqual(budget.fine, {first[0], style_tag('RX', (101, None, 0))})

    def test_coarse(self):
        self.assertEqual(am.coarse((196, '#000000', 63)), (9, 0, BOLD))
        self.assertIsNone(am.coarse((None, None, ITALIC)))


if __name__ == '__main__':
    unittest.main()
