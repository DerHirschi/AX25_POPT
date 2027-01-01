"""
R83-1 C4 / C5 (KOORDINATION>CORE-346).
C4: the partner sends an S&F password challenge behind its SID and we do not answer it (S&F password off for it,
another type set, or no BBS password in the UserDB): before only a BBS log line - now also a line in the monitor of
the GUI (core_api.sysmsg_to_gui, local and remote), in the GUI language. Never a password or an answer in it.
C5 (decision of the coordination): on our own outgoing terminal connection the login question of a BBS (BayCom
positions / MD5) is answered by itself ONLY if the station is a forward partner with an S&F password type set and
its BBS password is in the UserDB; no new setting; no sysop right comes of it; the answer is never logged.
Calls MD<n>xxx, invented passwords.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs.bbs_fwd_connection import BBSConnection
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cli.cli_main import login_pw as lp
from cli_fake import make_cli

PW = 'ABCDEFGHIJKLM'
CALL = 'MD2BBS'
BAYCOM_PROMPT = f'{CALL}> 04 02 05 06 03\r'     # positions 4 2 5 6 3 -> DBEFC
MD5_PROMPT = f'{CALL}> [1234567890]\r'


class _Rec(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def _udb(ent):
    return SimpleNamespace(get_entry=lambda call, add_new=True: ent if str(call).split('-')[0] == CALL else None)


class TestFwdWarnInGui(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1)     # English
        p.start()
        self.addCleanup(p.stop)

    def answer(self, sf_type, rest, pw=PW):
        shown = []
        ent = SimpleNamespace(bbs_pw=pw) if pw else None
        fake = SimpleNamespace(_tx=True, _fwd_cfg={'dest_call': CALL, 'sf_pw_type': sf_type}, _userDB=_udb(ent),
                               _dest_bbs_call=CALL, _sid_rest=rest, _logTag='',
                               _bbs=SimpleNamespace(_port_handler=SimpleNamespace(
                                   api=SimpleNamespace(sysmsg_to_gui=shown.append))))
        fake._fwd_pw_gui_warn = lambda *a: BBSConnection._fwd_pw_gui_warn(fake, *a)
        return BBSConnection._fwd_pw_answer(fake), shown

    def test_off_but_asked(self):
        out, shown = self.answer('OFF', ' 7 23 49 87 34')
        self.assertEqual(out, b'')
        self.assertEqual(len(shown), 1)
        self.assertIn(CALL, shown[0])
        self.assertIn('BAYCOM', shown[0])
        self.assertIn('off', shown[0])

    def test_other_type(self):
        out, shown = self.answer('MD5', ' 7 3 9 8 4')
        self.assertEqual(out, b'')
        self.assertEqual(shown, [f'*** S&F {CALL}: partner asks BAYCOM, set is MD5 - no answer'])

    def test_no_bbs_password(self):
        out, shown = self.answer('MD5', '[1234567890]', pw='')
        self.assertEqual(out, b'')
        self.assertEqual(shown, [f'*** S&F {CALL}: partner asks MD5, no BBS password in the UserDB - no answer'])

    def test_no_challenge_no_line_and_a_fitting_one_is_answered(self):
        self.assertEqual(self.answer('OFF', ''), (b'', []))
        out, shown = self.answer('BAYCOM', ' 4 2 5 6 3')
        self.assertEqual(shown, [])
        self.assertIn(b'DBEFC', out)
        for _typ, rest in (('MD5', '[1234567890]'),):
            out, shown = self.answer('MD5', rest)
            self.assertEqual(shown, [])
            self.assertEqual(out, b' ' + lp.md5_response('1234567890', PW).encode())

    def test_all_languages_have_the_lines(self):
        from fnc.str_fnc import get_strTab
        for key, n in (('bbs_sfpw_off', 2), ('bbs_sfpw_type', 3), ('bbs_sfpw_nopw', 2)):
            for lang in range(11):
                text = get_strTab(key, lang, warning=False)
                self.assertNotEqual(text, key, (key, lang))
                self.assertIn(CALL, text.format(CALL, *(['X'] * (n - 1))), (key, lang))


class TestTerminalAutoAnswer(unittest.TestCase):
    def cli(self, sf_type='BAYCOM', pw=PW, partner=True, outgoing=True, sys_auto=False):
        c, _ = make_cli('SYSOP', call=CALL)
        c._connection.is_incoming_conn = not outgoing
        for attr in ('call_by_line', 'call_by_reconnect', 'call_by_alias', 'call_unproven', 'auto_login_off'):
            setattr(c._connection, attr, False)
        c._connection.bbs_connection = None
        c._connection._fwd_connect = None
        c._connection.requested_call = CALL
        c._user_db_ent.sys_pw_autologin = sys_auto
        ent = SimpleNamespace(bbs_pw=pw) if pw else None
        c._user_db = _udb(ent)
        fwd = {CALL: {'dest_call': CALL, 'sf_pw_type': sf_type}} if partner else {}
        c._port_handler.get_bbs.return_value.get_pms_cfg.return_value = {'user': 'MD1BBS', 'fwd_bbs_cfg': fwd}
        c._sys_login = None
        p = mock.patch('core.auto_login_gate.is_blocked', return_value=False)
        p.start()
        self.addCleanup(p.stop)
        return c

    def run_prompt(self, c, prompt):
        rec = _Rec()
        logger.addHandler(rec)
        self.addCleanup(logger.removeHandler, rec)
        c._raw_input = prompt.encode()
        return c._s6(), rec.lines

    def test_baycom_answered_once_no_sysop_right_not_logged(self):
        c = self.cli()
        self.assertTrue(c._baycom_auto_login())
        out, lines = self.run_prompt(c, BAYCOM_PROMPT)
        self.assertEqual(out, 'DBEFC\r')
        self.assertFalse(getattr(c, 'sysop_priv', False))
        self.assertIsNone(c._sys_login)
        self.assertFalse(any('DBEFC' in line for line in lines), lines)

    def test_md5_answered(self):
        c = self.cli('MD5')
        self.assertTrue(c._baycom_auto_login())
        answer = lp.md5_response('1234567890', PW)
        out, lines = self.run_prompt(c, MD5_PROMPT)
        self.assertEqual(out, answer + '\r')
        self.assertFalse(getattr(c, 'sysop_priv', False))
        self.assertFalse(any(answer in line for line in lines), lines)

    def test_not_without_type_password_partner_or_on_incoming(self):
        for kw in (dict(sf_type='OFF'), dict(pw=''), dict(partner=False), dict(outgoing=False)):
            with self.subTest(**kw):
                c = self.cli(**kw)
                self.assertFalse(c._baycom_auto_login())
                self.assertIsNone(c._sys_login)

    def test_sys_auto_login_keeps_its_way(self):
        c = self.cli(sys_auto=True)
        c._user_db_ent.sys_pw = 'ZYXWVUTSRQPON'
        c._user_db_ent.sys_pw_parm = [1, 0, '']
        with mock.patch.object(c, '_legacy_auto_login_ok', return_value=False):
            self.assertTrue(c._baycom_auto_login())
        self.assertNotIn('_bbs_pw_login', c.__dict__)


if __name__ == '__main__':
    unittest.main()
