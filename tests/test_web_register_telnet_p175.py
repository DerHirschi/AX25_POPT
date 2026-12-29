""" PRIO 175 (SKIZZE_P175_TELPW §3/§8/§9, SECURITY>USERDB-50): "telnet password forgotten" over the BBS-Web page,
confirmed by WEBCODE on the air - web/register.py target 'telnet', the route and the page. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import re
import unittest
from unittest import mock

from web import register
from web.register import (CONF_LOGIN, CONF_NO, CONF_OK, CONF_TELNET_OK, REG_BAD_TARGET, REG_OK, REG_WAIT,
                          START_FREE, TARGET_TELNET, Registrations, TelnetRights, box_text)
from tests.test_web_register import PW, Clock, MemAccounts, Sec, fast_hash

CALL = 'MD3TEL'
TPW = 'telnet-neu-77'
IP, IP2 = '198.51.100.20', '203.0.113.9'


class FakeTelnet:
    """ the user DB side as register.py sees it """

    def __init__(self, allowed='', set_answer=''):
        self.allowed = allowed
        self.set_answer = set_answer
        self.asked, self.set_calls, self.hashed = [], [], []

    def password_error(self, call, password):
        return 'tn_pw_short' if len(password) < 6 else ''

    def hash(self, password):
        self.hashed.append(password)
        return 'pbkdf2_sha256$1000$c2FsdA$' + str(len(self.hashed))

    def reset_allowed(self, call):
        self.asked.append(call)
        return self.allowed

    def set_confirmed(self, call, pw_hash, *, bbs_login_proven, ip, via, notify):
        self.set_calls.append((call, pw_hash, bbs_login_proven, ip, via))
        if bbs_login_proven is not True:
            return 'telnet_reset_login'
        return self.set_answer


def regs(telnet, **kw):
    accounts = MemAccounts(**{CALL: dict(web_state='full', web_pw_hash='x')})
    reg = Registrations(accounts, Sec(), clock=Clock(), telnet=telnet, **kw)
    return reg, accounts


class TestStart(unittest.TestCase):
    def test_telnet_code(self):
        tel = FakeTelnet()
        reg, accounts = regs(tel)
        result, key, code, valid = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)
        self.assertEqual((result, key), (REG_OK, ''))
        self.assertTrue(code)
        self.assertEqual(tel.asked, [CALL])                     # MUSS 2 at the start
        self.assertEqual(tel.hashed, [TPW])                     # the telnet hash, the clear text goes nowhere
        self.assertEqual(reg.list_open()[0]['target'], TARGET_TELNET)
        self.assertNotIn(TPW, repr(reg.security.audits))
        self.assertEqual(accounts.writes, [])                   # nothing written before the radio says so

    def test_telnet_rules_not_web_rules(self):
        reg, _ = regs(FakeTelnet())
        self.assertEqual(reg.start(CALL, 'abc', True, IP, target=TARGET_TELNET)[:2], ('tn_pw_short', 'tn_pw_short'))
        self.assertEqual(reg.start(CALL, 'sechs6', True, IP, target=TARGET_TELNET)[0], REG_OK)   # 6 ok for telnet
        self.assertNotEqual(reg.start(CALL, 'sechs6', True, IP)[0], REG_OK)                    # not for the web

    def test_refused_at_the_start(self):
        """ SECURITY>WEB-98 SOLL 1: sysop, off, blocked / no entry - the same answer (key and text); only the audit
        tells them apart """
        answers = set()
        for why in ('telnet_reset_sysop', 'telnet_reset_off', 'tn_err_call'):
            with self.subTest(why=why):
                tel = FakeTelnet(allowed=why)
                reg, _ = regs(tel)
                answer = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)
                answers.add(answer)
                self.assertEqual(tel.hashed, [])                # no hash slot used
                self.assertEqual(reg.list_open(), [])
                fail = [a for a in reg.security.audits if a[0] == 'web_register_fail']
                self.assertEqual(fail[0][2]['why'], why)
        self.assertEqual(answers, {(register.TELNET_REFUSED, register.TELNET_REFUSED, '', 0)})

    def test_refusals_count_per_ip(self):
        """ asking which calls may is as slow as starting (the IP wait), and uses no quota of all clients """
        reg, _ = regs(FakeTelnet(allowed='telnet_reset_sysop'))
        for _ in range(START_FREE):
            reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)
        self.assertEqual(reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[0], REG_WAIT)
        self.assertEqual(len(reg._starts), 0)

    def test_check_broken_fails_closed(self):
        tel = FakeTelnet()
        tel.reset_allowed = mock.Mock(side_effect=RuntimeError('db'))
        reg, _ = regs(tel)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[0], 'telnet_reset_sysop')

    def test_unknown_target(self):
        reg, _ = regs(FakeTelnet())
        for target in ('mail', '', None, 'TELNET'):
            self.assertEqual(reg.start(CALL, TPW, True, IP, target=target)[0], REG_BAD_TARGET)

    def test_own_one_replaced_per_target(self):
        """ SOLL 2: a new reset of the same client, call and target replaces the old; the web one stays """
        reg, _ = regs(FakeTelnet())
        with fast_hash():
            reg.start(CALL, PW, True, IP)
        first = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[2]
        second = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[2]
        self.assertEqual(sorted(r['target'] for r in reg.list_open()), ['telnet', 'web'])
        self.assertNotEqual(first, second)
        self.assertEqual(reg.confirm(CALL, first, login_required=True, logged_in=True), CONF_NO)


class TestConfirm(unittest.TestCase):
    def started(self, **kw):
        tel = FakeTelnet(**kw)
        reg, accounts = regs(tel)
        code = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[2]
        return reg, accounts, tel, code

    def test_set_after_the_bbs_login(self):
        reg, accounts, tel, code = self.started()
        self.assertEqual(reg.confirm(CALL, code, login_required=True, logged_in=True, channel='port 1'),
                         CONF_TELNET_OK)
        self.assertEqual(tel.set_calls, [(CALL, 'pbkdf2_sha256$1000$c2FsdA$1', True, IP, 'port 1')])
        self.assertEqual(accounts.writes, [])                   # the web account is not touched
        self.assertIn(('web_confirm', CALL, {'target': 'telnet', 'via': 'port 1'}), reg.security.audits)
        self.assertFalse(reg.is_open(CALL))                     # used up

    def test_without_a_bbs_password_used_up(self):
        """ MUSS 1: no BBS password - no proof; the sysop's text, the code is gone, audit _fail """
        reg, _, tel, code = self.started()
        self.assertEqual(reg.confirm(CALL, code, login_required=False, logged_in=False), 'telnet_reset_login')
        self.assertFalse(tel.set_calls[0][2])
        self.assertFalse(reg.is_open(CALL))
        self.assertIn('web_confirm_fail', reg.security.actions())
        self.assertIn('Sysop', box_text('telnet_reset_login', 'de'))

    def test_bbs_password_not_logged_in(self):
        reg, _, tel, code = self.started()
        self.assertEqual(reg.confirm(CALL, code, login_required=True, logged_in=False), CONF_LOGIN)
        self.assertEqual(tel.set_calls, [])
        self.assertTrue(reg.is_open(CALL))                      # as for the web: log in and type it again

    def test_refused_at_confirm_used_up(self):
        reg, _, _, code = self.started(set_answer='telnet_reset_sysop')    # MUSS 2 again at confirm
        self.assertEqual(reg.confirm(CALL, code, login_required=True, logged_in=True), 'telnet_reset_sysop')
        self.assertFalse(reg.is_open(CALL))

    def test_setter_broken(self):
        reg, _, tel, code = self.started()
        tel.set_confirmed = mock.Mock(side_effect=OSError('disk'))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(reg.confirm(CALL, code, login_required=True, logged_in=True), register.CONF_ERROR)

    def test_web_code_never_sets_telnet_and_back(self):
        tel = FakeTelnet()
        reg, accounts = regs(tel)
        with fast_hash():
            web_code = reg.start(CALL, PW, True, IP2)[2]
        tel_code = reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[2]
        self.assertEqual(reg.confirm(CALL, web_code, login_required=True, logged_in=True), CONF_OK)
        self.assertEqual(tel.set_calls, [])
        self.assertEqual(reg.list_open()[0]['target'], 'telnet')   # its own code still open
        writes = len(accounts.writes)
        self.assertEqual(reg.confirm(CALL, tel_code, login_required=True, logged_in=True), CONF_TELNET_OK)
        self.assertEqual(len(accounts.writes), writes)

    def test_box_texts(self):
        for lang in ('de', 'en', 'nl'):
            for key in (CONF_TELNET_OK, 'tn_err_call', 'telnet_reset_off', 'telnet_reset_sysop',
                        'telnet_reset_invalid', 'telnet_reset_login'):
                self.assertIn(key, register.BOX_TEXT[lang], (lang, key))
        reg, _, _, code = self.started()
        with mock.patch.object(register, '_ACTIVE', reg):
            ok, text = register.confirm_code(CALL, code, login_required=True, logged_in=True, lang='en')
        self.assertEqual((ok, text), (True, 'Telnet password set.'))


