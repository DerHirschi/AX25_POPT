"""
A remote call taken from a node's answer to an alias we typed counts as unproven (Security NIT to 7dd85bd2, R43,
DEV-CLI CLI>AX25-7): AX25Conn.call_by_alias is True, set before the user DB entry and the CLI are set up; the CLI
takes such a call like an unproven one (CLI rights, user DB type). A typed call (SSID exact) stays proven, and a
'reconnected to' brings back the state of that hop. Calls and aliases are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import inspect
import unittest

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import by_alias
from test_ax25_fwd_connect_r42 import _Base, outgoing_conn


class TestByAlias(unittest.TestCase):
    def test_alias_or_call(self):
        for target in ('BOX', 'DIGI', 'NOD:BOX', 'box'):
            self.assertTrue(by_alias(target), target)
        for target in ('MD4XXX', 'MD4XXX-2', 'NOD:MD4XXX', '', None):
            self.assertFalse(by_alias(target), target)


class TestCallByAlias(_Base):
    def setUp(self):
        super().setUp()
        self.conn.call_by_alias = False
        self.seen = []
        self.conn._set_user_db_ent.side_effect = lambda: self.seen.append(('db', self.conn.call_by_alias))
        self.conn._reinit_cli.side_effect = lambda: self.seen.append(('cli', self.conn.call_by_alias))

    def test_typed_alias_unproven_before_db_and_cli(self):
        """ GCV-107: an alias with no known call is only a candidate, the prompt of the call confirms it; the
            call stays unproven on that way too (R43), set before the user DB entry and the CLI """
        self.send(b'C BOX\r')
        self.assertFalse(self.rx(b'*** connected to MD5BOX\r'))       # candidate: nothing changed yet
        self.assertEqual(self.seen, [])
        self.assertIs(self.conn.call_by_alias, False)
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(self.rx(b'MD5BOX> '))
        self.assertEqual(self.conn.to_call_str, 'MD5BOX')
        self.assertTrue(self.conn.call_by_alias)
        self.assertEqual(self.seen, [('db', True), ('cli', True)])

    def test_typed_call_proven(self):
        for typed, answer, call in ((b'C MD4XXX\r', b'*** connected to MD4XXX\r', 'MD4XXX'),
                                    (b'C NOD:MD4YYY\r', b'NOD:MD6NOD} Connected to NOD:MD4YYY\r', 'MD4YYY')):
            self.send(typed)
            self.assertTrue(self.rx(answer))
            self.assertEqual(self.conn.to_call_str, call)
            self.assertIs(self.conn.call_by_alias, False)

    def test_bare_alias_of_a_connect_script(self):
        conn = outgoing_conn()
        conn.call_by_alias = False
        AX25Conn.expect_onward_connect(conn, 'BOX')
        self.assertTrue(AX25Conn._set_dest_call_fm_data_inp(conn, b'*** connected to BOX:MD5BOX\r'))
        self.assertTrue(conn.call_by_alias)

    def test_reconnected_brings_back_the_hop_state(self):
        self.send(b'C BOX\r')
        self.assertTrue(self.rx(b'*** connected to BOX:MD5BOX\r'))
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertIs(self.conn.call_by_alias, False)
        self.send(b'B\r')
        self.assertTrue(self.rx(b'*** reconnected to BOX:MD5BOX\r'))
        self.assertEqual(self.remote(), ('MD5BOX', 'BOX'))
        self.assertTrue(self.conn.call_by_alias)
        self.send(b'B\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD} Reconnected to NOD:MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertIs(self.conn.call_by_alias, False)       # the call we connected ourselves


class TestNewLink(unittest.TestCase):
    def test_a_new_link_is_proven(self):
        """ AX25Conn.__init__ starts with False (the sim links of the tests do not run it) """
        self.assertIn('self.call_by_alias = False', inspect.getsource(AX25Conn.__init__))


if __name__ == '__main__':
    unittest.main()
