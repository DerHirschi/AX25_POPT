"""R74 (KOORDINATION, user bug 2.127.91): Thunderbird over SMTP to the box - RCPT <sysop@md2bbs> and
<sysop@md2bbs.#xx.deu.eu> got '550 5.7.1': the rule 'a PN is a call with a digit' made SYSOP a bulletin to the
distributor MD2BBS (refused) or, with a dot, a relay. In the CB net calls often have no digit and a number ('12')
is a call too. One rule for BOX S and SMTP now (bbs_submit.mail_type):
- SYSOP is a PN, with or without @BBS or a full H address;
- a call - also without a digit, a number - to a packet BBS is a PN; a packet BBS is a call with a digit or one
  the box knows (its own call, a forward partner: a CB box without a digit);
- a bulletin only to a distributor of web_bl_dist; an Internet address stays '550 5.7.1 only packet addresses'.
Invented calls MD<n>xxx; CB-style calls without a digit invented too (HANSBX, KARL)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from bbs import bbs_submit as sub
from bbs.mail_server import mail_submit as ms
from cli_fake import make_cli

DISTS = ['WW', 'DEU']
KNOWN = ['MD2BBS', 'HANSBX']             # own call, a forward partner without a digit (CB box)


class TestMailType(unittest.TestCase):
    def test_pn(self):
        for to, at in (('SYSOP', ''), ('SYSOP', 'MD2BBS'), ('SYSOP', 'MD2BBS.#XX.DEU.EU'), ('MD2ABC', ''),
                       ('MD2ABC', 'DEU'), ('KARL', 'MD2BBS'), ('KARL', 'HANSBX.#BY.DEU.EU'), ('12', 'MD2BBS'),
                       ('12', 'HANSBX'), ('12', ''), ('', '')):
            with self.subTest(to=to, at=at):
                self.assertEqual(sub.mail_type(to, at, DISTS, KNOWN), 'P')

    def test_bulletin(self):
        for to, at in (('ALL', 'WW'), ('KARL', 'DEU'), ('ALL', ''), ('KARL', ''), ('KARL', 'UNKNWN'),
                       ('AMSAT', 'GMX.DE'), ('TEST', 'MD2BBS')):
            with self.subTest(to=to, at=at):
                themes = ['TEST'] if to == 'TEST' else []
                self.assertEqual(sub.mail_type(to, at, DISTS, KNOWN, themes), 'B')

    def test_packet_bbs(self):
        self.assertTrue(sub.is_packet_bbs('MD2BBS'))
        self.assertTrue(sub.is_packet_bbs('HANSBX', KNOWN))
        self.assertTrue(sub.is_packet_bbs('HANSBX-1', KNOWN))
        for label in ('HANSBX', 'GMX', '#XX', '', 'EXAMPLEORG'):
            with self.subTest(label=label):
                self.assertFalse(sub.is_packet_bbs(label))


class TestRubricAtTheBox(unittest.TestCase):
    """ KOORDINATION decision: 'S ALL@<box>' stays a bulletin (as before), no PN to 'ALL'; a CB call stays a PN """
    def test_rubrics(self):
        for to, at in (('ALL', 'MD2BBS'), ('INFO', 'MD2BBS.#XX.DEU.EU'), ('WX', 'HANSBX'), ('ALL', 'MD3BBS')):
            with self.subTest(to=to, at=at):
                self.assertEqual(sub.mail_type(to, at, DISTS, KNOWN), 'B')
        self.assertEqual(sub.mail_type('FUNK', 'MD2BBS', DISTS, KNOWN, rubric=lambda n: n == 'FUNK'), 'B')
        self.assertEqual(sub.mail_type('KARL', 'MD2BBS', DISTS, KNOWN, rubric=lambda n: n == 'FUNK'), 'P')

    def test_a_real_user_call_wins(self):
        self.assertEqual(sub.mail_type('INFO', 'MD2BBS', DISTS, KNOWN, is_user=lambda n: n == 'INFO'), 'P')
        self.assertEqual(sub.mail_type('FUNK', 'MD2BBS', DISTS, KNOWN, rubric=lambda n: True,
                                       is_user=lambda n: n == 'FUNK'), 'P')

    def test_a_mock_box_is_no_rubric(self):
        """ only a real True counts (a Mock as box in other tests must not turn a call into a rubric) """
        self.assertEqual(sub.mail_type('KARL', 'MD2BBS', DISTS, KNOWN, rubric=MagicMock(), is_user=MagicMock()), 'P')

    def test_smtp_rubric_to_the_own_box(self):
        for domain in ('MD2BBS', 'MD2BBS.#XX.DEU.EU'):
            with self.subTest(domain=domain):
                self.assertEqual(ms.classify('ALL', domain, DISTS, KNOWN, own='MD2BBS'),
                                 ms.Rcpt('B', 'ALL', 'MD2BBS', f'ALL@{domain}'))
        with self.assertRaises(ms.Refused) as ref:
            ms.classify('ALL', 'MD2BBS', [], KNOWN, own='MD2BBS')            # no bulletins over SMTP at all
        self.assertEqual(ref.exception.status, '5.7.1')
        with self.assertRaises(ms.Refused):
            ms.classify('ALL', 'MD3BBS', DISTS, KNOWN, own='MD2BBS')        # another box: no distributor
        self.assertEqual(ms.classify('KARL', 'MD2BBS', DISTS, KNOWN, own='MD2BBS').typ, 'P')


class TestBbsLookups(unittest.TestCase):
    def test_is_rubric_from_the_db_cached(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._logTag = ''
        b._db = MagicMock()
        b._db.bbs_web_rubrics.return_value = [('FUNK', 3), ('ALL', 9)]
        self.assertTrue(b.is_rubric('funk'))
        self.assertFalse(b.is_rubric('KARL'))
        self.assertEqual(b._db.bbs_web_rubrics.call_count, 1)
        b._db.bbs_web_rubrics.side_effect = RuntimeError('db off')
        b._rubric_cache = None
        self.assertFalse(b.is_rubric('FUNK'))

    def test_is_user_call(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        db = MagicMock()
        db.get_entry.side_effect = lambda call, add_new=False: object() if call == 'INFO' else None
        b.get_userDB = lambda: db
        self.assertTrue(b.is_user_call('INFO'))
        self.assertFalse(b.is_user_call('ALL'))
        db.get_entry.assert_called_with('ALL', add_new=False)


class TestSmtpClassify(unittest.TestCase):
    def cls(self, local, domain):
        return ms.classify(local, domain, DISTS, KNOWN)

    def test_the_user_bug(self):
        self.assertEqual(self.cls('SYSOP', 'MD2BBS'), ms.Rcpt('P', 'SYSOP', 'MD2BBS', 'SYSOP@MD2BBS'))
        self.assertEqual(self.cls('SYSOP', 'MD2BBS.#XX.DEU.EU').typ, 'P')
        self.assertEqual(self.cls('SYSOP', '').typ, 'P')

    def test_cb_and_number_calls(self):
        for local, domain in (('KARL', 'MD2BBS'), ('KARL', 'HANSBX'), ('KARL', 'HANSBX.#BY.DEU.EU'),
                              ('12', 'MD2BBS'), ('12', 'HANSBX'), ('MD2ABC', 'HANSBX')):
            with self.subTest(local=local, domain=domain):
                self.assertEqual(self.cls(local, domain), ms.Rcpt('P', local, domain, f'{local}@{domain}'))

    def test_real_bulletin(self):
        self.assertEqual(self.cls('ALL', 'WW'), ms.Rcpt('B', 'ALL', 'WW', 'ALL@WW'))
        self.assertEqual(self.cls('KARL', 'DEU').typ, 'B')                 # a distributor wins

    def test_still_refused(self):
        for local, domain, status in (('SYSOP', 'GMX.DE', '5.7.1'), ('KARL', 'GMX.DE', '5.7.1'),
                                      ('MD2ABC', 'EXAMPLE.ORG', '5.7.1'), ('KARL', 'UNKNWN', '5.7.1'),
                                      ('SYSOP', '#XX.EU', '5.7.1'),
                                      ('ALL', 'EU', '5.7.1'), ('ALL', '', '5.1.3'), ('KARL', '', '5.1.3')):
            with self.subTest(local=local, domain=domain), self.assertRaises(ms.Refused) as ref:
                self.cls(local, domain)
            self.assertEqual(ref.exception.status, status)

    def test_unknown_cb_box_is_no_packet_address(self):
        """ fail closed: without the forward partner a BBS without a digit is no packet BBS """
        with self.assertRaises(ms.Refused) as ref:
            ms.classify('KARL', 'HANSBX.#BY.DEU.EU', DISTS, ['MD2BBS'])
        self.assertEqual(ref.exception.event, 'relay')


class FakeBBS:
    def __init__(self):
        self.checked = []

    def get_pms_cfg(self):
        return {'user': 'MD2BBS', 'web_bl_dist': list(DISTS)}

    def get_fwd_partner_calls(self):
        return ['HANSBX', 'MD3BBS']

    def check_address(self, typ, to, at=''):
        self.checked.append((typ, to, at))
        return {'ok': True}

    def is_rubric(self, name):
        return name == 'FUNK'

    def is_user_call(self, call):
        return False


class TestSubmitterRcpt(unittest.TestCase):
    def test_rcpt_end_to_end(self):
        bbs = FakeBBS()
        s = ms.Submitter(lambda: bbs, lambda: None, {}, rights=lambda call: ['SP', 'SB'])
        for arg, typ in (('<sysop@md2bbs>', 'P'), ('<sysop@md2bbs.#xx.deu.eu>', 'P'), ('<karl@hansbx>', 'P'),
                         ('<12@md2bbs>', 'P'), ('<all@ww>', 'B'), ('<all@md2bbs>', 'B'), ('<funk@md2bbs>', 'B')):
            with self.subTest(arg=arg):
                self.assertEqual(s.rcpt('MD2XYZ', arg, {}).typ, typ)
        self.assertIn(('P', 'SYSOP', 'MD2BBS.#XX.DEU.EU'), bbs.checked)
        with self.assertRaises(ms.Refused) as ref:
            s.rcpt('MD2XYZ', '<sysop@gmx.de>', {})
        self.assertEqual((ref.exception.status, ref.exception.event), ('5.7.1', 'relay'))


class TestBoxS(unittest.TestCase):
    def _s(self, addr, cfg=None, partners=()):
        c, _ = make_cli('BOX', allowed=['SP', 'SB', 'LL'])
        bbs = MagicMock()
        bbs.get_pms_cfg.return_value = dict({'user': 'MD2BBS', 'web_bl_dist': ['WW'], 'local_dist': ['DEU'],
                                             'local_theme': ['TEST']}, **(cfg or {}))
        bbs.get_fwd_partner_calls.return_value = list(partners)
        bbs.is_rubric = lambda name: name == 'FUNK'
        bbs.is_user_call = lambda call: False
        c._port_handler = MagicMock(get_bbs=MagicMock(return_value=bbs))
        c._cmd_box_sp = MagicMock(return_value='SP')
        c._cmd_box_sb = MagicMock(return_value='SB')
        c._parameter = [w.encode() for w in addr.split(' ')] if addr else []
        return c._cmd_box_s()

    def test_same_rule_as_smtp(self):
        for addr, cmd in (('SYSOP', 'SP'), ('sysop @ MD2BBS', 'SP'), ('SYSOP@MD2BBS.#XX.DEU.EU', 'SP'),
                          ('KARL@MD2BBS', 'SP'), ('KARL@HANSBX', 'SP'), ('12@MD2BBS', 'SP'), ('MD2DEF', 'SP'),
                          ('ALL@WW', 'SB'), ('KARL@DEU', 'SB'), ('ALL', 'SB'), ('TEST@MD2BBS', 'SB'),
                          ('KARL@UNKNWN', 'SB'), ('ALL@MD2BBS', 'SB'), ('INFO@MD2BBS.#XX.DEU.EU', 'SB'),
                          ('FUNK@MD2BBS', 'SB'), ('KARL@MD2BBS.#XX.DEU.EU', 'SP')):
            with self.subTest(addr=addr):
                self.assertEqual(self._s(addr, partners=('HANSBX',)), cmd)

    def test_without_the_partner_a_cb_box_is_a_distributor(self):
        self.assertEqual(self._s('KARL@HANSBX'), 'SB')


if __name__ == '__main__':
    unittest.main()
