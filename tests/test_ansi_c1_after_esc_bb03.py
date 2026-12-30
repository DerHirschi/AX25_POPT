"""
BB-03 (TESTWACHE blackbox, KOORDINATION>CORE-258): AnsiStrip(utf8=True) / strip_ansi_bytes let a C1 control in its
UTF-8 form through when an ESC came before it:
  1b c2 9b 33 31 6d  ->  c2 9b 33 31 6d   the byte that ended the broken ESC went out raw, without the C2 check
  c2 1b 85           ->  c2 85            the C2 went out alone, the removed ESC joined it with the byte after it
Now the check holds after every state and a C2 without a continuation byte goes: no output has ESC or C2 80..9F,
fed whole or in pieces. Characters (C2 A0..BF, other UTF-8) stay. No Tk.
"""
import random
import unittest

from fnc.ansi_strip import AnsiStrip, strip_ansi_bytes


def pieces(data, step, utf8=True):
    st = AnsiStrip(utf8=utf8)
    out = b''.join(st.feed(data[i:i + step]) for i in range(0, len(data), step))
    return out + st.flush()


def c1_at(out):
    return [i for i in range(len(out) - 1) if out[i] == 0xC2 and 0x80 <= out[i + 1] <= 0x9F]


class TestReported(unittest.TestCase):
    CASES = (b'\x1b\xc2\x9b31m', b'\xc2\x1b\x85', b'A\xc2\x1b[\xc2\x85B', b'\x1b(\xc2\x90x', b'\x1b]t\x1b\xc2\x9c')

    def test_the_two_sequences(self):
        self.assertEqual(strip_ansi_bytes(b'\x1b\xc2\x9b31m', True), b'31m')
        self.assertEqual(strip_ansi_bytes(b'\xc2\x1b\x85', True), b'\x85')

    def test_no_c1_and_no_esc_whole_and_in_pieces(self):
        for data in self.CASES:
            for step in (1, 2, 3, len(data)):
                with self.subTest(data=data, step=step):
                    for out in (pieces(data, step), strip_ansi_bytes(data, True)):
                        self.assertNotIn(b'\x1b', out)
                        self.assertEqual(c1_at(out), [], out)


class TestCharactersStay(unittest.TestCase):
    def test_utf8_text(self):
        text = 'Grüße – © ½ ¿ € 日本  '.encode('utf-8')
        self.assertEqual(strip_ansi_bytes(text, True), text)
        self.assertEqual(pieces(text, 1), text)

    def test_ansi_around_utf8_text(self):
        self.assertEqual(strip_ansi_bytes('\x1b[1m©\x1b[0m ¿'.encode('utf-8'), True), '© ¿'.encode('utf-8'))

    def test_a_lone_c2_at_the_very_end_stays(self):
        self.assertEqual(strip_ansi_bytes(b'ab\xc2', True), b'ab\xc2')

    def test_c2_without_continuation_goes(self):
        self.assertEqual(strip_ansi_bytes(b'a\xc2b', True), b'ab')
        self.assertEqual(strip_ansi_bytes(b'\xc2\xc2\x9b\xc2\xa9', True), b'\xc2\xa9')

    def test_without_utf8_nothing_of_it(self):
        for data in (b'\xc2\x85', b'a\xc2b', b'\x1b\xc2\x9b'):
            with self.subTest(data=data):
                self.assertNotIn(b'\x1b', strip_ansi_bytes(data))
        self.assertEqual(strip_ansi_bytes(b'\xc2\x85a\xc2b'), b'\xc2\x85a\xc2b')     # CP437: letters
        self.assertEqual(strip_ansi_bytes(b'\x1b\xc2\x9b'), b'\xc2\x9b')            # as before, no C1 rule


class TestProperty(unittest.TestCase):
    """ random bytes from a small alphabet of the critical values: never ESC, never C2 80..9F """
    ALPHABET = bytes((0x1B, 0xC2, 0x80, 0x85, 0x9B, 0x9F, 0xA0, 0xBF, 0xC3, ord('['), ord(']'), ord('P'), ord('\\'),
                      ord('m'), ord('3'), ord(';'), 0x07, ord('('), ord('A'), 0x0D))

    def test_random(self):
        rnd = random.Random(258)
        for n in range(3000):
            data = bytes(rnd.choice(self.ALPHABET) for _ in range(rnd.randint(1, 24)))
            step = rnd.randint(1, 8)
            for out in (pieces(data, step), strip_ansi_bytes(data, True)):
                self.assertNotIn(b'\x1b', out, (n, data))
                self.assertEqual(c1_at(out), [], (n, data, out))


if __name__ == '__main__':
    unittest.main()
