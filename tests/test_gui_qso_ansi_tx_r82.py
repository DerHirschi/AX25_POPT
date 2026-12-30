import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-2-161 addition (R82, user screenshot): the own TX echo in the QSO window showed '[32mgruen [39m'
as text - the receiving side was right. Real Tk text, fake root / connection (as test_gui_qso_ansi_ext_r82).

  * the TX echo goes through the same decoder, with a state of its own: an open colour in sending does not colour
    the reception, and the other way
  * with the time stamp (qso_timestamp): the stamp stays without colour, the colour of a line without reset goes
    on in the next line of the same stream (the part OHNE ABSCHLUSS of the user's test text)
  * the one channel switch ansi_opt for RX and TX; an inactive channel keeps the styled tags in its buffer
Without the fix the first test is red (the echo was inserted raw). Calls MD<n>xxx.
"""
import time
import unittest
from unittest import mock

from gui.guiMain.frames.qso_timestamp import Stamper
from gui.gui_classes.ansi_model import TAG_SEP, style_tag
from test_gui_qso_ansi_ext_r82 import BASE, Case, E

TX = 'TX-MD2ABC'
NOW = time.mktime((2026, 12, 30, 4, 5, 6, 0, 0, -1))


class TxCase(Case):
    def setUp(self):
        super().setUp()
        self.f._qso_txt.tag_config(TX, foreground='#e0e000', background='#101010')
        self.f.stamper = Stamper()
        patch = mock.patch('gui.guiMain.frames.qso_timestamp.now_text', return_value='04:05 ')
        patch.start()
        self.addCleanup(patch.stop)

    def tx(self, text, ch=1):
        self.conn.ch_index = ch
        self.f._update_qso_tx(self.conn, text.encode())

    def text(self):
        return self.f._qso_txt.get('1.0', 'end-1c')

    def styled(self, base):
        """ [(text, style tag)] of every combined tag on this base """
        out = []
        for tag in self.f._qso_txt.tag_names():
            if tag.startswith(base + TAG_SEP):
                ranges = self.f._qso_txt.tag_ranges(tag)
                for a, b in zip(ranges[0::2], ranges[1::2]):
                    out.append((self.f._qso_txt.get(a, b), tag))
        return sorted(out)

    def tag_at(self, index):
        return [t for t in self.f._qso_txt.tag_names(index) if TAG_SEP in t]


class TestTxEcho(TxCase):
    def test_echo_is_decoded(self):
        self.tx(f'{E}[32mgruen {E}[39mStandard\n')
        self.assertEqual(self.text(), 'gruen Standard\n')
        self.assertNotIn('[32m', self.text())
        self.assertEqual(self.styled(TX), [('gruen ', style_tag(TX, (2, None, 0)))])

    def test_ctrl_z_stays_visible(self):
        # GUI-307 (e585c6f2f, in the head): 0x1A in the echo shows as ^Z - kept with the decoder, ANSI on and off
        self.tx(f'{E}[32mEnde\x1a\n')
        self.ch[1].ansi_opt = False
        self.tx('aus\x1a\n')
        self.assertEqual(self.text(), 'Ende^Z\naus^Z\n')

    def test_tx_and_rx_states_apart(self):
        self.tx(f'{E}[31mrot ohne Reset\n')                # sending leaves red open
        self.rx('empfangen\n')
        self.tx('weiter\n')
        self.assertEqual(self.tag_at('2.2'), [])                                # reception not red
        self.assertEqual(self.tag_at('3.2'), [style_tag(TX, (1, None, 0))])     # the echo goes on in red
        self.rx(f'{E}[34mblau offen\n')
        self.tx('noch rot\n')
        self.assertEqual(self.tag_at('5.2'), [style_tag(TX, (1, None, 0))])     # not blue

    def test_switch_off_for_both(self):
        self.ch[1].ansi_opt = False
        self.tx(f'{E}[32mgruen\n')
        self.rx(f'{E}[33mgelb\n')
        self.assertEqual(self.styled(TX) + self.styled(BASE), [])
        self.assertNotIn(E, self.text())


class TestTxWithStamp(TxCase):
    def setUp(self):
        super().setUp()
        self.ch[1].timestamp_opt = True

    def test_stamp_plain_colour_goes_on(self):
        self.tx(f'{E}[31mrot ohne Reset\nweiter rot\n{E}[0mnormal\n')
        self.assertEqual(self.text(), '04:05 rot ohne Reset\n04:05 weiter rot\n04:05 normal\n')
        for line in (1, 2, 3):
            self.assertEqual(self.tag_at(f'{line}.1'), [], f'stamp of line {line} coloured')
        red = style_tag(TX, (1, None, 0))
        self.assertEqual((self.tag_at('1.7'), self.tag_at('2.7'), self.tag_at('3.7')), ([red], [red], []))

    def test_rx_stamp_plain_too(self):
        self.rx(f'{E}[32mgruen\nnoch gruen\n')
        green = style_tag(BASE, (2, None, 0))
        self.assertEqual((self.tag_at('2.1'), self.tag_at('2.7')), ([], [green]))

    def test_inactive_channel_keeps_the_styles(self):
        self.ch[2].timestamp_opt = True
        self.ch[2].ansi_opt = True
        self.tx(f'{E}[32mgruen\n', ch=2)
        self.assertEqual(self.ch[2].output_win, '04:05 gruen\n')
        self.assertEqual(self.ch[2].new_tags, [(TX, 6), (style_tag(TX, (2, None, 0)), 6)])
        self.assertEqual(self.text(), '')


if __name__ == '__main__':
    unittest.main()
