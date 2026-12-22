import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Telnet guest (call not proven, matrix U3): may read the user database entry of the claimed call,
never change it - neither with NAME/QTH/LOC/ZIP/PRMAIL/EMAIL/WEB nor with the lines #NAM# #QTH#
#LOC#. A normal user is not affected. Invented calls and values only.
Security review of U3 (SECURITY>CLI-7 SOLL-1/2): language, paging and encoding of a guest and the
station ID it sends hold for its session only. DEV-Rechte R-M1: a guest sees no APRS messages of
the claimed call. SECURITY>CLI-7 MUSS-1: a guest does not go through the BBS registration, which
would write name, QTH, locator and home BBS of the claimed call.
"""
import unittest
from unittest.mock import MagicMock

from cli.cliStationIdent import get_station_id_obj
from cli_fake import make_cli


def run(c, sent, line: bytes) -> str:
    sent.clear()
    c.cli_exec(line + b'\r')
    return b''.join(sent).decode('utf-8', 'ignore')


class TestGuestUserDb(unittest.TestCase):
    def _cli(self, guest: bool):
        c, sent = make_cli('NODE', call='MD2GST')
        c._connection.fixed_rights_level = 'telnet_guest' if guest else ''
        c._connection.own_port.is_guest_user = lambda conn: guest
        c.change_cli_state(1)
        ent = c._user_db_ent
        ent.call_str, ent.Distance, ent.last_edit = 'MD2GST', 0, ''
        ent.Name, ent.QTH, ent.LOC, ent.ZIP, ent.PRmail, ent.Email, ent.HTTP = 'Anna', '', '', '', '', '', ''
        return c, sent, ent

    def test_guest_cannot_set(self):
        c, sent, ent = self._cli(True)
        for line in (b'NAME Hans', b'QTH Irgendwo', b'LOC JO00AA', b'ZIP 12345', b'PRMAIL MD2GST@MD2BBS',
                     b'EMAIL x@example.invalid', b'WEB example.invalid', b'#NAM# Hans', b'#QTH# Irgendwo',
                     b'#LOC# JO00AA'):
            self.assertIn('Guest', run(c, sent, line), line)
        self.assertEqual((ent.Name, ent.QTH, ent.LOC, ent.ZIP, ent.PRmail, ent.Email, ent.HTTP),
                         ('Anna', '', '', '', '', '', ''))

    def test_guest_may_read(self):
        c, sent, _ = self._cli(True)
        out = run(c, sent, b'NAME')
        self.assertIn('Anna', out)
        self.assertNotIn('Guest', out)

    def test_normal_user_sets(self):
        c, sent, ent = self._cli(False)
        run(c, sent, b'NAME Hans')
        run(c, sent, b'#QTH# Irgendwo')
        self.assertEqual((ent.Name, ent.QTH), ('Hans', 'Irgendwo'))


    def test_guest_settings_hold_for_the_session_only(self):
        c, sent, ent = self._cli(True)
        ent.Language, ent.cli_sidestop, ent.Encoding = 1, 0, 'UTF-8'
        run(c, sent, b'LANG EN')
        run(c, sent, b'OP 20')
        run(c, sent, b'ENC 2')
        self.assertEqual((ent.Language, ent.cli_sidestop, ent.Encoding), (1, 0, 'UTF-8'))
        self.assertEqual(c.cli_sidestop, 20)                # the session itself has them
        self.assertNotEqual(c.cli_encoding[0], 'UTF-8')

    def test_normal_user_settings_are_stored(self):
        c, sent, ent = self._cli(False)
        ent.cli_sidestop, ent.Encoding = 0, 'UTF-8'
        run(c, sent, b'OP 20')
        run(c, sent, b'ENC 2')
        self.assertEqual(ent.cli_sidestop, 20)
        self.assertNotEqual(ent.Encoding, 'UTF-8')

    def _station_id(self, guest: bool):
        c, sent, ent = self._cli(guest)
        ent.Software, ent.software_str, ent.TYP = '', '', ''
        c.stat_identifier = get_station_id_obj('[FBB-7.00-AB1FHMRX$]')
        self.assertIsNotNone(c.stat_identifier)
        c._set_user_db_software_id()
        return ent

    def test_guest_station_id_not_stored(self):
        ent = self._station_id(True)
        self.assertEqual((ent.Software, ent.software_str, ent.TYP), ('', '', ''))

    def test_normal_station_id_stored(self):
        ent = self._station_id(False)
        self.assertEqual(ent.TYP, 'BBS')
        self.assertIn('FBB', ent.software_str)

    def _aprs(self, guest: bool):
        c, sent, _ = self._cli(guest)
        aprs = MagicMock()
        aprs.get_pn_msg_for_call.return_value = [{'addresse': 'MD2GST'}]
        c.new_aprs_msg_noty = True
        mod = c._aprs_chat_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_aprs_ais.return_value = aprs
        return mod.aprs_cText_noty(), aprs

    def test_guest_sees_no_aprs_count(self):            # R-M1
        line, aprs = self._aprs(True)
        self.assertEqual(line, '')
        aprs.get_pn_msg_for_call.assert_not_called()

    def test_normal_user_sees_aprs_count(self):
        line, aprs = self._aprs(False)
        self.assertTrue(line)
        aprs.get_pn_msg_for_call.assert_called_once()


    def test_passed_bbs_login_proves_the_call(self):          # SECURITY>CLI-8 NIT-1
        c, sent, ent = self._cli(True)
        c._user_login_passed = True
        ent.cli_sidestop = 0
        self.assertFalse(c.call_unproven())
        run(c, sent, b'OP 20')
        run(c, sent, b'NAME Hans')
        self.assertEqual((ent.cli_sidestop, ent.Name), (20, 'Hans'))

    def test_login_flag_must_be_true(self):
        c, _, _ = self._cli(True)
        c._user_login_passed = 'yes'                            # only True itself counts
        self.assertTrue(c.call_unproven())


class TestGuestBoxRegistration(unittest.TestCase):
    """ MUSS-1: BOX registration (bbs_newUser) only for a proven call """
    def _box(self, guest: bool):
        c, sent = make_cli('BOX', call='MD2GST')
        c.is_unproven_guest = lambda: guest
        c._user_login_passed = False
        c._bbs = MagicMock()
        c._bbs.get_pms_cfg.return_value = {'user': 'MD1BBS', 'local_theme': [], 'local_dist': []}
        c._user_db = MagicMock()
        c._port_handler = MagicMock()
        c._port_handler.get_bbs.return_value.get_new_pn_count_by_call.return_value = 0
        c._port_handler.get_bbs.return_value.get_pms_cfg.return_value = {'user': 'MD1BBS'}
        c._port_handler.get_bbs.return_value.bbs_id_flag = b'[PoPT-1.0-H$]'
        c._login_gate = lambda: False                      # no BBS password login configured
        c._is_fwd_partner = lambda: False
        c._user_db_ent = MagicMock(Name='Anna', QTH='Daheim', LOC='JO00AA', PRmail='MD2GST@MD1BBS',
                                   bbs_newUser=True, cli_sidestop=0, CText='', Language=1, TYP='')
        sent.clear()
        return c, sent

    def test_guest_gets_no_registration(self):
        c, sent = self._box(True)
        c._s0()
        out = b''.join(sent).decode('utf-8', 'ignore')
        self.assertIn('Guest', out)
        self.assertTrue(c._user_db_ent.bbs_newUser)         # kept for the real user
        self.assertNotEqual(c.state_index, 9)
        c._bbs.send_sysop_msg.assert_not_called()

    def test_guest_in_registration_state_writes_nothing(self):
        c, _ = self._box(True)
        c._s9_state, c._raw_input = 1, b'Hans\r'
        c._s9()
        self.assertEqual(c._user_db_ent.Name, 'Anna')
        c._user_db.note_local_edit.assert_not_called()

    def test_proven_call_gets_the_registration(self):
        c, _ = self._box(False)
        c._s0()
        self.assertFalse(c._user_db_ent.bbs_newUser)
        self.assertEqual(c.state_index, 9)


if __name__ == '__main__':
    unittest.main()
