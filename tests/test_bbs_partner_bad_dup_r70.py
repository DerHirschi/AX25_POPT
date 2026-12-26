"""R70 (finding of PRIO 58 rest): the 58c suggestion 'partner_bad' with reason 'dup' counts our '-' answers (BID
known, mail_rx_no), not the R/E refusals (mail_rx_rej). Up to R69 a partner offering only known mails was never
told, one with many refusals was told as 'nearly only duplicates'. Spec bbs_forward.md 3.17. Invented calls."""
import unittest

import cli  # noqa: F401
from bbs import bbs_net_data as nd

NOW = 1_800_000_000.0
OWN = 'MD1BBS'


def bad(stats):
    return {h['subject']: h for h in nd.suggest([], list(stats), OWN, statistics=stats, now=NOW)}


class Dup(unittest.TestCase):
    def test_known_mails_are_the_duplicates(self):
        out = bad({'MD2BBS': dict(mail_pn_rx=5, mail_bl_rx=5, mail_rx_no=90)})
        self.assertEqual(out['MD2BBS']['reasons'], ['dup'])
        self.assertEqual((out['MD2BBS']['dup'], out['MD2BBS']['offers']), (90, 100))

    def test_refusals_are_no_duplicates(self):
        self.assertEqual(bad({'MD3BBS': dict(mail_pn_rx=5, mail_bl_rx=5, mail_rx_rej=90)}), {})

    def test_refusals_count_as_offers(self):
        out = bad({'MD4BBS': dict(mail_pn_rx=0, mail_rx_rej=30, mail_rx_no=60)})       # 60 of 90: below 0.8
        self.assertEqual(out, {})
        out = bad({'MD4BBS': dict(mail_rx_rej=10, mail_rx_no=60)})                      # 60 of 70
        self.assertEqual(out['MD4BBS']['offers'], 70)

    def test_old_config_without_the_key(self):
        self.assertEqual(bad({'MD5BBS': dict(mail_pn_rx=100, mail_rx_rej=0)}), {})
        self.assertEqual(bad({'MD5BBS': dict(mail_pn_rx=100, mail_rx_no=None)}), {})


if __name__ == '__main__':
    unittest.main()
