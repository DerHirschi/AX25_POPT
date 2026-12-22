"""
Telnet bug hunt R42 (KOORDINATION, real clients): RFC 854 commands of a telnet client.
Before: IAC EC (erase character) and IAC EL (erase line) were ignored - 'ECHO abX<EC>c' echoed 'abXc', a line
erased with EL still ran. Now EC is a backspace, EL (and Ctrl-U) drops the
line typed so far. In binary mode (RFC 856) the data stays untouched.
Example values only.
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, LineEditor, IAC, EC, EL, AYT, WILL, DO

OPT_BINARY = 0


def lines_of(data: bytes):
    dec, ed = TelnetDecoder(), LineEditor()
    clean, answer = dec.feed(data)
    return ed.feed(clean), answer


class TestEcElAyt(unittest.TestCase):
    def test_erase_character(self):
        lines, _ = lines_of(b'ECHO abX' + bytes([IAC, EC]) + b'c\r\n')
        self.assertEqual(lines, [b'ECHO abc'])

    def test_erase_line(self):
        lines, _ = lines_of(b'D ALL' + bytes([IAC, EL]) + b'ECHO ok\r\n')
        self.assertEqual(lines, [b'ECHO ok'])

    def test_ctrl_u_from_a_raw_client(self):
        ed = LineEditor()
        self.assertEqual(ed.feed(b'wrong\x15right\r'), [b'right'])

    def test_erase_line_after_a_cut_line(self):
        ed = LineEditor(max_len=4)
        self.assertEqual(ed.feed(b'abcdefg\x15ok\r'), [b'ok'])

    def test_are_you_there_does_not_touch_the_line(self):
        lines, answer = lines_of(b'P' + bytes([IAC, AYT]) + b'\r\n')
        self.assertEqual(lines, [b'P'])
        self.assertIn(b'[Yes]', answer)          # answered since decision B (test_telnet_ayt_r42)

    def test_binary_mode_untouched(self):
        dec = TelnetDecoder()
        dec.allow_binary(True)
        dec.feed(bytes([IAC, WILL, OPT_BINARY, IAC, DO, OPT_BINARY]))
        self.assertTrue(dec.rx_binary)
        parts, _answer = dec.feed_parts(b'\x01' + bytes([IAC, EC, IAC, EL]) + b'\x02')
        self.assertEqual(b''.join(p for _b, p in parts), b'\x01\x02')


if __name__ == '__main__':
    unittest.main()
