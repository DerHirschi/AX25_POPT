import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
B6 / Audit Z2 (KOORDINATION>CLI-76, USERDB>CLI-17): the UserDB field 'system profile' decides the login forms.
The sysop's choice wins; empty = detection over the first text of our own connection; nothing found = 'bpq'
as before. Only the forms (command word, answer form, success word), never password type or rights.
Invented values only: callsigns MD<n>xxx, made-up password.
"""
import unittest
from unittest import mock

from cli.cli_main.BaycomLogin import BaycomLogin
from cli_fake import make_cli
from UserDB import sysprofile_detect as sd
from UserDB.UserDBmain import USER_DB

PW = 'ABCDEFGHIJKLM'
CALL = 'MD2BBS'
PROMPT = 'MD2GW:MD2BBS} 04 02 05 06 03\r'


def login(vals=None):
    return BaycomLogin(sys_pw=PW, sys_pw_parm=[5, 80, ''], expected_call=CALL, login_vals=vals)


class TestBaycomLoginForms(unittest.TestCase):
    def test_default_is_bpq_as_before(self):
        self.assertEqual(login().step(PROMPT), 'PASSWORD DBEFC\r')

    def test_profile_answer_form_chars(self):
        vals = {'cmd': 'SYS', 'answer_form': 'chars', 'ok_text': 'Ok'}
        self.assertEqual(login(vals).step(PROMPT), 'DBEFC\r')
        self.assertEqual(login(lambda: vals).step(PROMPT), 'DBEFC\r')       # resolved when the prompt comes

    def test_broken_values_fall_back_to_bpq(self):
        def broken():
            raise RuntimeError('profile gone')
        for vals in (broken, 'x', 42):
            self.assertEqual(login(vals).step(PROMPT), 'PASSWORD DBEFC\r', vals)


class TestCliProfile(unittest.TestCase):
    def cli(self, outgoing=True):
        c, _ = make_cli('SYSOP', call=CALL)
        c._connection.is_incoming_conn = not outgoing
        for attr in ('call_by_line', 'call_by_reconnect', 'call_by_alias', 'call_unproven'):
            setattr(c._connection, attr, False)
        c._connection._fwd_connect = None
        return c

    def test_sysop_choice_decides(self):
        """ UserDB field set to 'popt' (answer: characters only) -> that login form; the real resolver """
        c = self.cli()
        with mock.patch.object(USER_DB, 'get_sys_profile', return_value='popt'):
            vals = c._profile_login_values()
        self.assertEqual((vals['cmd'], vals['answer_form']), ('SYS', 'chars'))

    def test_empty_field_detects_else_bpq(self):
        c = self.cli()
        with mock.patch.object(USER_DB, 'get_sys_profile', return_value=''):
            self.assertEqual(c._profile_login_values()['cmd'], 'PASSWORD')      # nothing seen: bpq as before
            seen = []
            with mock.patch.object(USER_DB, 'login_profile_id',
                                   side_effect=lambda call, inp=None, default='bpq': seen.append((call, inp)) or 'tnn'):
                c._feed_banner(b'\r\nMD2GW:MD2BBS} BPQ32 Version 6.0.24\r')
                vals = c._profile_login_values()
        self.assertEqual(vals['answer_form'], 'chars')
        self.assertEqual(seen[0][0], CALL)
        self.assertIn('MD2GW:MD2BBS} BPQ32 Version 6.0.24', seen[0][1].banner_lines)

    def test_resolver_error_is_bpq(self):
        c = self.cli()
        with mock.patch.object(USER_DB, 'login_profile_id', side_effect=RuntimeError('db')), \
                self.assertLogs(level='ERROR'):
            self.assertEqual(c._profile_login_values()['cmd'], 'PASSWORD')

    def test_auto_login_uses_the_profile_at_prompt_time(self):
        """ the login object is built at connect time; the forms come when the prompt does """
        c = self.cli()
        c._user_db_ent.sys_pw = PW
        c._user_db_ent.sys_pw_parm = [5, 80, '']
        c._user_db_ent.sys_pw_autologin = True
        with mock.patch.object(c, '_auto_login_allowed', return_value=True), \
                mock.patch.object(c, '_legacy_auto_login_ok', return_value=False):
            self.assertTrue(c._baycom_auto_login())
        with mock.patch.object(USER_DB, 'get_sys_profile', return_value='popt'):
            self.assertEqual(c._sys_login.step(PROMPT), 'DBEFC\r')

    def test_no_note_after_a_call_switch_or_hop(self):
        """ SECURITY>CLI-29: the first text may be of another station """
        from types import SimpleNamespace
        cases = [('call_by_line', True), ('call_by_reconnect', True), ('call_by_alias', True),
                 ('call_unproven', True), ('_fwd_connect', SimpleNamespace(hops=['MD5GW']))]
        for attr, value in cases:
            c = self.cli()
            setattr(c._connection, attr, value)
            with mock.patch.object(USER_DB, 'note_profile_seen') as note:
                c._feed_banner(b'x' * (sd.BANNER_MAX + 10))
            self.assertEqual(note.call_count, 0, attr)

    def test_detection_noted_once_on_own_connection_only(self):
        for outgoing, calls in ((True, 1), (False, 0)):
            c = self.cli(outgoing)
            with mock.patch.object(USER_DB, 'note_profile_seen') as note:
                c._feed_banner(b'MD2GW:MD2BBS} BPQ32 Version 6.0.24\r')
                c._feed_banner(b'x' * (sd.BANNER_MAX + 10))          # collector full: detection noted
                c._feed_banner(b'more text\r')
            self.assertEqual(note.call_count, calls, outgoing)
            if calls:
                self.assertIs(note.call_args.kwargs.get('own_conn'), True)


if __name__ == '__main__':
    unittest.main()
