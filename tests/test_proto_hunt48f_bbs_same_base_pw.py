"""Testwache hunt R48 final (H48F-BBS-2): several partner entries with the same base call (spec 'Partner and path
check': the exact SSID picks one). The partner check (is_partner_conn) picks the entry by the FULL call, but the
S&F password challenge (cliBOX._fwd_pw_challenge, self._to_call) and the forward session (BBSConnection ->
BBS.get_fwdCfg(base call)) look the partner up by the BASE call - another entry. An entry with S&F password MD5 is
then served without any password. Invented calls (MD<n>xxx), RFC 5737 addresses, ports 10093+n."""
import cli  # noqa: F401  (import order)
import logging
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from bbs import bbs_fwd_partner as fp
from bbs import bbs_main
from bbs.bbs_fwd_connection import BBSConnection
from cli_fake import make_cli
from tests import test_bbs_fwd_pw_flow as flow

PW = 'Zq7pW3kT9xLm2v'
CFGS = {
    'MD5BOX': {'dest_call': 'MD5BOX', 'port_id': 0, 'axip_add': ('', 0), 'sf_pw_type': 'OFF'},
    'MD5BOX-8': {'dest_call': 'MD5BOX-8', 'port_id': 0, 'axip_add': ('', 0), 'sf_pw_type': 'MD5'},
}


def real_lookup(call):
    """ BBS.get_fwdCfg as in production, on CFGS """
    bbs = object.__new__(bbs_main.BBS)
    bbs._fwd_cfg = CFGS
    return bbs.get_fwdCfg(call)


class TestSameBaseCall(flow.FlowEnv):
    def called(self, call):
        box, sent = make_cli('BOX', call=call)
        box._connection.is_incoming_conn = True
        box._connection.circuit = None
        box._connection.is_local_link = lambda: False
        box._user_db = flow.FakeUserDB({'MD5BOX': NS(bbs_pw=PW, bbs_pw_type='OFF')})
        bbs = box._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': CFGS}
        bbs.features_flag = ['F', 'M', 'H']
        box._s0()
        sid_line = b''.join(sent).decode().split('\r')[0]
        conn = flow.ax25(call, cli_=box)
        fwd_bbs = flow.bbs_obj({}, box._user_db)
        fwd_bbs.get_fwdCfg = real_lookup
        fwd = BBSConnection(fwd_bbs, conn, tx=False)
        return box, sid_line, fwd, conn

    def test_precondition_partner_check_picks_the_ssid_entry(self):
        conn = NS(to_call_str='MD5BOX-8', port_id=0, axip_add=('', 0), own_port=NS(port_kind='', port_typ='KISS'),
                  is_local_link=lambda: False, is_incoming_conn=True)
        self.assertEqual(fp.partner_cfg(CFGS, 'MD5BOX-8')['sf_pw_type'], 'MD5')
        self.assertTrue(fp.is_partner_conn(CFGS, conn))

    def test_challenge_for_the_md5_entry(self):
        # RED: the challenge is looked up for 'MD5BOX' (the entry without password) - no challenge behind our SID
        _box, sid_line, _fwd, _conn = self.called('MD5BOX-8')
        self.assertTrue(sid_line.startswith('[PoPT'), sid_line)
        self.assertRegex(sid_line, r'\$\] \[\d{10}\]$', 'MD5BOX-8 has S&F password MD5: challenge expected')

    def test_session_uses_the_entry_of_the_ssid(self):
        # RED: BBSConnection takes get_fwdCfg('MD5BOX') = the other entry
        _box, _sid, fwd, _conn = self.called('MD5BOX-8')
        self.assertEqual(fwd._fwd_cfg.get('dest_call'), 'MD5BOX-8')

    def test_no_password_no_forward(self):
        # RED: '[SID]' without any answer is taken from MD5BOX-8 although its entry wants MD5
        _box, _sid, fwd, conn = self.called('MD5BOX-8')
        logging.getLogger('BBS').disabled = True
        self.addCleanup(setattr, logging.getLogger('BBS'), 'disabled', False)
        out = self.answer_with(fwd, conn, flow.SID_POPT)
        self.assertIn(b'*** pw failure', out)

    def test_counter_check_entry_without_ssid_unchanged(self):
        _box, sid_line, fwd, _conn = self.called('MD5BOX')
        self.assertTrue(sid_line.endswith('$]'), sid_line)      # entry MD5BOX: no password, no challenge
        self.assertEqual(fwd._fwd_cfg.get('dest_call'), 'MD5BOX')


if __name__ == '__main__':
    unittest.main()