class TestWithTheUserDB(unittest.TestCase):
    """ against DEV-UserDB's setter (rights_manager): only the hash, the mode stays, never a sysop call """

    def setUp(self):
        from ax25.ax25_ports.telnet import telnet_auth
        from tests.test_userdb_p175_telpw import FakeDB, OWN
        self.auth = telnet_auth
        self.db = FakeDB()
        self.pn = []
        sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)
        self.reg = Registrations(MemAccounts(), Sec(), clock=Clock(), telnet=TelnetRights(self.db, OWN),
                                 notify=lambda *a: self.pn.append(a))

    def test_reset(self):
        ent = self.db.add(CALL, telnet_access='call')
        code = self.reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[2]
        self.assertTrue(code)
        self.assertEqual(self.reg.confirm(CALL, code, login_required=True, logged_in=True, channel='port 1'),
                         CONF_TELNET_OK)
        self.assertTrue(self.auth.verify_password(TPW, ent.telnet_pw_hash))
        self.assertEqual(ent.telnet_access, 'call')             # F1: the mode stays
        self.assertEqual([p[:2] for p in self.pn], [(CALL, 'telnet_pw_reset')])
        self.assertNotIn(TPW, repr(self.pn))

    def test_sysop_call_never(self):
        self.db.add(CALL, telnet_access='password', gui_role='admin')
        self.assertEqual(self.reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[0], 'telnet_reset_sysop')

    def test_no_entry_and_off_answer_as_sysop(self):
        self.assertEqual(self.reg.start(CALL, TPW, True, IP, target=TARGET_TELNET)[0], 'telnet_reset_sysop')
        self.db.add(CALL, telnet_access='off')
        self.assertEqual(self.reg.start(CALL, TPW, True, IP2, target=TARGET_TELNET)[0], 'telnet_reset_sysop')


