""" F1 (B0.2): line based split of received mails, B0.3 parser errors, B0.13 From:/To: over proposal.

Patterns follow the real formats (OpenBCM, fbb, BPQ, LZH path), calls are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from bbs.bbs_fnc import split_fwd_message, prefer_head_value
from bbs.bbs_fwd_connection import BBSConnection

CR = b'\r'
R1 = b'R:261203/1532z @:MD7BOX.#DD.SAX.DEU.EU [OpenBCM] obcm2.0.3 $:3C0MD7BOX00S'
R2 = b'R:261203/1530z @:MD8BBS.#SAW.SAA.DEU.EU #:4711 [Test] $:3C0MD7BOX00S'


def _split(lines):
    raw = CR.join(lines)
    return raw, split_fwd_message(raw, CR)


class TestSplit(unittest.TestCase):

    def test_openbcm_head_without_blank(self):
        raw, p = _split([b'Titel', R1, b'From: MD7BOX @ MD7BOX.#DD.SAX.DEU.EU', b'To:   TEST @ DEU',
                         b'X-Info: Sent with login password', b'', b'',
                         b'Absatz A', b'', b'Absatz B', b'', b'Absatz C', b''])
        self.assertEqual(b'Absatz A\r\rAbsatz B\r\rAbsatz C\r', p['body'])
        self.assertEqual([R1], p['stamps'])
        self.assertEqual(3, len(p['head_lines']))
        self.assertTrue(p['header'].endswith(b'X-Info: Sent with login password'))

    def test_fbb_own_mail_with_blank(self):
        raw, p = _split([b'Titel', R2, b'', b'From: MD9ABC@MD8BBS.#SAW.SAA.DEU.EU',
                         b'To  : ALLE@DEU', b'', b'Text 1', b'', b'Text 2'])
        self.assertEqual(b'Text 1\r\rText 2', p['body'])
        self.assertEqual([b'From: MD9ABC@MD8BBS.#SAW.SAA.DEU.EU', b'To  : ALLE@DEU'], p['head_lines'])

    def test_no_head_block_blank_after_stamps(self):
        raw, p = _split([b'WP Update', R2, R1, b'', b'On 261109 MD9ABC/U @ MD8BBS.#SAW.SAA.DEU.EU zip ? x', b''])
        self.assertTrue(p['body'].startswith(b'On 261109 MD9ABC/U'))
        self.assertEqual([], p['head_lines'])

    def test_text_directly_after_stamps(self):
        raw, p = _split([b'Titel', R1, b'Erste Zeile', b'', b'Zweiter Absatz'])
        self.assertEqual(b'Erste Zeile\r\rZweiter Absatz', p['body'])

    def test_blank_lines_between_stamps(self):
        raw, p = _split([b'Titel', R2, b'', R1, b'', b'Text'])
        self.assertEqual([R2, R1], p['stamps'])
        self.assertEqual(b'Text', p['body'])

    def test_text_line_like_head_after_two_blanks_is_text(self):
        raw, p = _split([b'Titel', R1, b'', b'', b'To: all members', b'Text'])
        self.assertEqual([], p['head_lines'])
        self.assertEqual(b'To: all members\rText', p['body'])

    def test_empty_body(self):
        raw, p = _split([b'Titel', R1, b'From: MD7BOX @ MD7BOX', b'To:   TEST @ DEU', b''])
        self.assertEqual(b'', p['body'])

    def test_offset_points_to_text_and_nothing_is_lost(self):
        for lines in ([b'T', R1, b'From: A @ B', b'', b'x', b'', b'y'],
                      [b'T', R2, b'', R1, b'', b'', b'z'],
                      [b'T', b'kein Stempel', b'', b'w']):
            raw, p = _split(lines)
            self.assertEqual(p['body'], raw[p['body_offset']:])
            self.assertTrue(raw.startswith(p['header']))

    def test_crlf(self):
        raw = b'\r\n'.join([b'Titel', R1, b'From: A @ B', b'', b'Absatz A', b'', b'Absatz B'])
        p = split_fwd_message(raw, b'\r\n')
        self.assertEqual(b'Absatz A\r\n\r\nAbsatz B', p['body'])

    def test_high_bytes_kept(self):
        raw, p = _split([b'Sch\x94nen Advent', R1, b'', b'Gr\x81\xe1e'])
        self.assertEqual(b'Sch\x94nen Advent', p['subject'])
        self.assertEqual(b'Gr\x81\xe1e', p['body'])


class TestPreferHeadValue(unittest.TestCase):

    def test_cut_proposal(self):
        self.assertEqual('CALLINFO', prefer_head_value('callinfo', 'CALLIN'))

    def test_equal(self):
        self.assertEqual('MD9ABC', prefer_head_value('MD9ABC', 'MD9ABC'))

    def test_ssid_dropped(self):
        self.assertEqual('MD9ABC', prefer_head_value('MD9ABC-7', 'MD9ABC'))

    def test_mismatch_keeps_proposal(self):
        self.assertEqual('MD9ABC', prefer_head_value('MD1XYZ', 'MD9ABC'))

    def test_no_head(self):
        self.assertEqual('MD9ABC', prefer_head_value('', 'MD9ABC'))


class _Any:
    def __getattr__(self, name):
        return _Any()

    def __call__(self, *args, **kwargs):
        return _Any()


def _conn(headers):
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = 'MD7BOX'
    c._userDB = _Any()
    c._bbs = _Any()
    stored = []
    c._db = type('D', (), {'bbs_insert_msg_fm_fwd': lambda s, h: stored.append(h) or True})()
    c._rx_msg_header = headers
    # never write data/bbs/rx_error/ of the working dir (review BBS-23); record instead
    c.kept_rx_errors = []
    c._keep_rx_error = lambda msg, bid, reason: c.kept_rx_errors.append((bid, reason))
    return c, stored


def _hdr(sender, receiver, recipient_bbs, typ='B'):
    return dict(sender=sender, receiver=receiver, sender_bbs='', recipient_bbs=recipient_bbs,
                bin_mode=False, hold=False, message_type=typ, message_size='100')


class TestParseMsg(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)

    def tearDown(self):
        logging.disable(logging.NOTSET)

    def test_openbcm_three_paragraphs_stored_complete(self):
        c, stored = _conn({'3C0MD7BOX00S': _hdr('MD7BOX', 'TEST', 'DEU')})
        c._parse_msg_safe(CR.join([b'Titel', R1, b'From: MD7BOX @ MD7BOX.#DD.SAX.DEU.EU', b'To:   TEST @ DEU',
                                   b'', b'Absatz A', b'', b'Absatz B', b'', b'Absatz C', b'']))
        self.assertEqual(1, len(stored))
        self.assertEqual(b'Absatz A\n\nAbsatz B\n\nAbsatz C\n', stored[0]['msg'])
        self.assertEqual({}, c._rx_msg_header)

    def test_cut_topic_and_origin_bbs(self):
        c, stored = _conn({'3C0MD7BOX00S': _hdr('MD7BOX', 'CALLIN', 'WW')})
        c._parse_msg_safe(CR.join([b'Titel', R1, b'', b'To:   CALLINFO @ WW', b'', b'Text']))
        self.assertEqual('CALLINFO', stored[0]['receiver'])
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', stored[0]['sender_bbs'])

    def test_subject_with_high_byte_kept(self):
        c, stored = _conn({'3C0MD7BOX00S': _hdr('MD7BOX', 'TEST', 'DEU')})
        c._parse_msg_safe(CR.join([b'Sch\x94nen Advent', R1, b'', b'Text']))
        self.assertEqual(b'Sch\x94nen Advent', stored[0]['subject'].encode('latin-1'))

    def test_w0rli_mail_without_size_stored(self):
        """ F-R1 (TESTBBS>BBS-11): SP/SB has no size, the header has message_size '0'. The real DB
            refuses a mail without size after 'OK' was sent; the received text gives the size. """
        from bbs.bbs_fwd_w0rli import parse_send_cmd
        for line, body in ((b'SP MD3USR @ MD7BOX < MD2ABC $111_MD7BOX', b'Hallo'),
                           (b'SB TST @ ALL < MD2ABC $112_MD7BOX', b''),
                           (b'SP MD3USR @ MD7BOX < MD2ABC $113_MD7BOX', b'Zeile 1\rZeile 2\r')):
            with self.subTest(line=line):
                hdr = parse_send_cmd(line, 'MD7BOX')
                bid = hdr['bid_mid']
                hdr.update(hold=False)
                c, stored = _conn({bid: hdr})

                def insert(h, _stored=stored):
                    if not int(h.get('message_size', '') or 0):       # like db_main.bbs_insert_msg_fm_fwd
                        return False
                    _stored.append(h)
                    return True
                c._db = type('D', (), {'bbs_insert_msg_fm_fwd': lambda s, h: insert(h)})()
                c._parse_msg_safe(CR.join([b'Titel', R1, b'', body]))
                self.assertEqual(1, len(stored))
                self.assertEqual([], c.kept_rx_errors)
                self.assertEqual(max(1, len(stored[0]['msg'])), stored[0]['message_size'])

    def test_w0rli_size_zero_not_logged(self):
        """ TESTBBS>BBS-17: the size '0' of an SP line is no value worth a log line (cosmetic). """
        from bbs.bbs_fwd_connection import _head_log_value
        self.assertFalse(_head_log_value('message_size', '0'))
        self.assertTrue(_head_log_value('message_size', '120'))
        self.assertTrue(_head_log_value('mid', '0'))
        self.assertFalse(_head_log_value('subject', ''))

    def test_fbb_size_kept(self):
        c, stored = _conn({'3C0MD7BOX00S': _hdr('MD7BOX', 'TEST', 'DEU')})
        c._parse_msg_safe(CR.join([b'Titel', R1, b'', b'Text']))
        self.assertEqual('100', stored[0]['message_size'])

    def test_parser_error_drops_only_this_mail(self):
        c, stored = _conn({'1_MD7BOX': _hdr('MD7BOX', 'TEST', 'DEU'),
                           '2_MD7BOX': _hdr('MD7BOX', 'TEST', 'DEU')})

        def broken(msg):
            raise ValueError('kaputt')
        c._parse_msg = broken
        c._parse_msg_safe(b'egal')
        self.assertEqual(['2_MD7BOX'], list(c._rx_msg_header))
        self.assertEqual([], stored)
        self.assertEqual([('1_MD7BOX', 'parser error: ValueError')], c.kept_rx_errors)


if __name__ == '__main__':
    unittest.main()
