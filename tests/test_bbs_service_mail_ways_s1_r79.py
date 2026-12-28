"""NETX S1 (doc/protokolle/bbs_netx.md 3.9.1, SECURITY>BBS-94/95): a PN to a service user (NETX, WP) of the own box
is refused on every local way with the answer of an unknown recipient and nothing is stored - BOX S, SMTP / NNTP
(mail_submit), webmail and the message center (BBS.submit_user_msg), 7PLUS parts. The forward session, the passive
forward, the local store and system PNs are in test_bbs_service_mail_s1_r79. Invented calls (MD<n>xxx)."""
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_guest_send as gs
from bbs import bbs_submit as submit
from bbs.bbs_main import BBS
from bbs.mail_server import mail_submit as ms
from cfg.string_tab_bbs import STR_TABLE_BBS

OWN = 'MD1BBS'
ADDRESSES = (('NETX', ''), ('WP', ''), ('netx-1', ''), ('WP', OWN), ('NETX', OWN + '.#TST.DEU.EU'), ('wp', 'md1bbs-2'))


def box():
    b = object.__new__(BBS)
    b._logTag = 't '
    b._pms_cfg = {'user': OWN, 'local_dist': [], 'local_theme': []}
    b._db = mock.Mock()
    udb = MagicMock()
    udb.get_PRmail.return_value = ''
    b.get_userDB = lambda: udb
    return b


class SubmitUserMsg(unittest.TestCase):
    """ webmail (web/api_mail), the message center and SMTP / NNTP deliver through BBS.submit_user_msg """

    def test_refused_nothing_stored(self):
        for to, at in ADDRESSES:
            with self.subTest(to=to, at=at):
                b = box()
                b.new_own_msg = mock.Mock()
                res = b.submit_user_msg('MD5USR', 'P', to, at, 'Hi', 'text')
                self.assertEqual((res['ok'], res['text_key']), (False, 'bbs_err_unknown_user'))
                b.new_own_msg.assert_not_called()
                self.assertEqual(b._db.method_calls, [])

    def test_7plus_parts_refused(self):
        b = box()
        res = b.submit_user_7plus('MD5USR', 'P', 'NETX', '', [('a.7pl', 'x')])
        self.assertEqual((res['ok'], res['mids'], res['text_key']), (False, [], 'bbs_err_unknown_user'))
        self.assertEqual(b._db.method_calls, [])

    def test_web_check_answer(self):
        """ the address check of the webmail form (api_mail.check) is BBS.check_address """
        self.assertEqual(box().check_address('P', 'NETX@' + OWN)['text_key'], 'bbs_err_unknown_user')
        self.assertTrue(box().check_address('P', 'NETX', 'MD2BBS.#AB.DEU.EU')['ok'])        # another box


class SmtpNntp(unittest.TestCase):
    """ RCPT TO (SMTP) and the To: of NNTP POST go through Submitter._admit -> BBS.check_address """

    def test_rcpt_refused_550(self):
        b = box()
        sub = ms.Submitter(lambda: b, lambda: None, {}, rights=lambda call: ('SP', 'SB'))
        for to, at in ADDRESSES:
            with self.subTest(to=to, at=at):
                with self.assertRaises(ms.Refused) as cm:
                    sub._admit(b, 'MD5USR', ms.Rcpt('P', to, at, f'{to}@{at}'), {})
                self.assertEqual((cm.exception.code, cm.exception.status), ('550', '5.1.1'))
        self.assertEqual(b._db.method_calls, [])


class BoxS(unittest.TestCase):
    """ BOX S / SP of a logged-in user: the unknown recipient answer, no subject prompt, nothing stored """

    def test_sp_refused(self):
        for to, at in ADDRESSES:
            with self.subTest(to=to, at=at):
                c, bbs, _sent = gs._box(guest=False, passed=True)
                words = f'{to} @ {at}' if at else to
                out = gs._cmd(c, '_cmd_box_sp', words)
                self.assertIn(STR_TABLE_BBS['bbs_err_unknown_user'][1].format(to.upper()).split(':')[0], out)
                bbs.submit_prepared.assert_not_called()

    def test_text_in_every_language(self):
        texts = STR_TABLE_BBS['bbs_err_unknown_user']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertEqual(text.count('{}'), 1)


class OneRule(unittest.TestCase):
    def test_submit_uses_the_one_check(self):
        with mock.patch.object(submit, 'is_service_address', return_value='') as one:
            submit.check_address('P', 'NETX', '', OWN, MagicMock(get_PRmail=lambda c: ''))
        one.assert_called_once()


if __name__ == '__main__':
    unittest.main()