class TestRouteAndPage(unittest.TestCase):
    def test_route_passes_the_target(self):
        from web.api_bbs import BbsApi
        seen = []

        class Req:
            ip = IP

            def __init__(self, data):
                self._data = data

            def json(self):
                return self._data

        api = BbsApi.__new__(BbsApi)
        api.registrations = mock.Mock()
        api.registrations.start = lambda *a, **kw: seen.append(kw.get('target')) or (REG_BAD_TARGET, 'k', '', 0)
        for data in ({'call': CALL}, {'call': CALL, 'target': 'telnet'}, {'call': CALL, 'target': ['web']},
                     {'call': CALL, 'target': 'mail'}):
            api.register(Req(data))
        self.assertEqual(seen, ['web', 'telnet', '?', '?'])

    def test_page_ids(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'bbs')
        with open(os.path.join(root, 'index.html'), encoding='utf-8') as f:
            html = f.read()
        with open(os.path.join(root, 'bbs.js'), encoding='utf-8') as f:
            js = f.read()
        for name in ('totelnet', 'reg-telnet-note', 'reg-pw-label', 'code-web', 'code-telnet'):
            self.assertIn(f'id="{name}"', html)
            self.assertIn(f"$('{name}')", js)
        self.assertIn('target: target', js)
        for key in ('tn_pw_short', 'tn_pw_call', 'tn_err_call', 'telnet_reset_off', 'telnet_reset_sysop',
                    'telnet_reset_invalid', 'telnet_reset_login'):
            self.assertTrue(re.search(rf'\b{key}:', js), key)


if __name__ == '__main__':
    unittest.main()
