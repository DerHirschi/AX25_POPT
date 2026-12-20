"""DEV-TNC T1: minimal TF terminal mode of the TNC2 emulator (lines, ESC commands, mode switches)."""
import unittest

from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST, MODE_TERMINAL, MODE_KISS
from ax25.ax25_ports.tnc_emu.tf_text import EV_CONNECTED, stamp_text
from tests.tnc_emu_fake import FakeAdapter, FIXED_TS


class FakeKiss:
    def __init__(self):
        self.data = b''

    def feed(self, data):
        self.data += data


class TestTerminal(unittest.TestCase):
    def setUp(self):
        self.a = FakeAdapter()
        self.s = TncSession(self.a, {'channels': 4, 'mycalls': ['MD1ABC']}, clock=lambda: FIXED_TS)
        self.s.client_connected(True)
        self.s.take_output()

    def run_line(self, raw: bytes) -> bytes:
        self.s.feed(raw)
        return self.s.take_output()

    def test_command_with_value(self):
        self.assertEqual(self.run_line(b'\x1bT\r'), b'*T\r\n* 25 *\r\n')

    def test_error_has_bel(self):
        self.assertEqual(self.run_line(b'\x1bT 99\r'), b'*T 99\r\n* INVALID VALUE: 99 *\x07\r\n')

    def test_no_echo_with_e0(self):
        self.run_line(b'\x1bE 0\r')
        self.assertEqual(self.run_line(b'\x1bT\r'), b'* 25 *\r\n')

    def test_backspace_and_cancel(self):
        out = self.run_line(b'\x1bTX\x08\r')
        self.assertTrue(out.endswith(b'* 25 *\r\n'))
        self.assertIn(b'\x08 \x08', out)
        self.assertTrue(self.run_line(b'\x1bT 99\x18\x1bO\r').endswith(b'*O\r\n* 2 *\r\n'))

    def test_ctrl_q_x_esc_jhost1(self):
        self.run_line(b'\x11\x18\x1bJHOST1\r')
        self.assertEqual(self.s.mode, MODE_HOST)

    def test_kiss_without_handler_refused(self):
        out = self.run_line(b'\x11\x18\x1b@K\r')
        self.assertIn(b'INVALID EXTENDED COMMAND: K', out)
        self.assertEqual(self.s.mode, MODE_TERMINAL)

    def test_kiss_with_handler(self):
        kiss = FakeKiss()
        s = TncSession(FakeAdapter(), kiss_handler=kiss)
        s.client_connected(True)
        s.feed(b'\x11\x18\x1b@K\r\xc0\x00ab\xc0')
        self.assertEqual(s.mode, MODE_KISS)
        self.assertEqual(kiss.data, b'\xc0\x00ab\xc0')
        s.leave_kiss()
        self.assertEqual(s.mode, MODE_TERMINAL)

    def test_line_too_long(self):
        out = self.run_line(b'a' * 300)
        self.assertEqual(out.count(b'\x07'), 300 - 255)

    def test_data_line_to_ch0_is_ui(self):
        self.assertIn(b'NO SOURCE CALLSIGN', self.run_line(b'hello\r'))
        self.run_line(b'\x1bI MD1ABC\r')
        self.run_line(b'hello\r')
        self.assertEqual(self.a.ui, [('MD1ABC', 'CQ', [], b'hello\r')])

    def test_selected_channel_output(self):
        self.run_line(b'\x1bI MD1ABC\r')
        self.s.on_link_event(2, EV_CONNECTED, 'MD2XYZ')
        self.s.on_rx_data(2, b'line\r')
        self.assertEqual(self.s.take_output(), b'')         # channel 2 not selected
        self.assertIn(b'* 0 *', self.run_line(b'\x1bS\r'))
        out = self.run_line(b'\x1bS 2\r')
        self.assertIn(b'\r\n* (2) CONNECTED to MD2XYZ *\x07\r\n', out)
        self.assertTrue(out.endswith(b'line\r\n'))           # A = 1: LF after CR
        self.s.on_rx_data(2, b'more')
        self.assertEqual(self.s.take_output(), b'more')
        self.run_line(b'answer\r')
        self.assertEqual(self.a.sent, [(2, b'answer\r')])

    def test_list(self):
        self.run_line(b'\x1bE0\r')
        out = self.run_line(b'\x1bL\r')
        self.assertTrue(out.startswith(b'+(0) CQ\r\n (1) \r\n'))
        self.assertEqual(self.run_line(b'\x1bL 9\r'), b'* INVALID VALUE: 9 *\x07\r\n')

    def test_monitor_in_terminal(self):
        self.run_line(b'\x1bM U\r')
        self.s.on_monitor('U', ['MD1ABC'], 'fm MD1ABC to CQ ctl UI^ pid F0', b'beacon')
        self.assertEqual(self.s.take_output(), b'fm MD1ABC to CQ ctl UI^ pid F0\r\nbeacon\r\n')

    def test_ctext_disconnect_u2(self):
        self.run_line(b'\x1bU 2 Hi\r')
        ch = self.s.incoming_connect('MD1ABC', 'MD2XYZ')
        self.s.on_link_event(ch, EV_CONNECTED, 'MD2XYZ')
        self.s.on_rx_data(ch, b'//Q\r')
        self.assertEqual(self.a.calls[-1], ('disconnect', ch))

    def test_qres_signon(self):
        out = self.run_line(b'\x1bQRES\r')
        self.assertIn(b'PoPT TNC2-Emulator', out)
        self.assertEqual(self.a.resets, 1)

    def test_g_invalid_in_terminal(self):
        self.assertIn(b'INVALID COMMAND: G', self.run_line(b'\x1bG\r'))


