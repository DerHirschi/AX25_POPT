"""R42 BBS hunt: reading a mail in the CLI (R) decoded its text with the user's encoding (default UTF-8,
'ignore'); the umlauts of a CP437/latin-1/cp1252 mail from another box were dropped. cliBOX.body_text keeps a
text that is valid in the user's encoding and guesses the charset of the others like the subject."""
import cli  # noqa: F401  (import order)
import unittest

from cli.cli_frontends.cliBOX import body_text

TEXT = 'Grüße äöü ÄÖÜ\rStraße Öfen\r'


class BodyText(unittest.TestCase):

    def test_utf8_user_reads_other_charsets(self):
        for enc in ('utf-8', 'cp437', 'latin-1'):
            with self.subTest(enc=enc):
                self.assertEqual(body_text(TEXT.encode(enc), 'UTF-8'), TEXT)

    def test_cp1252_with_euro(self):
        text = 'Preis 5 € für Öl\r'
        self.assertEqual(body_text(text.encode('cp1252'), 'UTF-8'), text)

    def test_single_byte_user_unchanged(self):
        """ a user with a one-byte charset gets the bytes as before (his terminal shows them) """
        raw = TEXT.encode('cp437')
        self.assertEqual(body_text(raw, 'CP437').encode('CP437'), raw)
        raw = TEXT.encode('utf-8')
        self.assertEqual(body_text(raw, 'latin-1').encode('latin-1'), raw)

    def test_ascii_and_empty(self):
        self.assertEqual(body_text(b'hello\r', 'UTF-8'), 'hello\r')
        self.assertEqual(body_text(b'', 'UTF-8'), '')
        self.assertEqual(body_text(None, 'UTF-8'), '')

    def test_unknown_user_encoding(self):
        self.assertEqual(body_text('Grüße'.encode('latin-1'), 'NO-SUCH-ENC'), 'Grüße')


if __name__ == '__main__':
    unittest.main()
