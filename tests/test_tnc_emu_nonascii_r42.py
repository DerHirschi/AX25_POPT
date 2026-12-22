"""Fehlerjagd R42 B1 (DEV-TNC): non-ASCII bytes in TNC2 emulator commands.

chr(0xDF).upper() is 'SS' (two characters): the command dispatch crashed with a TypeError (no answer, the
rest of the read lost) and callsigns grew past six characters. Bytes are now capitalised as ASCII only.
"""
import unittest

from ax25.ax25_ports.tnc_emu.hostmode import build_block
from ax25.ax25_ports.tnc_emu.tfparse import Cursor, ascii_upper, ERROR
from tests.tnc_emu_fake import HostClient


class TestAsciiUpper(unittest.TestCase):
    def test_one_character_for_every_byte(self):
        for byte in range(256):
            self.assertEqual(len(ascii_upper(byte)), 1, byte)

    def test_only_a_to_z_change(self):
        self.assertEqual(ascii_upper(ord('c')), 'C')
        self.assertEqual(ascii_upper(ord('@')), '@')
        self.assertEqual(ascii_upper(0xDF), '\xdf')
        self.assertEqual(ascii_upper(0xE4), '\xe4')


class TestSharpS(unittest.TestCase):
    def setUp(self):
        self.c = HostClient()

    def test_command_0xdf_is_invalid_and_next_block_answered(self):
        answers = self.c.raw(build_block(0, True, b'\xdf') + build_block(0, True, b'V'))
        self.assertEqual(len(answers), 2, answers)
        self.assertEqual(answers[0][:2], (0, 2))
        self.assertTrue(answers[0][2].startswith(b'INVALID COMMAND'), answers[0])
        self.assertEqual(answers[1][1], 1)

    def test_every_high_byte_gets_one_answer(self):
        for byte in range(0x80, 0x100):
            answers = self.c.cmd(0, bytes([byte]))
            self.assertEqual(len(answers), 1, (byte, answers))
            self.assertEqual(answers[0][1], 2, (byte, answers))

    def test_extended_command_0xdf(self):
        self.assertEqual(len(self.c.cmd(0, b'@\xdf')), 1)

    def test_callsign_with_0xdf_is_refused(self):
        self.assertEqual(Cursor(b'MD1AB\xdf\xdf').get_call(False)[0], ERROR)
        self.assertEqual(self.c.one(0, b'I MD1\xdf\xdf\xdf'), (0, 2, b'INVALID CALLSIGN'))
        self.assertNotIn('SS', str(self.c.session.state.mycall))

    def test_connect_to_0xdf_call_is_refused(self):
        self.c.cmd(0, 'I MD1ABC')
        self.assertEqual(self.c.one(1, b'C MD2\xdf\xdf\xdf'), (1, 2, b'INVALID CALLSIGN'))
        self.assertFalse([c for c in self.c.adapter.calls if c[0] == 'connect'])

    def test_lower_case_still_works(self):
        self.assertEqual(self.c.one(0, 'v')[1], 1)
        self.c.cmd(0, 'i md1abc')
        self.assertEqual(self.c.session.state.mycall, 'MD1ABC')


if __name__ == '__main__':
    unittest.main()
