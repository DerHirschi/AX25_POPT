"""R72 hunt (DEV-BBS): an imported mail with an R: block and a subject outside ASCII.

bbs_mail_import.r_header wrote the title line as UTF-8; the forward cuts the title line off by
subject_to_bytes(subject) (latin-1, bbs_main, like bbs_fnc.build_msg_header writes it). For 'Grüße' the line was not
found: it stayed in the sent text above the R: lines, so the partner read no path (no loop check). Memory SQLite,
the real insert and add_local_msg_to_fwd_by_id. Calls MD<n>xxx, own box MD4BBS."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db

from bbs import bbs_mail_import as imp
from bbs.bbs_charset import display_text, subject_to_bytes
from bbs.bbs_fnc import find_eol, join_fwd_header_text
from bbs.bbs_main import BBS

CRLF = b'\r\n'
L1 = 'R:261226/0001Z @:MD1BBS.#HH.DEU.EU #:1001 $:1_MD1BBS'
SUBJECTS = ('Grüße aus Köln', 'Betreff', 'Ärger € ok')


def queued(db, subject):
    head = imp.r_header(subject, [L1.encode()], 'MD5USR@MD1BBS.#HH.DEU.EU', 'MD6USR@MD7BBS.#HH.DEU.EU')
    msg = b'Hallo\r'
    mid = db.bbs_insert_new_msg({'sender': 'MD5USR', 'sender_bbs': 'MD1BBS.#HH.DEU.EU', 'receiver': 'MD6USR',
                                 'recipient_bbs': 'MD7BBS.#HH.DEU.EU', 'subject': subject, 'msg': msg,
                                 'message_size': len(msg), 'message_type': 'P', 'header': head})
    b = BBS.__new__(BBS)
    b._logTag = 'T '
    b._db = db
    b._own_bbs_address = 'MD4BBS.#HH.DEU.EU'
    b._new_own_bid = lambda _mid: 'A1MD4BBS'
    b._check_cc_tab = mock.Mock()
    b._build_new_fwd_Q = mock.Mock()
    got = []
    db.bbs_insert_local_msg_to_fwd = lambda m: got.append(dict(m)) or True
    assert b.add_local_msg_to_fwd_by_id(mid, fwd_bbs_call='MD3BBS')
    return got[0]


class TestTitleLine(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')

    def test_title_line_as_the_forward_cuts_it(self):
        for subject in SUBJECTS:
            with self.subTest(subject=subject):
                out = queued(self.db, subject)
                self.assertEqual(bytes(out['header']).split(CRLF)[0], subject_to_bytes(subject))

    def test_sent_text_starts_with_the_r_lines(self):
        """ the two lines of the send (bbs_main, text mode): title off the header, header + blank line + text """
        for subject in SUBJECTS:
            with self.subTest(subject=subject):
                header = bytes(queued(self.db, subject)['header'])
                header = header.replace(subject_to_bytes(subject) + find_eol(header), b'')
                content = join_fwd_header_text(header, b'Hallo\r')
                first = content.split(CRLF)[:2]
                self.assertIn(b'@:MD4BBS.#HH.DEU.EU', first[0])     # our line, then the moved one
                self.assertEqual(first[1], L1.encode())
                self.assertNotIn(subject_to_bytes(subject), content.split(b'From:')[0])

    def test_title_still_shows_right(self):
        self.assertEqual(display_text(imp.r_header('Grüße', [], 'A@B', 'C@D').split(CRLF)[0]), 'Grüße')


if __name__ == '__main__':
    unittest.main()
