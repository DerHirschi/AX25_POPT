import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Station identification {sw-id-version-flags} (cli_station_ident_login.md 2.1), R42:
- flag C = COMP offer (comp.md 7, PLAN-PROTOKOLL>CLI-5): only if this station may switch COMP on, order D, C, ?;
  never from PoPTMCast, never in the BBS SID; read only from PoPT names;
- the SW-ID may hold a '-' (PoPT-Conv): name, version and flags are read from the right.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cli_fake import make_cli
from cli import cliStationIdent as SI
from cfg.constant import VER


class TestRead(unittest.TestCase):
    def test_all_flags(self):
        sid = SI.get_station_id_obj('{PoPT-2.127-4DC?}')
        self.assertEqual((sid.software, sid.version), ('PoPT', '2.127'))
        self.assertEqual(sid.txt_encoding, 'UTF-8')
        self.assertTrue(sid.didadit)
        self.assertTrue(sid.comp_offer)
        self.assertFalse(sid.knows_me)

    def test_flags_are_a_set_like_in_r41(self):
        """ the R41 reader checked flags only with 'in': C between D and ? changes nothing for it """
        flags = '4DC?'
        self.assertEqual(('D' in flags, '?' in flags, flags[0].isdigit()), (True, True, True))
        sid = SI.get_station_id_obj('{PoPTNode-2.127-4D?}')
        self.assertFalse(sid.comp_offer)
        self.assertTrue(sid.didadit)

    def test_popt_conv_with_dash(self):
        sid = SI.get_station_id_obj('{PoPT-Conv-2.127-4C}')
        self.assertEqual(sid.typ, 'CONVERS')
        self.assertEqual((sid.software, sid.version), ('PoPT-Conv', '2.127'))
        self.assertTrue(sid.comp_offer)
        self.assertEqual(sid.txt_encoding, 'UTF-8')

    def test_c_counts_only_from_popt(self):
        for line in ('{PoPTMCast-2.127-4C}', '{WinSTOP-1.0-4C}', '{TNN-1.79-4C}'):
            sid = SI.get_station_id_obj(line)
            self.assertFalse(getattr(sid, 'comp_offer', False), line)

    def test_split(self):
        self.assertEqual(SI.split_ident('PoPT-Conv-2.127-4'), ('PoPT-Conv', '2.127', '4'))
        self.assertIsNone(SI.split_ident('PoPT-2'))
        self.assertIsNone(SI.split_ident('-1-2'))


class TestOwnIdent(unittest.TestCase):
    def ident(self, typ='NODE', allows=True, ent=None):
        c, _ = make_cli(typ)
        if ent is not None:
            c._user_db_ent = ent
        rule = allows if callable(allows) else (lambda e: allows)
        with patch('cli.cli_main.cliMain.DefaultCLI._didadit_rx_ok', return_value=True), \
                patch('ax25.ax25_comp.conn_comp.offers_comp', side_effect=rule, create=True), \
                patch('ax25.ax25_comp.conn_comp.station_allows', side_effect=rule):
            return c._get_own_identy_str()

    def test_offer_and_order(self):
        """ order D, C, L (PRIO 112: link request line understood), A (R82: shows ANSI), ? """
        self.assertEqual(self.ident(), '{PoPTNode-' + VER + '-4DCLA}')
        self.assertEqual(self.ident('SYSOP'), '{PoPT-' + VER + '-4DCLA}')

    def test_not_allowed_no_c(self):
        self.assertEqual(self.ident(allows=False), '{PoPTNode-' + VER + '-4DLA}')

    def test_error_no_c(self):
        def broken(_ent):
            raise RuntimeError('cfg')
        self.assertEqual(self.ident(allows=broken), '{PoPTNode-' + VER + '-4DLA}')

    def test_station_switched_off_in_the_user_db(self):
        """ the real rule: comp_peer 'off' of this station beats the global switch """
        from ax25.ax25_comp import conn_comp
        ent = SimpleNamespace(Encoding='UTF-8', Name='x', comp_peer=conn_comp.PEER_OFF)
        with patch('ax25.ax25_comp.conn_comp._ft_cfg', return_value={'comp_allow_peer': True}):
            c, _ = make_cli('NODE')
            c._user_db_ent = ent
            with patch('cli.cli_main.cliMain.DefaultCLI._didadit_rx_ok', return_value=False):
                self.assertEqual(c._get_own_identy_str(), '{PoPTNode-' + VER + '-4LA}')
                ent.comp_peer = conn_comp.PEER_GLOBAL
                self.assertEqual(c._get_own_identy_str(), '{PoPTNode-' + VER + '-4CLA}')

    def test_policy_strings_of_r42(self):
        """ station_allows gives 'on' / 'off' / 'offer' / 'person' since R42 B1: C for all but 'off' """
        c, _ = make_cli('NODE')
        for policy, want in (('on', True), ('offer', True), ('person', True), ('off', False), ('', False)):
            with patch('ax25.ax25_comp.conn_comp.station_allows', return_value=policy), \
                    patch('ax25.ax25_comp.conn_comp.offers_comp', None, create=True):
                self.assertIs(c._comp_offer_ok(), want, policy)

    def test_never_from_mcast(self):
        c, _ = make_cli('MCAST')
        self.assertFalse(c._comp_offer_ok())


if __name__ == '__main__':
    unittest.main()
