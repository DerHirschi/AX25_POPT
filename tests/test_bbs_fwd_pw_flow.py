"""PRIO 19: password protected S&F end to end, PoPT <-> PoPT and against OpenBCM lines.

Called side: the real BOX CLI sends our SID with the challenge (cliBOX._s0), the real BBSConnection
(tx=False) checks the answer behind the partner's SID. Calling side: the real BBSConnection (tx=True)
answers the challenge behind the partner's SID. Invented calls only (MD1BBS us, MD7BOX partner).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import hashlib
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_fwd_pw as fp
from bbs.bbs_fwd_connection import BBSConnection
from cli_fake import make_cli

PW = 'k3x9qZt7mWb2Lp'
SID_BCM = '[OpenBCM-1.08-AB1D1FHMRW$]'
SID_POPT = '[PoPTBOX-2.127.34-FMH$]'


class FakeUserDB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=True):
        return self.entries.get(call)


class FakeSec:
    active = True
    engine = SimpleNamespace(enabled=True)

    def __init__(self):
        self.reports = []

    def report(self, service, ip, kind, port_id=-1, call='', **kw):
        self.reports.append((service, kind, call, kw.get('method')))

    @staticmethod
    def login_wait(service, call):
        return 0.0


def bbs_obj(fwd_cfg, user_db):
    bbs = mock.MagicMock()
    bbs.get_fwdCfg = lambda call: dict(fwd_cfg)
    bbs.get_pms_cfg.return_value = {'bin_mode': False}
    bbs.get_userDB.return_value = user_db
    bbs.features_flag = ['F', 'M', 'H']
    bbs.end_fwd_conn.return_value = True
    return bbs


def ax25(call, cli_=None):
    out = []
    conn = SimpleNamespace(to_call_str=call, port_id=0, bbs_connection=None, cli=cli_, axip_add=('', 0),
                           via_calls=[], sent=out, disco=[], is_incoming_conn=True)
    conn.send_data = lambda data: out.append(bytes(data))
    conn.conn_disco = lambda: conn.disco.append(True)
    return conn


class FlowEnv(unittest.TestCase):
    def setUp(self):
        self.sec = FakeSec()
        for p in (mock.patch('bbs.bbs_fwd_connection.get_security', return_value=self.sec),
                  mock.patch('cli.cli_frontends.cliBOX.get_security', return_value=self.sec),
                  mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE'])):
            p.start()
            self.addCleanup(p.stop)
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)

    # --- called side (PoPT is MD1BBS, MD7BOX connects) ---------------------------------------
    def called(self, typ, pw=PW):
        box, sent = make_cli('BOX', call='MD7BOX')
        box._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
        box._user_db = FakeUserDB({'MD7BOX': SimpleNamespace(bbs_pw=pw, bbs_pw_type='OFF')})
        cfg = {'dest_call': 'MD7BOX', 'port_id': 0, 'sf_pw_type': typ}
        bbs = box._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {'MD7BOX': cfg}}
        bbs.features_flag = ['F', 'M', 'H']
        box._connection.circuit = None
        box._s0()
        sid_line = b''.join(sent).decode().split('\r')[0]
        conn = ax25('MD7BOX', cli_=box)
        fwd = BBSConnection(bbs_obj(cfg, box._user_db), conn, tx=False)
        return sid_line, fwd, conn

    def answer_with(self, fwd, conn, line):
        fwd.connection_rx(line.encode() + b'\r')
        fwd.connection_cron()
        return b''.join(conn.sent)

    # --- calling side (PoPT is MD7BOX, connects MD1BBS) --------------------------------------
    def caller(self, typ, pw=PW, partner_lines=''):
        user_db = FakeUserDB({'MD1BBS': SimpleNamespace(bbs_pw=pw, bbs_pw_type='OFF')})
        cfg = {'dest_call': 'MD1BBS', 'port_id': 0, 'sf_pw_type': typ}
        bbs = bbs_obj(cfg, user_db)
        bbs.get_new_pn_count_by_call.return_value = 0
        conn = ax25('MD1BBS')
        fwd = BBSConnection(bbs, conn, tx=True)
        fwd._is_fwd_q = lambda: False
        fwd.connection_rx(partner_lines.encode() + b'\rMD1BBS>\r')
        fwd.connection_cron()
        first = b''.join(conn.sent).decode().split('\r')[0]
        return first, fwd


class TestPoptToPopt(FlowEnv):
    def test_both_methods(self):
        for typ in ('BAYCOM', 'MD5'):
            self.sec.reports.clear()
            sid_line, called, called_conn = self.called(typ)
            self.assertTrue(sid_line.startswith('[PoPT'), sid_line)
            answer_line, _ = self.caller(typ, partner_lines=sid_line)
            self.assertTrue(answer_line.startswith('[PoPT'), answer_line)
            self.assertNotIn(PW, answer_line)
            self.answer_with(called, called_conn, answer_line)
            self.assertEqual(called._state, 3, typ)                     # waits for proposals
            self.assertEqual(called_conn.disco, [])
            self.assertEqual(self.sec.reports, [('bbs_login', 'login_ok', 'MD7BOX', f'FWD-{typ}')])

    def test_wrong_password_is_refused(self):
        for typ in ('BAYCOM', 'MD5'):
            self.sec.reports.clear()
            sid_line, called, called_conn = self.called(typ)
            answer_line, _ = self.caller(typ, pw='Other-Pw-4711', partner_lines=sid_line)
            out = self.answer_with(called, called_conn, answer_line)
            self.assertIn(b'*** pw failure', out)
            self.assertEqual(called_conn.disco, [True])
            self.assertEqual(self.sec.reports, [('bbs_login', 'login_fail', 'MD7BOX', f'FWD-{typ}')])

    def test_partner_without_answer_is_refused(self):
        sid_line, called, called_conn = self.called('MD5')
        out = self.answer_with(called, called_conn, SID_POPT)
        self.assertIn(b'*** pw failure', out)
        self.assertEqual(called_conn.disco, [True])

    def test_no_password_in_userdb_fails_closed(self):
        sid_line, called, called_conn = self.called('MD5', pw='')
        out = self.answer_with(called, called_conn, SID_POPT + ' ' + '0' * 32)
        self.assertIn(b'*** pw failure', out)

    def test_failing_security_wait_refuses_the_try(self):
        """ AP-10 A2 (3): login_wait raises -> this try is refused, the partner tries again later. """
        sid_line, called, called_conn = self.called('MD5')
        answer_line, _ = self.caller('MD5', partner_lines=sid_line)
        def broken(service, call):
            raise RuntimeError('guard broken')
        self.sec.login_wait = broken
        self.sec.reports.clear()
        out = self.answer_with(called, called_conn, answer_line)
        self.assertIn(b'*** pw failure', out)
        self.assertEqual(called_conn.disco, [True])
        self.assertEqual(self.sec.reports, [('bbs_login', 'login_fail', 'MD7BOX', 'FWD-MD5')])

    def test_off_stays_as_before(self):
        sid_line, called, called_conn = self.called('OFF')
        self.assertEqual(fp.split_sid_line(sid_line)[1], '')
        answer_line, _ = self.caller('OFF', partner_lines=sid_line)
        self.assertEqual(fp.split_sid_line(answer_line)[1], '')
        self.answer_with(called, called_conn, answer_line)
        self.assertEqual(called._state, 3)
        self.assertEqual(self.sec.reports, [])


class TestOpenBcmLines(FlowEnv):
    """ Lines as OpenBCM fwd.cpp putsid() writes them. """
    def test_we_answer_openbcm_md5(self):
        answer_line, fwd = self.caller('MD5', partner_lines=SID_BCM + ' [1234567890]')
        self.assertEqual(fwd._dest_stat_id.software, 'OpenBCM')
        expected = hashlib.md5(('1234567890' + PW).encode()).hexdigest()
        self.assertEqual(fp.split_sid_line(answer_line)[1], expected)

    def test_we_answer_openbcm_baycom(self):
        answer_line, _ = self.caller('BAYCOM', partner_lines=SID_BCM + '  1 3 5 7 9')
        _sid, rest = fp.split_sid_line(answer_line)
        self.assertRegex(rest, r'^ [A-Za-z0-9]{30}$')                  # '[SID]  ' + 30 characters
        self.assertIn(PW[0] + PW[2] + PW[4] + PW[6] + PW[8], rest)

    def test_challenge_while_off_gets_plain_sid(self):
        answer_line, fwd = self.caller('OFF', partner_lines=SID_BCM + ' [1234567890]')
        self.assertEqual(fp.split_sid_line(answer_line)[1], '')
        self.assertIsNotNone(fwd._dest_stat_id)                          # SID still recognised

    def test_openbcm_answers_our_challenge(self):
        sid_line, called, called_conn = self.called('MD5')
        challenge = fp.split_sid_line(sid_line)[1]
        bcm_answer = hashlib.md5((challenge[1:-1] + PW).encode()).hexdigest()   # calcMD5pw
        self.answer_with(called, called_conn, SID_BCM + ' ' + bcm_answer)
        self.assertEqual(called._state, 3)


if __name__ == '__main__':
    unittest.main()
