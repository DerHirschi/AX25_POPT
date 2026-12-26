"""KOORDINATION>BBS-42 (live bug): a forward partner on a way that is not allowed (NET/ROM L4 with
fwd_in_l4 off) sent its SID + FA + F> and PoPT went on silently as a BOX user: both sides waited until
the timeout, every 15 min. Now: '*** <reason>' and disconnect, one sysop PN per partner and reason.
Real BOX CLI, FBB-like partner lines over a fake L4 connection. Invented calls only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_user_login as ul
from bbs.bbs_main import BBS
from cli_fake import make_cli
from test_bbs_user_login import FakeSecurity, FakeUserDB, ent

PARTNER = 'MD2BBS'
FBB_LINES = b'[FBB-7.0.10-AB1FHMRX$]\rFA P MD4ABC MD1BBS MD3USR 12_MD2BBS 120\rF> 3C\r'


class Refused(unittest.TestCase):
    def setUp(self):
        ul.reset()
        self.reports = []
        for p in (patch('cli.cli_frontends.cliBOX.get_security', return_value=FakeSecurity(self.reports)),
                  patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=['MD1NODE'])):
            p.start()
            self.addCleanup(p.stop)
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)

    def box(self, cfg=None, l4=True, pw=''):
        c, sent = make_cli('BOX', call=PARTNER)
        c._connection.is_incoming_conn = True
        c._connection.is_local_link = lambda: False
        c._connection.circuit = object() if l4 else None
        c._connection.own_port.port_kind = ''
        c._connection.own_port.port_typ = 'KISS'
        c._user_db = FakeUserDB({PARTNER: ent(pw=pw, typ='BAYCOM' if pw else 'OFF')})
        bbs = c._port_handler.get_bbs.return_value
        fwd = {PARTNER: dict({'dest_call': PARTNER, 'port_id': 0, 'fwd_in_l4': False}, **(cfg or {}))} \
            if cfg is not False else {}
        bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': fwd}
        bbs.bbs_id_flag = b'[PoPT-2.127-FHM$]'
        bbs.get_new_pn_count_by_call.return_value = 0
        c._bbs = bbs
        c._bbs_call = 'MD1BBS'
        c._aprs_chat_cmds = MagicMock()
        c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
        c._c_text = 'Welcome C-TEXT\r'
        c._user_db_ent.PRmail = ''
        c._connection.bbsFwd_start = MagicMock(return_value=True)
        return c, sent, bbs

    def run_partner(self, c, sent, data=FBB_LINES):
        c._s0()
        sent.clear()
        c.cli_exec(data)
        return b''.join(sent)

    def test_l4_partner_refused_cleanly(self):
        c, sent, bbs = self.box()
        out = self.run_partner(c, sent)
        self.assertIn(b'*** Forward over NET/ROM L4 is not enabled here', out)
        self.assertNotIn(b'MD1BBS>', out.split(b'***')[-1])
        self.assertEqual(c._crone_state_index, 100)                          # disconnect
        bbs.note_refused_fwd.assert_called_once()
        self.assertEqual(bbs.note_refused_fwd.call_args[0][2], 'way L4 not allowed')
        c._connection.bbsFwd_start.assert_not_called()

    def test_l4_allowed_starts_the_forward(self):
        c, sent, bbs = self.box({'fwd_in_l4': True})
        self.run_partner(c, sent)
        c._connection.bbsFwd_start.assert_called_once()
        bbs.note_refused_fwd.assert_not_called()

    def test_partner_with_bbs_password_no_login_fail(self):
        c, sent, bbs = self.box(pw='k3x9qZt7mWb2')
        c._s0()                                                              # login challenge
        sent.clear()
        c.cli_exec(FBB_LINES)
        self.assertIn(b'*** Forward over NET/ROM L4', b''.join(sent))
        self.assertNotIn('login_fail', [r[1] for r in self.reports])
        self.assertFalse(ul.is_locked(PARTNER))
        self.assertEqual(c._crone_state_index, 100)

    def test_unknown_bbs(self):
        c, sent, bbs = self.box(cfg=False)
        out = self.run_partner(c, sent)
        self.assertIn(b'*** No forward partner here', out)
        bbs.note_refused_fwd.assert_not_called()

    def test_unknown_bbs_first_contact(self):
        """ F-R3 (TESTBBS>BBS-13): an unknown BBS calls the first time. The language menu ends with
            '>' + CR (an FBB caller sends its SID only after such a line), the SID is refused at once. """
        c, sent, bbs = self.box(cfg=False)
        c._user_db_ent.bbs_newUser = True
        c._s0()
        menu = b''.join(sent)
        self.assertTrue(menu.endswith(b'>\r'), menu[-20:])
        sent.clear()
        c.cli_exec(FBB_LINES)
        out = b''.join(sent)
        self.assertIn(b'*** No forward partner here', out)
        self.assertEqual(c._crone_state_index, 100)                          # disconnect

    def test_new_user_language_choice_still_works(self):
        c, sent, bbs = self.box(cfg=False)
        c._user_db_ent.bbs_newUser = True
        c._s0()
        sent.clear()
        c.cli_exec(b'1\r')
        self.assertNotIn(b'***', b''.join(sent))
        self.assertNotEqual(c._crone_state_index, 100)

    def test_user_lines_stay_user_lines(self):
        c, sent, bbs = self.box()
        c._s0()
        c.cli_exec(b'Hallo\r')
        self.assertNotIn(b'***', b''.join(sent))
        self.assertNotEqual(c._crone_state_index, 100)


class SysopNote(unittest.TestCase):
    def test_once_per_partner_and_reason(self):
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'BBS-Test: '
        bbs.send_sysop_msg = MagicMock()
        cfg = {'dest_call': PARTNER, 'fwd_in_l4': False}
        self.assertTrue(bbs.note_refused_fwd(PARTNER, cfg, 'way L4 not allowed'))
        self.assertFalse(bbs.note_refused_fwd(PARTNER, cfg, 'way L4 not allowed'))
        self.assertTrue(bbs.note_refused_fwd(PARTNER + '-1', cfg, f'call {PARTNER}-1 is not {PARTNER}'))
        self.assertEqual(bbs.send_sysop_msg.call_count, 2)
        msg = bbs.send_sysop_msg.call_args_list[0][1]['msg']
        self.assertIn('fwd_in_l4', msg)
        self.assertIn('NET/ROM', msg)
        self.assertIn(PARTNER, bbs.send_sysop_msg.call_args_list[0][1]['topic'])


class L4StartHint(unittest.TestCase):
    """ (a)+(b) of KOORDINATION>BBS-42: one PN per partner reachable over NET/ROM with fwd_in_l4 off """

    def setUp(self):
        self.cfg = {'fwd_bbs_cfg': {
            'MD2BBS': {'dest_call': 'MD2BBS', 'fwd_in_l4': False},
            'MD5BOX': {'dest_call': 'MD5BOX-1', 'fwd_in_l4': False},     # not reachable
            'MD6BOX': {'dest_call': 'MD6BOX', 'fwd_in_l4': True},        # already allowed
        }}
        self.stored = []
        self.saves = []
        for p in (patch('bbs.bbs_main.POPT_CFG.get_BBS_cfg', side_effect=lambda: __import__('copy').deepcopy(
                            self.stored[-1] if self.stored else self.cfg)),
                  patch('bbs.bbs_main.POPT_CFG.set_BBS_cfg', side_effect=self.stored.append),
                  patch('bbs.bbs_main.POPT_CFG.request_save', side_effect=lambda: self.saves.append(1))):
            p.start()
            self.addCleanup(p.stop)
        logging.getLogger('PoPT').disabled = True
        self.addCleanup(setattr, logging.getLogger('PoPT'), 'disabled', False)
        self.bbs = BBS.__new__(BBS)
        self.bbs._logTag = 'BBS-Test: '
        self.bbs._fwd_cfg = {'MD2BBS': {'dest_call': 'MD2BBS'}}
        self.bbs.send_sysop_msg = MagicMock()
        engine = MagicMock(enabled=True)
        engine.l4_target.side_effect = lambda call: {'MD2BBS': 'MD2BBS', 'MD6BOX': 'MD6BOX'}.get(call, '')
        self.bbs._port_handler = MagicMock()
        self.bbs._port_handler.get_routing_engine.return_value = engine

    def test_once_per_partner(self):
        self.assertEqual(self.bbs._l4_hint_check(), ['MD2BBS'])
        msg = self.bbs.send_sysop_msg.call_args[1]['msg']
        self.assertIn('fwd_in_l4', msg)
        self.assertIn('Accept the forward over NET/ROM L4 too', msg)          # the label in the station language
        self.assertTrue(self.stored[-1]['fwd_bbs_cfg']['MD2BBS']['l4_hint_sent'])
        self.assertTrue(self.bbs._fwd_cfg['MD2BBS']['l4_hint_sent'])
        self.assertEqual(self.saves, [1])                               # written now, not at exit
        self.assertEqual(self.bbs._l4_hint_check(), [])                 # flag kept: no second PN
        self.assertEqual(self.bbs.send_sysop_msg.call_count, 1)

    def test_timer_and_no_engine(self):
        self.bbs._l4_hint_task(now=1000)                                # first call only arms the timer
        self.bbs.send_sysop_msg.assert_not_called()
        self.bbs._l4_hint_task(now=1000 + BBS.L4_HINT_FIRST)
        self.assertEqual(self.bbs.send_sysop_msg.call_count, 1)
        self.bbs._port_handler.get_routing_engine.return_value = None
        self.assertEqual(self.bbs._l4_hint_check(), [])


if __name__ == '__main__':
    unittest.main()
