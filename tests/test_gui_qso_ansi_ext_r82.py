import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-2-161 (R82): the extended ANSI in the QSO window (real Tk text, fake root / connection).

  * italic / bold italic: a variant of the QSO text font (family of the window, its size - never a fixed font),
    built again when the font changes (font_changed); underline / overstrike as tag options
  * 256 colours / RGB / inverse / dim reach the tag; the text stays readable (contrast)
  * the number of combined tags in the window stays bounded (TagBudget) in a long run of RGB text; tags without
    text are deleted, the buffers of inactive channels count as live
  * a stored QSO with tags of the older version (fg.bg.0|1) is shown in the same colours
Calls MD<n>xxx.
"""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.guiMain_ChVars import ChVars
from gui.guiMain.frames import text_font
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.gui_classes import ansi_model as am
from gui.gui_classes.ansi_model import BOLD, ITALIC, STRIKE, TAG_SEP, UNDERLINE, TagBudget, style_tag

E = '\x1b'
BASE = 'RX-MD2ABC'


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as e:
            raise unittest.SkipTest(f'no display: {e}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.ch = {1: ChVars(), 2: ChVars()}
        for v in self.ch.values():
            v.output_win, v.new_tags, v.output_win_tags = '', [], {}
            v.ansi_opt = True
        self.gui = SimpleNamespace(channel_index=1, text_size=11, guiChannels=SimpleNamespace(channel_vars=self.ch),
                                   get_ch_var=lambda ch_index=0: self.ch[ch_index or self.gui.channel_index])
        f = QsoFrame.__new__(QsoFrame)
        f._gui_root = self.gui
        f._qso_txt = tk.Text(self.root)
        self.addCleanup(f._qso_txt.destroy)
        f._scroller = mock.Mock(at_end=lambda: True)
        f._all_tag_calls = ['MD2ABC']
        f._ansi_dec, f._ansi_tags, f._ansi_fonts = {}, set(), {}
        f._ansi_budget = TagBudget(live=f._live_ansi_tags)
        f._qso_txt.tag_config(BASE, foreground='#d0d0d0', background='#101010')
        self.f = f
        self.conn = SimpleNamespace(user_db_ent=None, my_call_str='MD2ABC', my_call='MD2ABC', ch_index=1,
                                    to_call_str='MD3XYZ')

    def rx(self, text, ch=1):
        self.conn.ch_index = ch
        self.f._update_qso_rx(self.conn, text.encode())

    def opt(self, style, name):
        return self.f._qso_txt.tag_cget(style_tag(BASE, style), name)

    def ansi_tags(self):
        return [t for t in self.f._qso_txt.tag_names() if TAG_SEP in t]


class TestStyles(Case):
    def test_italic_bold_from_the_qso_font(self):
        self.rx(f'{E}[3mi{E}[1mbi{E}[23mb{E}[0m\n')
        family = text_font.resolve(self.f._qso_txt)
        for style, weight, slant in (((None, None, ITALIC), 'normal', 'italic'),
                                     ((None, None, ITALIC | BOLD), 'bold', 'italic'),
                                     ((None, None, BOLD), 'bold', 'roman')):
            font = tkfont.nametofont(self.opt(style, 'font'))
            self.assertEqual((font.cget('family'), font.cget('size'), font.cget('weight'), font.cget('slant')),
                             (family, 11, weight, slant))

    def test_font_changed_builds_again(self):
        self.rx(f'{E}[3mi\n')
        old = self.opt((None, None, ITALIC), 'font')
        self.gui.text_size = 14
        self.f.font_changed()
        new = self.opt((None, None, ITALIC), 'font')
        self.assertNotEqual(old, new)
        self.assertEqual(tkfont.nametofont(new).cget('size'), 14)

    def test_underline_strike_no_font(self):
        self.rx(f'{E}[4mu{E}[9ms{E}[0m\n')
        self.assertEqual(str(self.opt((None, None, UNDERLINE), 'underline')), '1')
        self.assertEqual(str(self.opt((None, None, UNDERLINE | STRIKE), 'overstrike')), '1')
        self.assertEqual(self.opt((None, None, UNDERLINE), 'font'), '')

    def test_256_rgb_inverse(self):
        self.rx(f'{E}[38;5;208mA{E}[48;2;0;64;0mB{E}[0;7mC{E}[0m\n')
        self.assertEqual(self.opt((208, None, 0), 'foreground'), '#ff8700')
        self.assertEqual(self.opt((208, '#004400', 0), 'background'), '#004400')
        self.assertEqual((self.opt((None, None, am.INVERSE), 'foreground'),
                          self.opt((None, None, am.INVERSE), 'background')), ('#101010', '#d0d0d0'))
        self.assertEqual(self.f._qso_txt.get('1.0', 'end-1c'), 'ABC\n')

    def test_black_on_black_readable(self):
        self.rx(f'{E}[38;2;16;16;16mX\n')
        st = ('#111111', None, 0)
        self.assertGreaterEqual(am.contrast(self.opt(st, 'foreground'), self.opt(st, 'background')),
                                am.MIN_CONTRAST)


class TestBound(Case):
    def rainbow(self, n, ch=1, seed=0):
        parts = []
        for i in range(n):
            h = ((i + seed) * 2654435761) & 0xffffffff
            parts.append(f'{E}[38;2;{h & 255};{(h >> 8) & 255};{(h >> 16) & 255};48;5;{(h >> 24) & 255}m#')
        self.rx(''.join(parts) + f'{E}[0m\n', ch=ch)

    def test_long_run_window(self):
        limit = am.TAGS_MAX + am.COARSE_MAX
        for k in range(6):
            self.rainbow(400, seed=k * 400)
            self.assertLessEqual(len(self.ansi_tags()), limit)
        self.assertEqual(self.f._qso_txt.get('1.0', 'end-1c').count('#'), 6 * 400)   # no char lost
        self.f._qso_txt.delete('1.0', 'end')                         # scrolled away (line limit)
        self.rainbow(200, seed=99999)
        self.assertLessEqual(len(self.ansi_tags()), limit)
        fine = [t for t in self.ansi_tags() if 'x' in t.rpartition(TAG_SEP)[2]]
        self.assertGreater(len(fine), 150)                           # the pool was given back: RGB again

    def test_inactive_buffer_counts_and_is_bounded(self):
        self.rainbow(800, ch=2)
        names = {t for t, _n in self.ch[2].new_tags}
        self.assertLessEqual(len(names), am.TAGS_MAX + am.COARSE_MAX + 1)
        self.rainbow(300, ch=1)                                       # window: the buffer stays live
        self.assertTrue(names & self.f._live_ansi_tags())
        self.gui.channel_index = 2
        self.f.update_qso_Vars()
        self.assertEqual(self.f._qso_txt.get('1.0', 'end-1c').count('#'), 800)


class TestOlderTags(Case):
    def test_stored_qso_of_the_older_version(self):
        ch = self.ch[2]
        ch.output_win = 'abc\n'
        ch.output_win_tags = {BASE: ('1.0', '1.1'), f'{BASE}~a1..1': ('1.1', '1.2'), f'{BASE}~a.4.0': ('1.2', '1.3')}
        self.gui.channel_index = 2
        self.f.update_qso_Vars()
        self.assertEqual(self.f._qso_txt.tag_cget(f'{BASE}~a1..1', 'foreground'), am.PALETTE[1])
        self.assertTrue(self.f._qso_txt.tag_cget(f'{BASE}~a1..1', 'font'))
        self.assertEqual(self.f._qso_txt.tag_cget(f'{BASE}~a.4.0', 'background'), am.PALETTE[4])


if __name__ == '__main__':
    unittest.main()
