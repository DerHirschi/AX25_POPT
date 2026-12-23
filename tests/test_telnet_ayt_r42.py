"""
Telnet R42, KOORDINATION decision B: IAC AYT ('Are You There', RFC 854, BSD telnet 'send ayt') gets the
visible answer '[Yes]' - at most one per second, so a flood of AYT does not turn into a flood of output.
Before: no answer (R40 hardening). The answer works in the login and online, in text and binary mode.
"""
import unittest

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_ports.telnet.telnet_proto import TelnetDecoder, IAC, AYT, AYT_MIN_GAP

AYT_BYTES = bytes((IAC, AYT))


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class TestAyt(unittest.TestCase):
    def test_answer(self):
        clean, answer = TelnetDecoder().feed(b'ab' + AYT_BYTES + b'c')
        self.assertEqual(clean, b'abc')
        self.assertEqual(answer, b'\r\n[Yes]\r\n')

    def test_throttled_to_one_per_second(self):
        clock = Clock()
        dec = TelnetDecoder(clock=clock)
        _clean, answer = dec.feed(AYT_BYTES * 500)
        self.assertEqual(answer.count(b'[Yes]'), 1)
        clock.now += AYT_MIN_GAP / 2
        self.assertEqual(dec.feed(AYT_BYTES)[1], b'')
        clock.now += AYT_MIN_GAP
        self.assertEqual(dec.feed(AYT_BYTES)[1].count(b'[Yes]'), 1)

    def test_split_over_two_chunks(self):
        dec = TelnetDecoder()
        self.assertEqual(dec.feed(bytes((IAC,))), (b'', b''))
        self.assertEqual(dec.feed(bytes((AYT,)) + b'x'), (b'x', b'\r\n[Yes]\r\n'))

    def test_escaped_ff_is_data_not_ayt(self):
        self.assertEqual(TelnetDecoder().feed(bytes((IAC, IAC, AYT))), (bytes((0xFF, AYT)), b''))


if __name__ == '__main__':
    unittest.main()
