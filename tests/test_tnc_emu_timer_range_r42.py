"""KOORDINATION>TNC-22 D5 (DEV-TNC): @T2/@T3 of the TNC2 emulator.

Unit 10 ms like TF (defaults 150 = 1.5 s, 18000 = 3 min). Before, '@T2 x' set 0 and any size was taken. Now a value
that is no number or above a 16-bit word gives INVALID VALUE and the old value stays. Counter checks: valid
values are set and read back, the query without a value answers the current one.
"""
import unittest

from ax25.ax25_ports.tnc_emu.commands import TIMER_MAX
from tests.tnc_emu_fake import HostClient


class TestTimerRange(unittest.TestCase):
    def setUp(self):
        self.c = HostClient()

    def value(self, key):
        return self.c.session.state.v[key]

    def test_defaults_and_query(self):
        self.assertEqual(self.c.one(0, '@T2'), (0, 1, b'150'))
        self.assertEqual(self.c.one(0, '@T3'), (0, 1, b'18000'))
        self.assertEqual(self.c.one(0, '@T3   ')[1], 1)

    def test_valid_values(self):
        for key in ('@T2', '@T3'):
            for value in (0, 1, 500, TIMER_MAX):
                self.assertEqual(self.c.one(0, f'{key} {value}')[1], 0, (key, value))
                self.assertEqual(self.value(key), value)
        self.assertEqual(self.c.one(0, '@t3 300')[1], 0)        # lower case like every command
        self.assertEqual(self.value('@T3'), 300)

    def test_not_a_number_keeps_the_value(self):
        for text in ('@T2 x', '@T2 -5', '@T3 abc', '@T3 \xe4'):
            key = text[:3]
            before = self.value(key)
            answer = self.c.one(0, text.encode('latin-1'))
            self.assertEqual(answer[1], 2, (text, answer))
            self.assertTrue(answer[2].startswith(b'INVALID VALUE: '), answer)
            self.assertEqual(self.value(key), before, text)

    def test_too_big_keeps_the_value(self):
        answer = self.c.one(0, f'@T3 {TIMER_MAX + 1}')
        self.assertEqual(answer, (0, 2, f'INVALID VALUE: {TIMER_MAX + 1}'.encode()))
        self.assertEqual(self.value('@T3'), 18000)

    def test_error_text_is_short_and_ascii(self):
        answer = self.c.one(0, b'@T2 \xe4\xf6' + b'y' * 40)
        self.assertTrue(len(answer[2]) <= len(b'INVALID VALUE: ') + 12, answer)
        answer[2].decode('ascii')


if __name__ == '__main__':
    unittest.main()
