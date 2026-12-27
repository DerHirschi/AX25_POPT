"""R72 hunt (DEV-BBS), KOORDINATION F4: the subject of an imported mail in the charset of old box files.

Old box files (FBB / BayCom under DOS or Windows) are latin-1, CP437 or Windows-1252. The subject was read as
UTF-8 with bad bytes dropped: b'Gr\\xfc\\xdfe' became 'Gre'. Now (spec 2.): UTF-8 when valid, else lossless like
a received subject (subject_from_bytes); shown by display_text, forwarded with the bytes of the file. The head
(calls) stays as it was. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs import bbs_mail_import as imp
from bbs.bbs_charset import display_text, subject_to_bytes

CRLF = b'\r\n'
CASES = (                                   # raw subject line, as the user should see it
    (b'Gr\xfc\xdfe aus K\xf6ln', 'Grüße aus Köln'),             # latin-1
    (b'Gr\x81\xe1e aus K\x94ln', 'Grüße aus Köln'),             # CP437 (DOS box)
    (b'\x80 50 f\xfcr den OV', '€ 50 für den OV'),              # Windows-1252
    ('Grüße UTF-8'.encode(), 'Grüße UTF-8'),
    (b'Betreff', 'Betreff'),
)


def mails(subject: bytes, head=b'SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR'):
    got, error = imp._parse(head + CRLF + subject + CRLF + b'Hallo' + CRLF + b'/EX' + CRLF)
    assert not error, error
    return got


class TestSubject(unittest.TestCase):
    def test_shown_right_and_forwarded_as_the_file_had_it(self):
        for raw, shown in CASES:
            with self.subTest(raw=raw):
                [mail] = mails(raw)
                self.assertEqual(display_text(mail['subject']), shown)
                try:
                    raw.decode('UTF-8')
                except UnicodeDecodeError:          # not UTF-8: the forward sends the bytes of the file
                    self.assertEqual(subject_to_bytes(mail['subject']), raw)

    def test_valid_utf8_stays_text(self):
        [mail] = mails('Grüße'.encode())
        self.assertEqual(mail['subject'], 'Grüße')

    def test_title_line_of_the_header_is_the_file_bytes(self):
        """ with a moved R: block (r_header): the forward cuts the line off by subject_to_bytes (F3) """
        for raw, _shown in CASES[:3]:
            [mail] = mails(raw)
            self.assertEqual(imp.r_header(mail['subject'], [], 'A@B', 'C@D').split(CRLF)[0], raw)

    def test_head_still_drops_bad_bytes(self):
        [mail] = mails(b'Betreff', head=b'SP MD6\xffUSR < MD5USR')
        self.assertEqual(mail['receiver'], 'MD6USR')

    def test_empty_after_nothing_dropped(self):
        [mail] = mails(b'\xe4\xf6\xfc')
        self.assertEqual(display_text(mail['subject']), 'äöü')


if __name__ == '__main__':
    unittest.main()
