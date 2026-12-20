""" B0.11 / decision B3 (a), O18: subjects are stored byte exact, sent unchanged, shown in a guessed charset. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_charset import subject_from_bytes, subject_to_bytes, display_text, SUBJECT_MAX_BIN
from bbs.bbs_fnc import create_bin_mail_header

CP437 = b'Sch\x94nen 2. Advent'          # CP437 oe (FBB)
LATIN1 = b'Gr\xfc\xdfe aus M\xfcnchen'   # latin-1
UTF8 = 'Grüße aus München'.encode('utf-8')


class TestRoundTrip(unittest.TestCase):

    def test_received_bytes_come_back_unchanged(self):
        for raw in (CP437, LATIN1, UTF8, b'plain ascii', bytes(range(256))):
            self.assertEqual(raw, subject_to_bytes(subject_from_bytes(raw)))

    def test_own_subject(self):
        self.assertEqual(b'Gr\xfc\xdfe', subject_to_bytes('Grüße'))
        self.assertEqual(b'5 ?', subject_to_bytes('5 €'))

    def test_bytes_pass(self):
        self.assertEqual(b'x', subject_to_bytes(b'x'))


class TestDisplay(unittest.TestCase):

    def test_ascii(self):
        self.assertEqual('Hallo', display_text(subject_from_bytes(b'Hallo')))

    def test_utf8(self):
        self.assertEqual('Grüße aus München', display_text(subject_from_bytes(UTF8)))

    def test_cp437(self):
        self.assertEqual('Schönen 2. Advent', display_text(subject_from_bytes(CP437)))

    def test_latin1(self):
        self.assertEqual('Grüße aus München', display_text(subject_from_bytes(LATIN1)))

    def test_own_unicode(self):
        self.assertEqual('5 €', display_text('5 €'))
        self.assertEqual('Grüße', display_text('Grüße'))

    def test_other_types(self):
        self.assertEqual('12', display_text(12))
        self.assertEqual('Schönen 2. Advent', display_text(CP437))


class TestBinHeader(unittest.TestCase):
    """ O18: an umlaut in the title raised UnicodeEncodeError, the mail was never sent binary. """

    def test_umlaut_title(self):
        header = create_bin_mail_header('Grüße', '0')
        self.assertIn(b'Gr\xfc\xdfe\x00', header)

    def test_received_title_unchanged(self):
        header = create_bin_mail_header(subject_from_bytes(CP437), '0')
        self.assertIn(CP437 + b'\x00', header)

    def test_title_cut_to_80(self):
        header = create_bin_mail_header('x' * 200, '0')
        self.assertEqual(SUBJECT_MAX_BIN + 3, header[1])


if __name__ == '__main__':
    unittest.main()
