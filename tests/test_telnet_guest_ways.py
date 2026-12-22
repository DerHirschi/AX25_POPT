"""Telnet guest without login (call only claimed): what it can see and do over all ways (R39, DEV-Telnet).

Built on the CLI connection matrix (tests/conn_matrix_fake.py, tests/test_cli_conn_matrix.py, DEV-Plan-Headless).
U3 (#NAM#/#QTH#/#LOC#) and U4 (PN count at the BOX) are in test_cli_conn_matrix.TestKnownBugs, not here.
Findings that are still open are expectedFailure with their ID (G2): the owner removes the marker with the fix.
G1 is fixed (DEV-CLI, U3 hotfix 2069d065).
Values: calls MD<n>xxx, no real data.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cli  # noqa: F401  (import cycle, see AGENTS/wissen)
from conn_matrix_fake import FakeConn, ROLES
from test_cli_conn_matrix import Cell
from UserDB.rights_manager import PRPRightsManager, TELNET_GUEST_LEVEL
from cli.cli_const import CLI_TELNET_GUEST_CMDS

POPT_IDENT = b'{PoPT-2.127.55-4?}\r'
CLAIMED = ROLES['unknown']['call']          # a call without telnet access: a guest may claim it


def real_rights():
    return PRPRightsManager(SimpleNamespace(userDB=SimpleNamespace(get_entry=lambda *a, **k: None)))


class TestGuestCommands(unittest.TestCase):
    """ The real rights of the level telnet_guest per CLI type: only the read-only TNN list, nothing that
        changes data, sends on air, reads mail or chats under the claimed call. """
    FORBIDDEN = ('CONNECT', 'C', 'ALIAS', 'CH', 'CONV', 'CONVERS', 'NAME', 'QTH', 'LOC', 'ZIP', 'OP', 'LANG',
                 'USER', 'UDB', 'SYS', 'MONITOR', 'AMSGS', 'GAME', 'POKER', 'BELL', 'ATR', 'PATH', 'AXIP',
                 'KERNELIF', 'MESH', 'TELNET', 'SEC', 'GB', 'FT', 'SHARE', 'L', 'R', 'S', 'SP', 'SB', 'KM', 'K')

    def test_only_read_only_commands(self):
        rights = real_rights()
        for typ in ('NODE', 'SYSOP', 'BOX', 'MCAST', 'CONV', 'USER'):
            with self.subTest(typ=typ):
                allowed = rights.get_allowed_cli_commands(CLAIMED, typ, False, level=TELNET_GUEST_LEVEL)
                self.assertTrue(set(allowed) <= set(CLI_TELNET_GUEST_CMDS) | {'Q'}, allowed)
                self.assertFalse(set(allowed) & set(self.FORBIDDEN), allowed)

    def test_sys_login_not_reachable(self):
        c = Cell(self, 'TN_GUEST', 'unknown')
        c.cli.rights_manager = real_rights()
        c.connect()
        self.assertNotIn('SYS', c.cli.get_allowed_cmds())
        self.assertFalse(c.cli.sysop_right('routing_sysop'))

    def test_connect_never_on_air(self):
        c = Cell(self, 'TN_GUEST', 'unknown')
        c.connect()
        c.cli._parameter = [b'MD3XYZ']
        with patch.object(c.cli, '_connect_local', return_value=None):
            out = c.cli._cmd_connect()
        self.assertNotIn('MD3XYZ', out)
        self.assertTrue(c.cli.is_unproven_guest())


class TestGuestPrp(unittest.TestCase):
    """ PRP after the station ident: the guest connection has the fixed level, a PRP login of the claimed call
        does not count (rights_manager L3). """
    def test_prp_function_denied_even_with_prp_login_of_the_call(self):
        conn = FakeConn('TN_GUEST', 'unknown')
        prp_root = SimpleNamespace(connection=conn, prp_auth=SimpleNamespace(is_authenticated=lambda call: True),
                                   prp_tx=lambda *a, **k: None)
        rights = real_rights()
        rights._prp_root = prp_root
        rights._send_denied_response = lambda message: None
        for function in ('gui_rem_mon', 'prp_admin'):
            with self.subTest(function=function):
                self.assertFalse(rights.is_function_allowed(CLAIMED, function))


class TestGuestStationIdent(unittest.TestCase):
    """ G1: the station ident {PoPT..} / [BBS..] of a guest writes the UserDB entry of the claimed call
        (TYP if empty, Software, software_str, Encoding). TYP NODE/BBS/... (NO_REMOTE_STATION_TYPE) then
        changes how PoPT treats the real station: BOX without CLI and C-text, no remote file transfer. """
    def test_way_with_proven_call_learns_the_ident(self):
        c = Cell(self, 'TELNET', 'unknown')
        c.connect()
        c.send(POPT_IDENT)
        self.assertTrue(c.conn.user_db_ent.software_str)

    def test_g1_guest_ident_does_not_change_userdb(self):          # fixed by DEV-CLI with U3 (2069d065)
        c = Cell(self, 'TN_GUEST', 'unknown')
        c.connect()
        c.send(POPT_IDENT)
        e = c.conn.user_db_ent
        self.assertEqual((e.TYP, e.software_str), ('', ''))


class TestGuestFileReceive(unittest.TestCase):
    """ G2: a file sent by the guest (#BIN# / YAPP, detected on every connection) is judged by the L2 call of
        the connection - for a telnet guest the claimed call. A guest claiming a call of rx_allow_calls gets
        its file stored without the operator's question (policy ask) or headless (policy known). """
    def guest_conn(self):
        conn = FakeConn('TN_GUEST', 'unknown')
        conn.to_call_str_add = CLAIMED           # the real AX25Conn of the telnet station has it: the claimed call
        return conn

    def test_proven_way_is_trusted(self):
        from ax25.ax25_ft.ft_rx_guard import peer_calls
        conn = FakeConn('TELNET', 'unknown')
        conn.to_call_str_add = CLAIMED
        self.assertEqual(peer_calls(conn)[0], CLAIMED)

    # G2 fixed by DEV-FileTransfer (feature/ft-telnet-guest): ft_rx_guard.is_guest, no trusted call for a guest
    def test_g2_guest_call_is_not_trusted_for_file_rx(self):
        from ax25.ax25_ft.ft_rx_guard import peer_calls, decide_rx
        trusted, calls = peer_calls(self.guest_conn())
        cfg = {'rx_enabled': True, 'rx_policy': 'known', 'rx_allow_calls': [CLAIMED]}
        self.assertFalse(decide_rx(cfg, trusted, 100, calls)[0])


class TestGuestOtherWays(unittest.TestCase):
    """ Ways that are closed for the guest today (regression guard). """
    def test_converse_never_host_partner(self):
        from cli.LocalConverse import LocalConverse
        conv = LocalConverse.__new__(LocalConverse)
        conv._host_enabled = True
        conn = FakeConn('TN_GUEST', 'convhost')
        self.assertFalse(conv.is_host_partner(conn))
        self.assertFalse(conv.accept_host_link(conn))

    def test_guestbook_and_security_cli_closed(self):
        c = Cell(self, 'TN_GUEST', 'unknown')
        c.cli.rights_manager = real_rights()
        allowed = c.cli.get_allowed_cmds()
        self.assertFalse({'GB', 'GUESTBOOK', 'SEC', 'SECURITY'} & set(allowed))


if __name__ == '__main__':
    unittest.main()
