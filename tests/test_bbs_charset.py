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


class TestCp1252(unittest.TestCase):
    """ R42 BBS hunt: bytes 0x80-0x9F were always CP437; a Windows text (cp1252) with '€' became 'Ç ... ⁿ' """

    def test_windows_text_with_euro(self):
        for text in ('Preis 5 € für Öl', 'Grüße äöü ÄÖÜ €'):       # a lone 0x80 (Ç or €) stays CP437
            self.assertEqual(display_text(text.encode('cp1252')), text)

    def test_dos_text_stays_cp437(self):
        for text in ('Grüße äöü ÄÖÜ', 'Größe Bäume Öfen', 'Bäume ö', 'é à ç'):
            self.assertEqual(display_text(text.encode('cp437')), text)

    def test_byte_not_in_cp1252_is_cp437(self):
        self.assertEqual(display_text('ü'.encode('cp437')), 'ü')         # 0x81: no char in cp1252

    def test_stored_subject_str(self):
        """ a received subject is stored latin-1 decoded: the same guess on the stored str """
        raw = 'Preis 5 € für Öl'.encode('cp1252')
        self.assertEqual(display_text(raw.decode('latin-1')), 'Preis 5 € für Öl')


class TestUtf8Cut(unittest.TestCase):
    """ R42 BBS hunt: the FA title is cut to 80 bytes; inside a UTF-8 char the whole title was shown as latin-1 """

    def test_cut_at_char_boundary(self):
        from bbs.bbs_charset import cut_bytes
        raw = ('x' * 79 + 'ü€').encode('utf-8')
        self.assertEqual(cut_bytes(raw, 80), b'x' * 79)
        self.assertEqual(cut_bytes(('x' * 77 + '€').encode('utf-8'), 80), ('x' * 77 + '€').encode('utf-8'))
        self.assertEqual(cut_bytes(('x' * 78 + '€y').encode('utf-8'), 80), b'x' * 78)
        self.assertEqual(cut_bytes(b'abc', 80), b'abc')

    def test_latin1_cut_per_byte(self):
        from bbs.bbs_charset import cut_bytes
        raw = ('x' * 79 + 'üä').encode('latin-1')
        self.assertEqual(cut_bytes(raw, 80), raw[:80])

    def test_header_title_stays_utf8(self):
        title = ('Grüße ' * 9 + 'xxxxxxxü Ende').encode('utf-8').decode('latin-1')   # byte 80 inside 'ü'
        header = create_bin_mail_header(title)
        got = bytes(header[2:2 + header[1] - 3])
        self.assertLessEqual(len(got), SUBJECT_MAX_BIN)
        got.decode('utf-8')                                              # raises if cut inside a char

    def test_display_of_a_title_cut_by_a_foreign_box(self):
        raw = ('Grüße ' * 9 + 'xxxxxxxü Ende').encode('utf-8')[:80]           # ends inside 'ü'
        self.assertEqual(raw[-1], 0xC3)
        shown = display_text(raw)
        self.assertTrue(shown.startswith('Grüße Grüße'), shown)
        self.assertNotIn('Ã', shown)

    def test_broken_utf8_in_the_middle_not_hidden(self):
        raw = b'Gr\xc3 \xc3\xbc'                     # bad sequence inside: not UTF-8, old guess
        self.assertEqual(display_text(raw), raw.decode('latin-1'))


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
