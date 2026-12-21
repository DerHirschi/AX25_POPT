"""PRIO 19 S7: PoPT <-> PoPT BBS login end to end, both roles with the real CLI code.

The client is a station CLI on our own outgoing connection with auto login (cliMain state 6,
BaycomLogin); the server is the BOX CLI with a BBS user password (state 15, bbs_user_login).
Their bytes are wired directly, no port, no timer. Calls are invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_user_login as ul
from cli_fake import make_cli
from test_bbs_user_login import PW, FakeSecurity, FakeUserDB, ent

CLIENT_CALL = 'MD3USR-2'
BBS_CALL = 'MD1BBS'


class Interop(unittest.TestCase):
    def setUp(self):
        ul.reset()
        self.reports = []
        self.sec = FakeSecurity(self.reports)
        for p in (patch('cli.cli_frontends.cliBOX.get_security', return_value=self.sec),
                  patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE'])):
            p.start()
            self.addCleanup(p.stop)

    # --- the two stations --------------------------------------------------------------------
    def server(self, pw=PW, typ='BAYCOM', prompt_call=BBS_CALL):
        c, sent = make_cli('BOX', call=CLIENT_CALL)
        c._connection.is_incoming_conn = True
        c._user_db = FakeUserDB({'MD3USR': ent(pw=pw, typ=typ)})
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': prompt_call, 'regio': 'TEST', 'fwd_bbs_cfg': {}}
        bbs.bbs_id_flag = b'[PoPT-2.127-BFHM$]'
        bbs.get_new_pn_count_by_call.return_value = 0
        c._bbs_call = prompt_call
        c._aprs_chat_cmds = MagicMock()
        c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
        c._c_text = 'Welcome C-TEXT\r'
        c._user_db_ent.PRmail = 'MD3USR@MD1BBS.TEST'
        return c, sent

    def client(self, pw=PW, typ='BAYCOM', incoming=False, autologin=True):
        c, sent = make_cli('SYSOP', call=BBS_CALL)
        c._connection.is_incoming_conn = incoming
        ent_ = c._user_db_ent
        ent_.sys_pw = pw
        ent_.sys_pw_type = typ
        ent_.sys_pw_parm = [1, 20, 'SYS']
        ent_.sys_pw_autologin = autologin
        started = c._baycom_auto_login()
        return c, sent, started

    def run_link(self, srv, srv_sent, cli_, cli_sent, rounds=6):
        """ Server connects first (challenge), then the bytes go back and forth. Returns what the
            client received (= everything the server sent). """
        srv._s0()
        to_client = []
        for _ in range(rounds):
            if not srv_sent and not cli_sent:
                break
            data, srv_sent[:] = b''.join(srv_sent), []
            if data:
                to_client.append(data)
                cli_.cli_exec(data)
            data, cli_sent[:] = b''.join(cli_sent), []
            if data:
                srv.cli_exec(data)
        return b''.join(to_client).decode()

    # --- tests -------------------------------------------------------------------------------
    def check_ok(self, typ):
        srv, srv_sent = self.server(typ=typ)
        cli_, cli_sent, started = self.client(typ=typ)
        self.assertTrue(started)
        with self.assertLogs('PoPT', level='INFO'):
            got = self.run_link(srv, srv_sent, cli_, cli_sent)
        self.assertIn('Welcome C-TEXT', got)
        self.assertEqual(srv.state_index, 1)
        self.assertEqual([r[1] for r in self.reports], ['login_ok'])
        self.assertEqual(self.reports[0][2], {'method': typ})
        self.assertIsNone(cli_._sys_login)              # client done, back to normal input
        self.assertEqual(cli_.state_index, 1)

    def test_baycom_both_roles(self):
        self.check_ok('BAYCOM')

    def test_md5_both_roles(self):
        self.check_ok('MD5')

    def test_baycom_many_times(self):
        """ Random positions: every challenge must be answered right, not only a lucky one. """
        for _ in range(25):
            ul.reset()
            self.reports.clear()
            self.check_ok('BAYCOM')

    def check_refused(self, srv_kw, cli_kw):
        srv, srv_sent = self.server(**srv_kw)
        cli_, cli_sent, _ = self.client(**cli_kw)
        with patch.object(logging.getLogger('PoPT'), 'disabled', True):
            got = self.run_link(srv, srv_sent, cli_, cli_sent)
        self.assertNotIn('Welcome C-TEXT', got)
        self.assertNotIn('login_ok', [r[1] for r in self.reports])
        return got

    def test_wrong_password_is_refused_once(self):
        for typ in ('BAYCOM', 'MD5'):
            self.reports.clear()
            got = self.check_refused(dict(typ=typ), dict(pw='WrongPw4711x', typ=typ))
            self.assertEqual([r[1] for r in self.reports], ['login_fail'])   # one try, no loop
            self.assertIn('Login failed', got)

    def test_md5_prompt_of_another_call_gets_no_answer(self):
        """ A station that is not the one we called must not get an MD5 answer (no relay oracle). """
        srv, srv_sent = self.server(typ='MD5', prompt_call='MD9OTH')
        cli_, cli_sent, _ = self.client(typ='MD5')
        srv._s0()
        prompt = b''.join(srv_sent)
        srv_sent.clear()
        cli_.cli_exec(prompt)
        self.assertFalse(any(len(s.strip()) == 32 for s in b''.join(cli_sent).split(b'\r')))

    def test_incoming_connection_never_answers(self):
        """ Review R18 M3b: no auto login on an incoming connection, whatever the peer sends. """
        srv, srv_sent = self.server(typ='MD5')
        cli_, cli_sent, started = self.client(typ='MD5', incoming=True)
        self.assertFalse(started)
        srv._s0()
        cli_.cli_exec(b''.join(srv_sent))
        self.assertFalse(any(len(s.strip()) == 32 for s in b''.join(cli_sent).split(b'\r')))

    def test_type_mismatch_does_not_log_in(self):
        """ Client set to BAYCOM, BBS asks MD5 (and the other way): no login, no endless loop. """
        for srv_typ, cli_typ in (('MD5', 'BAYCOM'), ('BAYCOM', 'MD5')):
            self.reports.clear()
            self.check_refused(dict(typ=srv_typ), dict(typ=cli_typ))
            self.assertEqual(self.reports, [])           # the client did not answer at all

    def test_no_autologin_user_types_by_hand(self):
        srv, srv_sent = self.server()
        cli_, cli_sent, started = self.client(autologin=False)
        self.assertFalse(started)
        srv._s0()
        cli_.cli_exec(b''.join(srv_sent))
        self.assertEqual(srv.state_index, 15)            # BBS still waits for the answer
        self.assertEqual(self.reports, [])


if __name__ == '__main__':
    unittest.main()
