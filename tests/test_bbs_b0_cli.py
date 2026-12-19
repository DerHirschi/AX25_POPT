""" B0 fixes in the BOX CLI: SR on PN (F6), SP/SB with blanks (B7), locator Enter (B0.16). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from bbs.bbs_fnc import reply_subject
from cli_fake import make_cli


def _row(msg_id, typ, subject='Hallo'):
    """ pms_in_msg row as SELECT * returns it (16 columns). """
    return (msg_id, f'{msg_id}_MD2BBS', 'MD2XYZ', 'MD2BBS.#SAW.SAA.DEU.EU', 'MD1USR', 'MD1BBS',
            10, subject, b'', b'text', b'', '', '', 1, 'E', typ)


def _box():
    c, sent = make_cli('BOX')
    c._bbs = MagicMock()
    c._bbs.get_pms_cfg.return_value = {'local_theme': [], 'local_dist': []}
    c._user_db = MagicMock()
    c._user_db.get_PRmail.return_value = ''
    return c, sent


class TestSR(unittest.TestCase):

    def _sr(self, pn, bl):
        c, _ = _box()
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pn_msg_by_id.return_value = pn
        bbs.get_bl_msg_by_id.return_value = bl
        c._parameter = [b'7']
        c._cmd_box_sr()
        return c._out_msg

    def test_reply_to_pn(self):
        out = self._sr([_row(7, 'P')], [])
        self.assertEqual('P', out['message_type'])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])
        self.assertEqual('Re: Hallo', out['subject'])

    def test_reply_to_bulletin(self):
        out = self._sr([], [_row(7, 'B', 'Re: Hallo')])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('Re: Hallo', out['subject'])


class TestSendAddress(unittest.TestCase):

    def _send(self, cmd, params):
        c, _ = _box()
        c._parameter = [p.encode() for p in params]
        getattr(c, f'_cmd_box_{cmd}')()
        return c._out_msg

    def test_sp_with_blanks(self):
        out = self._send('sp', ['md2xyz', '@', 'MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])

    def test_sp_without_blanks(self):
        out = self._send('sp', ['MD2XYZ@MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])

    def test_sb_with_blanks(self):
        out = self._send('sb', ['TEST', '@', 'EU'])
        self.assertEqual(('TEST', 'EU'), (out['receiver'], out['recipient_bbs']))

    def test_sp_without_address(self):
        c, _ = _box()
        c._parameter = []
        self.assertEqual(c._getTabStr_CLI('box_error_no_address'), c._cmd_box_sp())


class TestLocatorEnter(unittest.TestCase):

    def test_enter_keeps_locator(self):
        c, _ = _box()
        c._user_db_ent.LOC, c._user_db_ent.PRmail, c._user_db_ent.QTH = 'JO52AA', '', ''
        c._s9_state = 3
        c._raw_input = b'\r'
        c._s9()
        self.assertEqual('JO52AA', c._user_db_ent.LOC)

    def test_new_locator(self):
        c, _ = _box()
        c._user_db_ent.LOC, c._user_db_ent.PRmail, c._user_db_ent.QTH = 'JO52AA', '', ''
        c._s9_state = 3
        c._raw_input = b'jo62bb\r'
        c._s9()
        self.assertEqual('JO62BB', c._user_db_ent.LOC)


class TestFwdWithoutSupport(unittest.TestCase):
    """ KOORDINATION>BBS-5: a partner BBS on a connection without bbsFwd_start (NET/ROM L4). """

    def test_no_exception(self):
        c, _ = make_cli('BOX', call='MD7BOX')
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'fwd_bbs_cfg': {'MD7BOX': {}}}
        del c._connection.bbsFwd_start
        c._to_call = 'MD7BOX'
        c._s1()     # must not raise AttributeError

    def test_ax25_still_starts_forward(self):
        c, _ = make_cli('BOX', call='MD7BOX')
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pms_cfg.return_value = {'fwd_bbs_cfg': {'MD7BOX': {}}}
        c._connection.bbsFwd_start.return_value = True
        c._to_call = 'MD7BOX'
        self.assertEqual('', c._s1())
        c._connection.bbsFwd_start.assert_called_once()


class TestReplySubject(unittest.TestCase):

    def test_no_stacking(self):
        self.assertEqual('Re: x', reply_subject('x'))
        self.assertEqual('RE: x', reply_subject('RE: x'))
        self.assertEqual('Re: \xe4', reply_subject(b'\xe4'))


if __name__ == '__main__':
    unittest.main()
