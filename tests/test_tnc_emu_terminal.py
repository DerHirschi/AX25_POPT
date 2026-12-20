"""DEV-TNC T1: minimal TF terminal mode of the TNC2 emulator (lines, ESC commands, mode switches)."""
import unittest

from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST, MODE_TERMINAL, MODE_KISS
from ax25.ax25_ports.tnc_emu.tf_text import EV_CONNECTED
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


if __name__ == '__main__':
    unittest.main()
