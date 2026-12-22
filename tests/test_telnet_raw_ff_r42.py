"""
Telnet bug hunt R42 (KOORDINATION, real clients, character sets): a raw client (nc, socat) that types Latin-1
'y diaeresis' (0xFF) does not double it. Before: the decoder took 0xFF as IAC and dropped it together with the
next byte ('Gr\\xfc\\xdfe \\xff \\xe9' -> 'Gr\\xfc\\xdfe \\xe9'). Now IAC followed by a byte that is no telnet command
(RFC 854: 240..255) keeps both as data. Real telnet commands and IAC IAC are unchanged.
"""
import unittest

from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, IAC, NOP, DO

LATIN1 = 'Grüße ÿ é ÿ'.encode('latin-1')


class TestRawFF(unittest.TestCase):
    def test_raw_latin1_ff_kept(self):
        self.assertEqual(TelnetDecoder().feed(b'ECHO ' + LATIN1 + b'\r\n'), (b'ECHO ' + LATIN1 + b'\r\n', b''))

    def test_split_after_ff(self):
        dec = TelnetDecoder()
        self.assertEqual(dec.feed(b'a\xff'), (b'a', b''))
        self.assertEqual(dec.feed(b'b'), (b'\xffb', b''))

    def test_telnet_commands_unchanged(self):
        self.assertEqual(TelnetDecoder().feed(bytes((IAC, IAC)) + b'x' + bytes((IAC, NOP)) + b'y'), (b'\xffxy', b''))
        _clean, answer = TelnetDecoder().feed(bytes((IAC, DO, 99)))
        self.assertTrue(answer)


if __name__ == '__main__':
    unittest.main()
