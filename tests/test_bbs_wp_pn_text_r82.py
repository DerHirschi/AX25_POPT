"""
KOORDINATION>BBS-291/292: live, 279 PNs to WP received before 22.12. have an empty text (size 51-442, the header
twice as long). Cause, shown with the parser of 9f0a9b8ed: it split a mail at blank lines and took block 0 + 1 as
header when there were three blocks - an FBB 'WP Update' (wp_mess.c: no From:/To: block, a blank line before
/EX) put its 'On ...' lines into the header, msg stayed b''. The line based parser (3b290bd8a, 19.12.) keeps them
in the text. This pins it on the real receive way (parse_rx_mail, as the forward session and the passive forward
use it) and through the WP reader. Calls MD<n>xxx only.
"""
import datetime
import unittest

import cli  # noqa: F401  (import order)
from bbs import bbs_wp as wp
from bbs.bbs_constant import GET_MSG_STRUC
from bbs.bbs_fwd_connection import parse_rx_mail

R = b'R:261229/0700Z @:MD2AAA.#TS1.DEU.EU #:18122 [Ort] $:18122_MD2AAA'
ON = [b'On 261229 MD2ABC/U @ MD2AAA.#TS1.DEU.EU zip 12345 Hans Ort',
      b'On 261229 MDXA12/U @ MDXB1A.#TS.DEU.EU zip ? ? ?']


def receive(raw: bytes) -> dict:
    s = GET_MSG_STRUC()
    s.update(message_type='P', sender='WP', receiver='WP', recipient_bbs='MD7DST', sender_bbs='MD2AAA',
             bid_mid='18122_MD2AAA', mid='18122', message_size=str(len(raw)))
    headers = {'18122_MD2AAA': s}
    bid, _p, _f, _b = parse_rx_mail(headers, raw, 'T ')
    return headers[bid]


class WpUpdateText(unittest.TestCase):
    FORMS = {
        'fbb, blank line before /EX': b'WP Update\r\n' + R + b'\r\n\r\n' + b'\r\n'.join(ON) + b'\r\n\r\n',
        'two blank lines at the end': b'WP Update\r\n' + R + b'\r\n\r\n' + b'\r\n'.join(ON) + b'\r\n\r\n\r\n',
        'no blank line after R:': b'WP Update\r\n' + R + b'\r\n' + b'\r\n'.join(ON) + b'\r\n\r\n',
        'CR only': b'WP Update\r' + R + b'\r\r' + b'\r'.join(ON) + b'\r\r',
    }

    def test_lines_stay_in_the_text(self):
        for name, raw in self.FORMS.items():
            with self.subTest(form=name):
                msg = receive(raw)
                self.assertIn(ON[0], msg['msg'])
                self.assertIn(ON[1], msg['msg'])
                self.assertNotIn(b'On 2612', msg['header'])

    def test_the_wp_reader_takes_both_lines(self):
        for name, raw in self.FORMS.items():
            with self.subTest(form=name):
                res = wp.parse(receive(raw)['msg'], datetime.date(2026, 12, 29))
                self.assertEqual(([r['call'] for r in res.rows], res.skipped), (['MD2ABC', 'MDXA12'], 0))

    def test_counter_old_split_lost_the_text(self):
        """ the old rule (blocks at blank lines, block 0 + 1 = header with three blocks) gives an empty text """
        raw = self.FORMS['fbb, blank line before /EX']
        blocks = raw.split(b'\r\n\r\n')
        self.assertEqual(len(blocks), 3)
        self.assertEqual(b'\r\n\r\n'.join(blocks[2:]), b'')


if __name__ == '__main__':
    unittest.main()
