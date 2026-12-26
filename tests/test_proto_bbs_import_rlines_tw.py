"""
BBS-151 (KOORDINATION, PRIO 98), doc/protokolle/bbs_forward.md 3.15 (spec 8a1e206be): the R: lines at the start
of an imported mail go into the forward header. Independent tests of DEV-Testwache from the spec text:
the block (found, cut with one blank line, not two), no block (blank line first, other line first), limits
(50 lines, 255 characters, ASCII), empty rest refused, sender BBS, header form, own box in the block -> .failed
(KOORDINATION: answer (a)), and the order in the forward header (our R: line on top).
Import side via bbs_main._mail_import_task with a BBS without __init__; skipUnless built (R_LINES_MAX).
Calls MD<n>xxx, own box MD4BBS.
"""
import cli  # noqa: F401  (import order)
import logging
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_mail_import as imp
from bbs import bbs_main
from bbs.bbs_fnc import build_msg_header

BUILT = hasattr(imp, 'R_LINES_MAX')
WHY = 'BBS-151 not built yet (bbs_mail_import.R_LINES_MAX missing)'
CRLF = b'\r\n'


def rl(n, call='MD1BBS', addr='#HH.DEU.EU'):
    return f'R:261226/{n % 24:02d}{n % 60:02d}Z @:{call}.{addr} #:{1000 + n} $:{n}_{call}'


def mail(text_lines, subject='Betreff', head='SP MD6USR @ MD2BBS.#HH.DEU.EU < MD5USR'):
    lines = [head, subject] + list(text_lines) + ['/EX']
    return b''.join((x if isinstance(x, bytes) else x.encode()) + b'\r' for x in lines)


