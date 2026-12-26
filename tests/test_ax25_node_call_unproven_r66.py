"""
KOORDINATION 26.12. (RECHTE-96, CORE>RECHTE-5): a call taken from a node's line is always unproven, also an
exact typed one without alias - only the node is proven, who is behind it is its word. call_unproven then holds
(call_by_line): factory level, no right above it, no sysop_right, no SYS auto login, no user DB writes, logbook
'(unbestätigt)'. call_by_alias stays the hop state (hop_is_node, fwd.hops), so 'm' at a node still works.
Fail safe: after a 'reconnected to' back to the start hop the call stays unproven (WEITER_CONNECT.md 3.4).
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state
from ax25.ax25_netrom.local_link import LocalLinkSession
from test_ax25_fwd_connect_r42 import _Base, outgoing_conn
from test_ax25_fwd_typed_r65 import node_ent
from test_cli_sys_brake import SysBrakeBase


def unproven(conn) -> bool:
    return AX25Conn.call_unproven.fget(conn)


class TestExactCall(_Base):
    def test_exact_typed_call_is_unproven(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))
        self.assertTrue(unproven(self.conn))
        self.assertIs(self.conn.call_by_alias, False)             # hop state unchanged: hop_is_node still works
        self.assertIs(fwd_state(self.conn).hops[-1][2], False)     # the start hop was proven by ourselves
        self.assertIn('(unbestätigt)', self.log_book.info.call_args[0][0])

    def test_direct_link_stays_proven(self):
        """ counter-check: no node line, no change """
        conn = outgoing_conn()
        self.assertFalse(unproven(conn))
        conn.call_by_line = False
        self.assertFalse(unproven(conn))

    def test_back_to_the_start_hop_stays_unproven(self):
        """ fail safe (CORE>RECHTE-5): the 'reconnected to' line may be foreign text too """
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.send(b'QUIT\r')
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))
        self.assertTrue(unproven(self.conn))


class TestFlagStays(_Base):
    def test_call_by_line_stays_on_every_later_path(self):
        """ SECURITY>RECHTE-28 1: node line, then a reconnect to the hop we proved ourselves, then a new take over """
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.send(b'QUIT\r')
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertIs(self.conn.call_by_line, True)
        self.assertIs(fwd_state(self.conn).hops == [] or fwd_state(self.conn).hops[-1][2] is False, True)
        self.assertTrue(unproven(self.conn))
        self.send(b'C MD5YYY\r')
        self.assertTrue(self.rx(b'*** connected to MD5YYY\r'))
        self.assertIs(self.conn.call_by_line, True)
        self.assertTrue(unproven(self.conn))


class TestFwd6SecondExactNode(_Base):
    def test_m_at_the_second_exact_typed_node(self):
        """ SECURITY>RECHTE-28 4 (fwd_connect 6.): the exact typed node keeps call_by_alias False, so its
        'connected to' after 'm' is taken - the hop logic did not change """
        self.conn.call_by_alias = False
        self.conn.user_db_ent = node_ent()
        self.send(b'C MD5NOD\r')
        self.assertTrue(self.rx(b'*** connected to MD5NOD\r'))
        self.assertIs(self.conn.call_by_alias, False)
        self.conn.user_db_ent = node_ent()                      # MD5NOD: TYP NODE set by the sysop
        self.send(b'm\r')
        self.assertTrue(self.rx(b'*** Connected to BOX:MD5BBS\r'))
        self.assertEqual(self.remote(), ('MD5BBS', 'BOX'))
        self.assertTrue(unproven(self.conn))

    def test_counter_check_alias_typed_node(self):
        """ counter-check: a node reached by an alias is no proven hop, 'm' there is not taken """
        self.conn.call_by_alias = False
        self.conn.user_db_ent = node_ent()
        self.send(b'C FUENF\r')
        self.assertTrue(self.rx(b'*** connected to FUENF:MD5NOD\r'))
        self.assertIs(self.conn.call_by_alias, True)
        self.conn.user_db_ent = node_ent()
        self.send(b'm\r')
        self.assertFalse(self.rx(b'*** Connected to BOX:MD5BBS\r'))


class TestSysLogin(SysBrakeBase):
    def test_exact_call_by_node_line_gets_no_sys(self):
        """ SECURITY>RECHTE-28 3: the password path is unchanged; it refuses an unproven call (as an alias call
        before), so the exact call over a node line gets no SYS; a proven call gets the challenge """
        from cli_fake import make_cli
        c, _ = make_cli('NODE')
        conn = outgoing_conn()
        conn.call_by_line = True
        c._connection.call_unproven = unproven(conn)
        self.assertTrue(c.call_unproven())
        self.assertIn('Login not allowed', self.server(unproven=c.call_unproven()).cmd_baycomSrv_login())
        self.assertIn('Enter password chars>', self.server(unproven=False).cmd_baycomSrv_login())


class TestCliOnTheLink(unittest.TestCase):
    def test_cli_takes_the_factory_level_and_no_sysop_right(self):
        from cli_fake import make_cli
        c, _ = make_cli('NODE')
        c._connection.call_unproven = True
        c.rights_manager.is_cli_right.return_value = True       # a right ticked in the call's level
        self.assertTrue(c.conn_call_unproven())
        self.assertFalse(c.sysop_right('routing_sysop'))
        self.assertTrue(c._fixed_rights_level)                    # the default level, never the call's own
        c._connection.call_unproven = False                       # counter-check
        self.assertTrue(c.sysop_right('routing_sysop'))


class TestLocalLinkOnward(unittest.TestCase):
    def test_onward_taken_is_unproven(self):
        side = SimpleNamespace(_call_unproven=False, call_by_alias=False, _onward_taken=False)
        self.assertFalse(LocalLinkSession.call_unproven.fget(side))
        side._onward_taken = True
        self.assertTrue(LocalLinkSession.call_unproven.fget(side))


if __name__ == '__main__':
    unittest.main()
