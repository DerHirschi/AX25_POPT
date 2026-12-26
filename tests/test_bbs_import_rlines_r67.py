"""KOORDINATION>BBS-151 (1), doc/protokolle/bbs_forward.md 3.15: the R: block of an imported mail is stored as the
header of the out row (memory SQLite, the real insert) and goes out below our R: line; its lines are the path of
the mail (path check), also though the out table has no path column. The spec tests of DEV-Testwache are in
tests/test_proto_bbs_import_rlines_tw.py. Calls MD<n>xxx, own box MD4BBS."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from db_fixtures import make_memory_db

from bbs import bbs_mail_import as imp
from bbs.bbs_fnc import get_pathlist_fm_header
from bbs.bbs_main import BBS

CRLF = b'\r\n'
L2 = 'R:261226/0102Z @:MD2BBS.#HH.DEU.EU #:1002 $:2_MD2BBS'
L1 = 'R:261226/0001Z @:MD1BBS.#HH.DEU.EU #:1001 $:1_MD1BBS'


def struc(header=None):
    msg = b'Hallo\r'
    s = {'sender': 'MD5USR', 'sender_bbs': 'MD1BBS.#HH.DEU.EU', 'receiver': 'MD6USR',
         'recipient_bbs': 'MD7BBS.#HH.DEU.EU', 'subject': 'Betreff', 'msg': msg, 'message_size': len(msg),
         'message_type': 'P'}
    if header is not None:
        s['header'] = header
    return s


def header():
    return imp.r_header('Betreff', [L2.encode(), L1.encode()], 'MD5USR@MD1BBS.#HH.DEU.EU',
                        'MD6USR@MD7BBS.#HH.DEU.EU')


class TestStore(unittest.TestCase):
    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('bbs')

    def test_header_stored_by_the_insert(self):
        mid = self.db.bbs_insert_new_msg(struc(header()))
        self.assertEqual(bytes(self.db.bbs_get_msg_fm_outTab_by_mid(mid)['header']), header())

    def test_other_mails_unchanged(self):
        for s in (struc(), struc(b'')):
            mid = self.db.bbs_insert_new_msg(s)
            self.assertIsNone(self.db.bbs_get_msg_fm_outTab_by_mid(mid)['header'])

    def test_queued_with_our_line_on_top_and_the_path(self):
        mid = self.db.bbs_insert_new_msg(struc(header()))
        b = BBS.__new__(BBS)
        b._logTag = 'T '
        b._db = self.db
        b._own_bbs_address = 'MD4BBS.#HH.DEU.EU'
        b._new_own_bid = lambda _mid: 'A1MD4BBS'
        b._check_cc_tab = mock.Mock()
        b._build_new_fwd_Q = mock.Mock()
        got = []
        self.db.bbs_insert_local_msg_to_fwd = lambda m: got.append(dict(m)) or True
        self.assertTrue(b.add_local_msg_to_fwd_by_id(mid, fwd_bbs_call='MD3BBS'))
        out = got[0]['header'].split(CRLF)
        self.assertEqual(out[0], b'Betreff')
        self.assertIn(b'@:MD4BBS.#HH.DEU.EU', out[1])
        self.assertEqual(out[2:4], [L2.encode(), L1.encode()])
        self.assertEqual(out[4:7], [b'', b'From: MD5USR@MD1BBS.#HH.DEU.EU', b'To: MD6USR@MD7BBS.#HH.DEU.EU'])
        self.assertEqual(get_pathlist_fm_header(got[0]['path']), ['MD4BBS', 'MD2BBS', 'MD1BBS'])


class TestR67HuntEdges(unittest.TestCase):
    """ R67 hunt: the edges of the R: block """

    def test_moved_lines_normalized_and_in_the_path(self):
        for raw in (b' ' + L2.encode(), L2.encode() + b'  ', L2.encode().replace(b' ', b'\t'),
                    b'r' + L2.encode()[1:], b'\t r' + L2.encode()[1:] + b' '):
            with self.subTest(raw=raw):
                moved, rest, found = imp.r_block(raw + b'\r\rHallo\r')
                self.assertEqual(moved, [L2.encode()])
                self.assertEqual(rest, b'Hallo\r')
                hdr = imp.r_header('Betreff', moved, 'MD5USR@MD1BBS.#HH.DEU.EU', 'MD6USR@MD7BBS.#HH.DEU.EU')
                self.assertEqual(get_pathlist_fm_header(imp.header_r_lines(hdr)), ['MD2BBS'])

    def test_line_of_blanks_is_the_blank_line(self):
        self.assertEqual(imp.r_block(L2.encode() + b'\r \t \rHallo\r')[1], b'Hallo\r')
        self.assertEqual(imp.r_block(L2.encode() + b'\r \r\rHallo\r')[1], b'\rHallo\r')    # only one

    def test_cr_lf_and_mixed_ends(self):
        for eol in (b'\r', b'\n', b'\r\n'):
            text = L2.encode() + eol + L1.encode() + eol + eol + b'Hallo' + eol
            self.assertEqual(imp.r_block(text)[:2], ([L2.encode(), L1.encode()], b'Hallo' + eol))

    def test_blank_line_inside_the_block_ends_it(self):
        # spec 3.15: a blank line ends the block; the line below stays in the text (as origin_bbs reads it)
        moved, rest, _found = imp.r_block(L2.encode() + b'\r\r' + L1.encode() + b'\rHallo\r')
        self.assertEqual(moved, [L2.encode()])
        self.assertTrue(rest.startswith(L1.encode()))


class TestHelpers(unittest.TestCase):
    def test_header_r_lines(self):
        self.assertEqual(imp.header_r_lines(header()), [L2, L1])
        self.assertEqual(imp.header_r_lines(b''), [])
        self.assertEqual(imp.header_r_lines(None), [])

    def test_r_block_returns(self):
        moved, rest, found = imp.r_block(L2.encode() + b'\r\rHallo\r')
        self.assertEqual((moved, rest, found), ([L2.encode()], b'Hallo\r', [L2.encode()]))
        too_many = b''.join(L2.encode() + b'\r' for _ in range(imp.R_LINES_MAX + 1)) + b'\rHallo\r'
        moved, rest, found = imp.r_block(too_many)
        self.assertEqual((moved, rest, len(found)), ([], too_many, imp.R_LINES_MAX + 1))


if __name__ == '__main__':
    unittest.main()