class TestTerminalT2(unittest.TestCase):
    """ DEV-TNC T2: line editor details, flow control, channel selection, stamps. """

    def setUp(self):
        self.a = FakeAdapter()
        self.s = TncSession(self.a, {'channels': 4}, clock=lambda: FIXED_TS)
        self.s.client_connected(True)
        self.s.take_output()
        self.feed(b'\x1bI MD1ABC\r')

    def feed(self, raw: bytes) -> bytes:
        self.s.feed(raw)
        return self.s.take_output()

    def connect_ch(self, n=1, call='MD2XYZ'):
        self.s.on_link_event(n, EV_CONNECTED, call)

    def test_ctrl_r_parks_and_restores_line(self):
        self.assertEqual(self.feed(b'hel'), b'hel')
        self.assertEqual(self.feed(b'\x12'), b'\r\n')
        self.assertEqual(self.feed(b'xyz'), b'')                 # ignored while parked
        self.assertEqual(self.feed(b'\x12'), b'hel')
        self.feed(b'lo\r')
        self.assertEqual(self.a.ui[-1][3], b'hello\r')

    def test_ctrl_r_shows_output_held_by_z_flow(self):
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.feed(b'\x1bZ 1\r')
        self.feed(b'typ')
        self.s.on_rx_data(1, b'rx')
        self.assertEqual(self.s.take_output(), b'')              # flow: no output while typing
        out = self.feed(b'\x12')
        self.assertIn(b'rx', out)
        self.assertEqual(self.feed(b'\x12'), b'typ')

    def test_ctrl_r_restores_command_line(self):
        self.feed(b'\x1bT')
        self.feed(b'\x12')
        self.assertEqual(self.feed(b'\x12'), b'*T')
        self.assertIn(b'* 25 *', self.feed(b'\r'))

    def test_xoff_xon(self):
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.s.take_output()
        self.feed(b'\x13')
        self.s.on_rx_data(1, b'one')
        self.assertEqual(self.s.take_output(), b'')
        self.assertEqual(self.feed(b'\x11'), b'one')

    def test_xoff_ignored_without_z_bit1(self):
        self.feed(b'\x1bZ 1\r')
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.s.take_output()
        self.feed(b'\x13')
        self.s.on_rx_data(1, b'one')
        self.assertEqual(self.s.take_output(), b'one')

    def test_xon_xoff_not_in_line(self):
        self.feed(b'a\x13\x11b\r')
        self.assertEqual(self.a.ui[-1][3], b'ab\r')

    def test_z0_output_while_typing(self):
        self.feed(b'\x1bZ 0\r')
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.s.take_output()
        self.feed(b'typ')
        self.s.on_rx_data(1, b'rx')
        self.assertEqual(self.s.take_output(), b'rx')

    def test_echo_of_control_chars_and_lf(self):
        self.assertEqual(self.feed(b'a\x01\x07\t\n'), b'a.\x07\t.')

    def test_esc_inside_line_is_data(self):
        self.feed(b'a\x1bb\r')
        self.assertEqual(self.a.ui[-1][3], b'a\x1bb\r')

    def test_a0_no_lf(self):
        self.feed(b'\x1bA 0\r')
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.s.take_output()
        self.s.on_rx_data(1, b'a\rb\r')
        self.assertEqual(self.s.take_output(), b'a\rb\r')

    def test_status_stamp_k1(self):
        self.feed(b'\x1bK 1\r')
        self.feed(b'\x1bS 2\r')
        self.connect_ch(2)
        out = self.s.take_output()
        self.assertEqual(out, b'\r\n* (2) CONNECTED to MD2XYZ - ' + stamp_text(FIXED_TS).encode() + b' *\x07\r\n')

    def test_other_channel_waits_until_selected(self):
        self.connect_ch(3)
        self.s.on_rx_data(3, b'x')
        self.assertEqual(self.s.take_output(), b'')
        self.feed(b'\x1bE 0\r')
        out = self.feed(b'\x1bL 3\r')
        self.assertIn(b' (3) MD2XYZ\r\n      receive 2', out)
        self.assertIn(b'CONNECTED to MD2XYZ', self.feed(b'\x1bS 3\r'))

    def test_connect_request_shown_at_once(self):
        self.feed(b'\x1bY 0\r')
        self.assertEqual(self.s.incoming_connect('MD1ABC', 'MD2XYZ'), 0)
        self.assertEqual(self.s.take_output(), b'\r\n* CONNECT REQUEST fm MD2XYZ *\x07\r\n')

    def test_monitor_hidden_while_selected_channel_connected(self):
        self.feed(b'\x1bM U\r')
        self.feed(b'\x1bS 1\r')
        self.connect_ch()
        self.s.take_output()
        self.s.on_monitor('U', ['MD5AAA'], 'hdr', b'i')
        self.assertEqual(self.s.take_output(), b'')
        self.feed(b'\x1bM UC\r')
        self.s.on_monitor('U', ['MD5AAA'], 'hdr', b'i')
        self.assertEqual(self.s.take_output(), b'hdr\r\ni\r\n')

    def test_s_invalid_value(self):
        self.assertIn(b'INVALID VALUE: 5', self.feed(b'\x1bS 5\r'))

    def test_data_on_free_channel_dropped(self):
        self.feed(b'\x1bS 2\r')
        self.assertEqual(self.feed(b'x\r'), b'x\r\n')
        self.assertEqual(self.a.sent, [])


if __name__ == '__main__':
    unittest.main()
