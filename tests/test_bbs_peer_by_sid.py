""" B2 / U1 (DEV-Koordination 22.12., like FBB/OpenBCM): a peer is only a configured forward partner (or a link
    marked as BBS connection); the station type stored in the UserDB decides nothing. A partner that answers
    with text instead of a SID is a human and gets the user BBS. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli_fake import make_cli

CTEXT = 'CTEXT-MD1BBS'
SID = b'[FBB-7.0.15-AB1FHMRX$]\r'


def _box(call='MD2NOD', typ='', partner=False):
    c, sent = make_cli('BOX', call=call)
    c._connection.is_incoming_conn = True   # incoming caller (H48-BBS-6 B)
    bbs = c._port_handler.get_bbs.return_value
    cfg = {'user': 'MD1BBS', 'regio': 'TEST', 'fwd_bbs_cfg': {}}
    if partner:
        cfg['fwd_bbs_cfg'] = {call: {'dest_call': call, 'port_id': 0}}      # exact call and port
    bbs.get_pms_cfg.return_value = cfg
    bbs.bbs_id_flag = b'[PoPT-2.127-BFHM$]'
    bbs.features_flag = 'BFHM$'
    bbs.get_new_pn_count_by_call.return_value = 0
    c._to_call = call
    c._user_db_ent.TYP = typ
    c._user_db_ent.PRmail = 'MD2NOD@MD1BBS'
    c._connection.circuit = None            # AX.25 port
    c._connection.bbsFwd_start.return_value = True
    c._c_text = CTEXT
    c._aprs_chat_cmds = MagicMock()
    c._aprs_chat_cmds.aprs_cText_noty.return_value = ''
    c._start_user_login = MagicMock(return_value=False)      # no BBS password set for this call
    c._fwd_pw_challenge = MagicMock(return_value='')
    return c, sent


def _out(sent):
    return b''.join(sent).decode('UTF-8', 'ignore')


class TestTypeDecidesNothing(unittest.TestCase):

    def test_human_with_peer_type_gets_ctext(self):
        for typ in ('NODE', 'BBS', 'SYS-BBS', 'DIGI', 'CONVERS'):
            with self.subTest(typ=typ):
                c, sent = _box(typ=typ)
                c._s0()
                self.assertIn(CTEXT, _out(sent))

    def test_human_with_peer_type_may_use_commands(self):
        c, sent = _box(typ='BBS')
        c._s0()
        # the caller's terminal sent a station ID of its own (not BBS/NODE): only then the old check ran
        c.stat_identifier = SimpleNamespace(typ='PoPT')
        c._stat_identifier_found = True
        c.exec_cmd = MagicMock(return_value='LISTED\r')
        c._raw_input = b'LB\r'
        c._s1()
        c.exec_cmd.assert_called_once()

    def test_partner_still_gets_sid_only(self):
        c, sent = _box(call='MD3FBB', partner=True)
        c._s0()
        self.assertNotIn(CTEXT, _out(sent))
        self.assertIn('[PoPT', _out(sent))


class TestPartnerAsHuman(unittest.TestCase):

    def test_sid_starts_forward(self):
        c, _sent = _box(call='MD3FBB', partner=True)
        c._s0()
        c._raw_input = SID
        self.assertEqual('', c._s1())
        c._connection.bbsFwd_start.assert_called_once()

    def test_empty_line_waits(self):
        c, _sent = _box(call='MD3FBB', partner=True)
        c._s0()
        c._raw_input = b'\r'
        c._s1()
        c._connection.bbsFwd_start.assert_not_called()
        self.assertTrue(c._is_fwd_partner())

    def test_text_gives_user_bbs(self):
        c, sent = _box(call='MD3FBB', partner=True)
        c._s0()
        sent.clear()
        c._raw_input = b'LB\r'
        c._s1()
        c._connection.bbsFwd_start.assert_not_called()
        self.assertIn(CTEXT, _out(sent))
        self.assertFalse(c._is_fwd_partner())
        c._start_user_login.assert_called()          # the user login (if set) applies to the human

    def test_bbs_connection_stays_peer(self):
        c, _sent = _box(call='MD3FBB', partner=True)
        c._partner_as_user = True
        c._connection.bbs_connection = True
        self.assertTrue(c._is_fwd_partner())


if __name__ == '__main__':
    unittest.main()
