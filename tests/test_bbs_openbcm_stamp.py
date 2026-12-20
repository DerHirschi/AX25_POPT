""" BBS-22: an OpenBCM R: line without message number and without '$:' BID.

Format as seen in a live binary bulletin, calls replaced by invented ones.
OpenBCM puts the From:/To: block directly below the R: lines.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from bbs.bbs_fnc import parse_path_line, split_fwd_message
from tests.test_bbs_parse_msg import _conn, _hdr

CR = b'\r'
OBCM = b'R:261220/0600z @:MD7BOX.#DD.SAX.DEU.EU [OpenBCM] obcm2.0.3'
BID = '3C1MD7BOX00D'


def _mail():
    return CR.join([OBCM,
                    b'From: MD7ABC @ MD7BOX.#DD.SAX.DEU.EU',
                    b'To:   TESTS @ DEU',
                    b'', b'Text A', b'', b'Text B', b''])


class TestOpenBcmStamp(unittest.TestCase):

    def test_parse_line_without_number(self):
        d = parse_path_line(OBCM)
        self.assertEqual('', d['bid'])
        self.assertEqual('MD7BOX', d['bbs_call'])
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', d['bbs_address'])

    def test_parse_line_no_warning(self):
        with self.assertLogs(level='DEBUG') as cm:
            parse_path_line(OBCM)
            logging.getLogger().debug('end')
        self.assertEqual([], [r for r in cm.records if r.levelno >= logging.INFO])

    def test_head_block_is_not_taken_as_stamp(self):
        parts = split_fwd_message(CR.join([b'Titel', _mail()]), CR)
        self.assertEqual([OBCM], parts['stamps'])
        self.assertEqual(2, len(parts['head_lines']))

    def test_binary_bulletin_stored_with_proposal_bid(self):
        hdr = _hdr('MD7ABC', 'TESTS', 'DEU', typ='B')
        hdr['bin_mode'] = True
        hdr['subject'] = b'Titel'
        c, stored = _conn({BID: hdr})
        with self.assertLogs(level='DEBUG') as cm:
            c._parse_msg_safe(_mail())
        bad = [r.getMessage() for r in cm.records if r.levelno >= logging.WARNING]
        self.assertEqual([], bad)
        self.assertEqual([], [r for r in cm.records if 'No Flag found' in r.getMessage()])
        self.assertEqual(1, len(stored))
        self.assertEqual(BID, stored[0]['bid'])
        self.assertEqual('MD7BOX.#DD.SAX.DEU.EU', stored[0]['sender_bbs'])
        self.assertEqual(b'Text A\n\nText B\n', stored[0]['msg'])
        self.assertEqual({}, c._rx_msg_header)


if __name__ == '__main__':
    unittest.main()
