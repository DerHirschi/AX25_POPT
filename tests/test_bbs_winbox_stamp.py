""" BBS-18: a WinBox R: line without message number and without '$:' BID is valid.

Format as seen in a live forward, call replaced by an invented one.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs.bbs_fnc import parse_path_line
from tests.test_bbs_parse_msg import _conn, _hdr

CR = b'\r'
WINBOX = b'R:261220/0017z @:MD5BOX.#TST.DEU.EU [Testort, JO00AA WinBox-3.02]'
FBB    = b'R:261220/0010Z @:MD8BBS.#TST.DEU.EU #:4711 [Test] $:4711_MD8BBS'


class TestWinBoxStamp(unittest.TestCase):

    def test_parse_line_without_number(self):
        d = parse_path_line(WINBOX)
        self.assertEqual('', d['bid'])
        self.assertEqual('MD5BOX.#TST.DEU.EU', d['bbs_address'])

    def test_parse_line_logs_no_warning(self):
        with self.assertLogs(level='DEBUG') as cm:
            parse_path_line(WINBOX)
            import logging
            logging.getLogger().debug('end')
        self.assertFalse([r for r in cm.records if r.levelname in ('WARNING', 'ERROR')])

    def _parse(self, stamps):
        c, stored = _conn({'4711_MD8BBS': _hdr('MD9ABC', 'MD9XYZ', 'MD5BOX', typ='P')})
        with self.assertLogs(level='DEBUG') as cm:
            c._parse_msg_safe(CR.join([b'Titel'] + stamps +
                                      [b'', b'From: MD9ABC@MD8BBS.#TST.DEU.EU', b'To  : MD9XYZ@MD5BOX',
                                       b'', b'Text A', b'', b'Text B', b'']))
        warn = [r.getMessage() for r in cm.records if r.levelname in ('WARNING', 'ERROR')]
        return c, stored, warn

    def test_winbox_on_top_mail_stored_with_bid_from_lower_line(self):
        c, stored, warn = self._parse([WINBOX, FBB])
        self.assertEqual(1, len(stored))
        self.assertEqual('4711_MD8BBS', stored[0]['bid'])
        self.assertEqual(b'Text A\n\nText B\n', stored[0]['msg'])
        self.assertEqual({}, c._rx_msg_header)
        self.assertEqual([], [w for w in warn if 'Stamp BID' in w])

    def test_winbox_below_fbb_line(self):
        c, stored, warn = self._parse([FBB, WINBOX])
        self.assertEqual(1, len(stored))
        self.assertEqual('4711_MD8BBS', stored[0]['bid'])
        self.assertEqual([], [w for w in warn if 'Stamp BID' in w])

    def test_winbox_only_falls_back_to_proposal_bid(self):
        c, stored, warn = self._parse([WINBOX])
        self.assertEqual(1, len(stored))
        self.assertEqual('4711_MD8BBS', stored[0]['bid'])
        self.assertEqual([], [w for w in warn if 'Stamp BID' in w])


if __name__ == '__main__':
    unittest.main()