@unittest.skipUnless(BUILT, WHY)
class ImportBase(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        imp._STUCK.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.file = os.path.join(tmp.name, 'import.poxt')
        self.stored, self.reports = [], []
        b = bbs_main.BBS.__new__(bbs_main.BBS)
        b._logTag = 'T '
        b._pms_cfg = {'user': 'MD4BBS', 'regio': '#HH.DEU.EU'}
        b.is_bid_in_db = lambda bid: bbs_main.FWD_RESP_OK
        b.note_rx_bid = lambda bid, mid: None
        b.new_own_msg = lambda m, *a, **k: self.stored.append(dict(m)) or (len(self.stored) + 100)
        b._mail_import_report = lambda taken, refused, nq: self.reports.append((taken, list(refused)))
        b._note_import = lambda *a: None
        b.send_sysop_msg = lambda *a, **k: None
        self.bbs = b
        real = imp.take_mail_import
        p = mock.patch.object(bbs_main, 'take_mail_import', lambda store, *a, **k: real(store, self.file))
        p.start()
        self.addCleanup(p.stop)

    def run_import(self, data):
        with open(self.file, 'wb') as f:
            f.write(data)
        self.bbs._mail_import_task()
        return self.stored[-1] if self.stored else None

    def failed(self):
        return [f for f in os.listdir(self.dir) if '.failed' in f]

    def text(self, m):
        return bytes(m['msg']).replace(CRLF, b'\r').replace(b'\n', b'\r')

    def assert_untouched(self, lines):
        m = self.run_import(mail(lines))
        self.assertIsNotNone(m)
        self.assertEqual(self.text(m), b''.join(x.encode() + b'\r' for x in lines), 'text stays as today')
        self.assertFalse(m.get('header'), 'no header moved')


class Block(ImportBase):
    def test_block_cut_with_one_blank_line_rest_byte_for_byte(self):
        m = self.run_import(mail([rl(2, 'MD2BBS'), rl(1, 'MD1BBS'), '', 'Hallo', '', 'Ende']))
        self.assertEqual(self.text(m), b'Hallo\r\rEnde\r')
        self.assertEqual(m['message_size'], len(m['msg']))

    def test_only_one_blank_line_is_cut(self):
        m = self.run_import(mail([rl(1), '', '', 'Hallo']))
        self.assertEqual(self.text(m), b'\rHallo\r')

    def test_block_without_blank_line(self):
        m = self.run_import(mail([rl(1), 'Hallo']))
        self.assertEqual(self.text(m), b'Hallo\r')

    def test_sender_bbs_from_lowest_line(self):
        m = self.run_import(mail([rl(2, 'MD2BBS'), rl(1, 'MD1BBS'), '', 'Hallo']))
        self.assertEqual(m['sender_bbs'].split('.')[0], 'MD1BBS')

    def test_header_form(self):
        a, b = rl(2, 'MD2BBS'), rl(1, 'MD1BBS')
        m = self.run_import(mail([a, b, '', 'Hallo'], subject='Betreff'))
        want = (b'Betreff' + CRLF + a.encode() + CRLF + b.encode() + CRLF + CRLF
                + f"From: MD5USR@{m['sender_bbs']}".encode() + CRLF
                + f"To: MD6USR@{m['recipient_bbs']}".encode() + CRLF)
        self.assertEqual(bytes(m['header']), want)

    def test_no_block_blank_first_or_other_line_first(self):
        for lines in (['', rl(1), 'Hallo'], ['Hallo', rl(1)], ['R:kaputt ohne at', 'Hallo']):
            with self.subTest(lines=lines):
                self.setUp()
                self.assert_untouched(lines)

    def test_empty_rest_refused(self):
        for lines in ([rl(1)], [rl(1), '']):
            with self.subTest(lines=lines):
                self.setUp()
                self.assertIsNone(self.run_import(mail(lines)))
                self.assertTrue(self.failed(), 'an empty text after the cut goes to .failed')

    def test_own_box_in_block_refused(self):
        """ KOORDINATION decided (a): own box in the R: lines -> .failed, reason in the PN """
        self.assertIsNone(self.run_import(mail([rl(2, 'MD2BBS'), rl(1, 'MD4BBS'), '', 'Hallo'])))
        self.assertTrue(self.failed())
        self.assertIn('own BBS in the R: lines', repr(self.reports[-1][1]))


class Limits(ImportBase):
    def test_50_lines_moved_51_not(self):
        m = self.run_import(mail([rl(i) for i in range(50)] + ['', 'Hallo']))
        self.assertEqual(self.text(m), b'Hallo\r')
        self.setUp()
        self.assert_untouched([rl(i) for i in range(51)] + ['', 'Hallo'])

    def test_255_chars_moved_256_not(self):
        base = rl(1)
        ok = base + ' ' + 'x' * (255 - len(base) - 1)
        self.assertEqual(len(ok), 255)
        m = self.run_import(mail([ok, '', 'Hallo']))
        self.assertEqual(self.text(m), b'Hallo\r')
        self.setUp()
        self.assert_untouched([ok + 'x', '', 'Hallo'])

    def test_non_ascii_line_not_moved(self):
        self.assert_untouched([rl(1) + ' [Lüneburg]', '', 'Hallo'])

    def test_crlf_and_lf_files_same_result(self):
        lines = [rl(1), '', 'Hallo']
        for eol in (b'\r\n', b'\n'):
            with self.subTest(eol=eol):
                self.setUp()
                m = self.run_import(mail(lines).replace(b'\r', eol))
                self.assertEqual(self.text(m), b'Hallo\r')


class ForwardOrder(unittest.TestCase):
    """ at the forward: our R: line right below the subject, above the moved lines, then blank, From, To """

    def test_our_line_on_top_moved_lines_in_order(self):
        a, b = rl(2, 'MD2BBS'), rl(1, 'MD1BBS')
        hdr = (b'Betreff' + CRLF + a.encode() + CRLF + b.encode() + CRLF + CRLF
               + b'From: MD5USR@MD1BBS.#HH.DEU.EU' + CRLF + b'To: MD6USR@MD2BBS.#HH.DEU.EU' + CRLF)
        ms = dict(mid=7, bid_mid='7_MD4BBS', subject='Betreff', header=hdr, sender='MD5USR',
                  sender_bbs='MD1BBS.#HH.DEU.EU', receiver='MD6USR', recipient_bbs='MD2BBS.#HH.DEU.EU', path=[])
        out = build_msg_header(ms, 'MD4BBS.#HH.DEU.EU')['header'].split(CRLF)
        self.assertEqual(out[0], b'Betreff')
        self.assertTrue(out[1].startswith(b'R:') and b'@:MD4BBS.#HH.DEU.EU' in out[1] and b'$:7_MD4BBS' in out[1])
        self.assertEqual(out[2:4], [a.encode(), b.encode()])
        self.assertEqual(out[4:7], [b'', b'From: MD5USR@MD1BBS.#HH.DEU.EU', b'To: MD6USR@MD2BBS.#HH.DEU.EU'])

    def test_counter_no_header_our_line_only(self):
        ms = dict(mid=8, bid_mid='8_MD4BBS', subject='Betreff', header=b'', sender='MD5USR',
                  sender_bbs='MD4BBS.#HH.DEU.EU', receiver='MD6USR', recipient_bbs='MD2BBS.#HH.DEU.EU', path=[])
        out = build_msg_header(ms, 'MD4BBS.#HH.DEU.EU')['header'].split(CRLF)
        self.assertEqual(out[0], b'Betreff')
        self.assertTrue(out[1].startswith(b'R:'))
        self.assertEqual(out[2], b'')


if __name__ == '__main__':
    unittest.main()
