import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G8: ANSI colours in the QSO window (real Tk text, fake root/connection)."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.guiMain_ChVars import ChVars
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.gui_classes.ansi_model import PALETTE, TagBudget, style_tag, tag_options

E = '\x1b'


class QsoAnsiCase(unittest.TestCase):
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
        self.gui = SimpleNamespace(channel_index=1, text_size=11,
                                   get_ch_var=lambda ch_index=0: self.ch[ch_index or self.gui.channel_index])
        f = QsoFrame.__new__(QsoFrame)
        f._gui_root = self.gui
        f._qso_txt = tk.Text(self.root)
        f._scroller = mock.Mock(at_end=lambda: True)
        f._all_tag_calls = ['MD1TES']
        f._ansi_dec, f._ansi_tags, f._ansi_fonts = {}, set(), {}
        f._ansi_budget = TagBudget(live=f._live_ansi_tags)
        f._qso_txt.tag_config('RX-MD1TES', foreground='#123456', background='#000011')
        self.f = f
        self.conn = SimpleNamespace(user_db_ent=None, my_call_str='MD1TES', my_call='MD1TES', ch_index=1,
                                    to_call_str='TEST01')

    def rx(self, text, ch=1):
        self.conn.ch_index = ch
        self.f._update_qso_rx(self.conn, text.encode())

    def text(self):
        return self.f._qso_txt.get('1.0', 'end-1c')


class TestQsoAnsi(QsoAnsiCase):
    def test_off_is_unchanged(self):
        self.rx(f'a{E}[31mb\r\n')
        self.assertEqual(self.text(), 'a[31mb\n')                      # as before G8: only ESC removed
        self.assertEqual(self.f._qso_txt.tag_ranges('RX-MD1TES')[0].string, '1.0')

    def test_on_colours_and_bold(self):
        self.ch[1].ansi_opt = True
        self.rx(f'a{E}[1;31mred{E}[0mb{E}]0;x\x07\r\n')
        self.assertEqual(self.text(), 'aredb\n')
        tag = style_tag('RX-MD1TES', (1, None, True))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['1.1', '1.4'])
        self.assertEqual(self.f._qso_txt.tag_cget(tag, 'foreground'), PALETTE[1])
        self.assertEqual(self.f._qso_txt.tag_cget(tag, 'background'), '#000011')    # base background kept
        self.assertTrue(self.f._qso_txt.tag_cget(tag, 'font'))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges('RX-MD1TES')], ['1.0', '1.1', '1.4', '2.0'])

    def test_colour_over_packets_and_new_connection(self):
        self.ch[1].ansi_opt = True
        self.rx(f'{E}[32mx')
        self.rx('y')
        tag = style_tag('RX-MD1TES', (2, None, False))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['1.0', '1.2'])
        self.conn = SimpleNamespace(**vars(self.conn))                   # other connection on the channel
        self.rx('z')
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['1.0', '1.2'])

    def test_wrapping_keeps_tags(self):
        self.ch[1].ansi_opt = True
        word = 'w' * 50
        self.rx(f'{word} {E}[33m{word}{E}[0m end\n')
        lines = self.text().split('\n')
        self.assertEqual(lines[:3], [word, word + ' end', ''])
        tag = style_tag('RX-MD1TES', (3, None, False))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['2.0', '2.50'])

    def test_inactive_channel_buffer_and_restore(self):
        self.ch[2].ansi_opt = True
        self.rx(f'p{E}[34mq{E}[mr\n', ch=2)
        self.assertEqual(self.ch[2].output_win, 'pqr\n')
        self.assertEqual(self.ch[2].new_tags, [('RX-MD1TES', 1), (style_tag('RX-MD1TES', (4, None, False)), 1),
                                               ('RX-MD1TES', 2)])
        self.gui.channel_index = 2
        self.f.update_qso_Vars()
        tag = style_tag('RX-MD1TES', (4, None, False))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['1.1', '1.2'])
        # R82 MIN_CONTRAST 3.0: blue 34 on the near-black test background is replaced - the colour tag_options gives
        self.assertEqual(self.f._qso_txt.tag_cget(tag, 'foreground'),
                         tag_options((4, None, False), '#123456', '#000011')['foreground'])


class TestQsoAnsiAttacks(QsoAnsiCase):
    """SECURITY>GUI-2: nothing executed, nothing sent, text readable afterwards."""
    def setUp(self):
        super().setUp()
        self.ch[1].ansi_opt = True
        self.conn = mock.Mock(user_db_ent=None, my_call_str='MD1TES', my_call='MD1TES', ch_index=1,
                              to_call_str='TEST01')

    def check(self, payload, expected):
        self.rx(payload)
        self.assertEqual(self.text(), expected)
        self.assertEqual(self.conn.method_calls, [])                    # nothing sent / called back

    def test_osc52_clipboard(self):
        self.root.clipboard_clear()
        self.root.clipboard_append('before')
        self.check(f'a{E}]52;c;cm0gLXJmIH4={chr(7)}b\n', 'ab\n')
        self.assertEqual(self.root.clipboard_get(), 'before')

    def test_osc8_link(self):
        self.check(f'{E}]8;;http://example.invalid/{E}\\click{E}]8;;{E}\\ ok\n', 'click ok\n')

    def test_dsr(self):
        self.check(f'x{E}[6ny{E}[5n\x9b6nz\n', 'xyz\n')

    def test_long_csi_readable(self):
        self.rx(f'a{E}[' + '9;' * 200 + 'mb\nnext line\n')
        self.assertNotIn(E, self.text())
        self.assertTrue(self.text().endswith('b\nnext line\n'))
        self.assertEqual(self.conn.method_calls, [])


class TestQsoAnsiReset(QsoAnsiCase):
    def test_switch_off_clears_half_sequence(self):
        self.ch[1].ansi_opt = True
        self.rx(f'a{E}[3')                                              # half colour sequence
        self.f.reset_ansi(1)
        self.rx('1mX')
        self.assertEqual(self.text(), 'a1mX')                            # not coloured by the old half

    def test_new_connection_fresh_state(self):
        class Conn:                                                      # weak-referenceable like the real one
            user_db_ent = None
            my_call_str = my_call = 'MD1TES'
            ch_index = 1
            to_call_str = 'TEST01'
        self.ch[1].ansi_opt = True
        self.conn = Conn()
        self.rx(f'{E}[31mred')
        del self.conn
        import gc
        gc.collect()
        self.conn = Conn()
        self.rx('plain')
        tag = style_tag('RX-MD1TES', (1, None, False))
        self.assertEqual([str(i) for i in self.f._qso_txt.tag_ranges(tag)], ['1.0', '1.3'])


if __name__ == '__main__':
    unittest.main()
