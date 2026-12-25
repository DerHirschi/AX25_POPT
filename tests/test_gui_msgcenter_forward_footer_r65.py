"""BBS-hunt R65 (KOORDINATION, find 2): a forwarded mail drops the footer block of the original (compose_model.
forward_body), so the sent mail carries exactly one block - ours - with and without a signature (spec
doc/protokolle/bbs_mail_fusszeile.md 3.3). Before, with a signature the old block stood in the middle of the text;
without one the send replaced it silently. Tk-free. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from bbs import bbs_mail_footer as mf
from gui.msgcenter import compose_model as cm

OLD = mf.build_block(cfg={'extra': '73 de MD2BBS'}, ver='2.127.80', cs=4, feats='7N')
CFG = {'extra': 'Gruss aus MD1BBS'}


def original(eol: str = '\n') -> str:
    """ the read mail as the window has it (decoded, line ends as given) with the footer of another PoPT """
    return ('Hallo MD1ABC,\rbis Samstag.\r\r' + OLD).replace('\r', eol)


def forward(body: str, sig: str = '') -> str:
    """ as center_win.compose_msg builds the text of A_FORWARD """
    head = {'from': 'MD2ABC@MD2BBS', 'to': 'MD1ABC', 'time': '26.12.26 10:00', 'subject': 'Treffen', 'body': body}
    return cm.insert_signature('\n' + cm.forward_body(head), sig) if sig else '\n' + cm.forward_body(head)


def sent(text: str) -> str:
    return mf.add_footer(text.replace('\n', '\r'), cfg=CFG, ver='2.128.1', cs=4, feats='7N', kind='user', typ='P')


class TestForwardFooter(unittest.TestCase):
    def test_original_block_not_in_the_window(self):
        for eol in ('\n', '\r', '\r\n'):
            text = forward(original(eol))
            self.assertNotIn(mf.HUMAN, text, eol)
            self.assertNotIn(mf.SEP, text, eol)
            self.assertIn('bis Samstag.', text)
            self.assertIn('From: MD2ABC@MD2BBS', text)

    def test_exactly_one_block_ours(self):
        for sig in ('', 'MD1ABC\nOp Max'):
            out = sent('Bitte lesen\n' + forward(original(), sig))
            self.assertEqual(out.count(mf.SEP), 1, sig)
            self.assertEqual(out.count(mf.HUMAN), 1, sig)
            self.assertEqual(mf.parse_footer(out)['sw'], '2.128.1')
            self.assertNotIn('2.127.80', out)
            self.assertNotIn('73 de MD2BBS', out)
            self.assertIn('bis Samstag.', out)
            if sig:
                self.assertLess(out.index('Op Max'), out.index(mf.SEP))     # the signature above our block

    def test_text_without_block_unchanged(self):
        body = 'Hallo\n\n----------------------------------------\nkein Block, nur Striche\n'
        self.assertIn('kein Block, nur Striche', forward(body))
        self.assertIn(mf.SEP, forward(body))


if __name__ == '__main__':
    unittest.main()
