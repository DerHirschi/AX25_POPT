"""
Onward connect after a short command of a node (fwd_connect 6., KOORDINATION>CORE R65, Security SECURITY>CORE-32/33):
the user types 'm' on a node, the node connects him to its box and answers '*** Connected to BOX:MD6BBS'. Before R65
the answer was ignored (no 'C <target>' of ours). Now it is taken within FWD_TYPED_WINDOW_S after any whole line of
ours, always unproven, and only when the current hop is a node the sysop set (user DB TYP NODE of source M).
Calls and aliases are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn, hop_is_node
from ax25.ax25_l3.fwd_connect import FWD_TYPED_WINDOW_S, fwd_state, is_progress_line
from UserDB import userdb_meta as udb_meta
from log_assert import assert_no_logs
from test_ax25_fwd_connect_r42 import outgoing_conn

ANSWER = b'*** Connected to BOX:MD6BBS\r'


def node_ent(typ='NODE', src='M', crc_of=None):
    crc = udb_meta.value_crc(typ if crc_of is None else crc_of)
    return SimpleNamespace(TYP=typ, meta={'typ': [1700000000, src, '', 0, crc]})


class _Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.NOTSET)
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        self.log_book = p.start()
        self.addCleanup(p.stop)
        self.conn = outgoing_conn()
        self.conn.call_by_alias = False
        self.conn.user_db_ent = node_ent()

    def send(self, text: bytes, now=None):
        fwd_state(self.conn).note_tx(text, time.time() if now is None else now)

    def rx(self, data: bytes):
        return AX25Conn._set_dest_call_fm_data_inp(self.conn, data)

    def assert_unchanged(self):
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertEqual(self.conn._reinit_cli.call_count, 0)
        self.assertEqual(self.log_book.info.call_count, 0)


class TestTaken(_Base):
    def test_short_command_answer_taken_unproven(self):
        self.send(b'm\r')
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.assertTrue(self.rx(ANSWER))
        self.assertEqual((self.conn.to_call_str, self.conn._to_call_alias), ('MD6BBS', 'BOX'))
        self.assertIs(self.conn.call_by_alias, True)
        self.assertIs(self.conn.call_by_reconnect, False)
        self.assertTrue(any('unproven' in line and 'MD6BBS' in line for line in cm.output))
        self.assertIn('(unbestätigt)', self.log_book.info.call_args[0][0])

    def test_progress_lines_keep_the_window(self):
        self.send(b'm\r')
        self.assertFalse(self.rx(b'Link setup...\r'))
        self.assertFalse(self.rx(b'NOD:MD6NOD} Trying BOX:MD6BBS\r'))
        self.assertFalse(self.rx(b'*** Connecting...\r'))
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(self.rx(ANSWER))
        self.assertEqual(self.conn.to_call_str, 'MD6BBS')

    def test_reconnected_goes_back_to_the_node(self):
        self.send(b'm\r')
        with self.assertLogs('PoPT', 'INFO'):
            self.rx(ANSWER)
        self.send(b'B\r')
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_channel_state_field(self):
        from core.ui_port.chan_port import state_row
        conn = SimpleNamespace(call_unproven=True)
        self.assertIs(state_row(conn)['call_unproven'], True)
        self.assertIs(state_row(SimpleNamespace(call_unproven=False))['call_unproven'], False)
        self.assertIs(state_row(SimpleNamespace())['call_unproven'], False)
        self.assertIs(state_row(SimpleNamespace(call_unproven=mock.Mock()))['call_unproven'], False)


class TestIgnored(_Base):
    def test_no_line_of_ours_before(self):
        with assert_no_logs(self, 'PoPT', 'INFO'):
            self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_window_over(self):
        self.send(b'm\r', now=time.time() - FWD_TYPED_WINDOW_S - 1)
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_window_is_30_s(self):
        self.assertEqual(FWD_TYPED_WINDOW_S, 30.0)

    def test_cli_echo_opens_nothing(self):
        st = fwd_state(self.conn)
        st.note_tx(b'm', time.time())       # the line in work ...
        st.note_tx_gap()                    # ... then output of our CLI
        st.note_tx(b'\r', time.time())
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_incoming_connection(self):
        self.conn.is_incoming_conn = True
        self.send(b'm\r')
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_other_line_of_the_node_uses_the_window_up(self):
        self.send(b'm\r')
        self.assertFalse(self.rx(b'Hallo, hier ist die Box\r'))
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_end_answer_uses_the_window_up(self):
        self.send(b'm\r')
        self.assertFalse(self.rx(b'*** Link failure with BOX\r'))
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()

    def test_only_the_first_answer(self):
        self.send(b'm\r')
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(self.rx(ANSWER))
        self.conn.call_by_alias = False                 # even a proven hop needs a new line of ours
        self.conn.user_db_ent = node_ent()
        self.assertFalse(self.rx(b'*** Connected to MD7XXX\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6BBS')

    def test_expect_with_wrong_target_no_fallback(self):
        """ Security SOLL S1: an expected connect is checked, the window never bypasses it """
        self.send(b'C MD4XXX\r')
        self.send(b'm\r')
        self.assertFalse(self.rx(ANSWER))
        self.assert_unchanged()


class TestNodeHop(_Base):
    def check(self, ent, taken: bool, **conn_attrs):
        self.conn.user_db_ent = ent
        for key, value in conn_attrs.items():
            setattr(self.conn, key, value)
        self.send(b'm\r')
        if taken:
            with self.assertLogs('PoPT', 'INFO'):
                self.assertTrue(self.rx(ANSWER))
        else:
            self.assertFalse(self.rx(ANSWER))
            self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_sysop_node_taken(self):
        self.check(node_ent(), True)

    def test_learned_type_not_taken(self):
        for src in ('I', 'A', 'U', 'K', 'F'):
            with self.subTest(src=src):
                self.setUp()
                self.check(node_ent(src=src), False)

    def test_other_type_not_taken(self):
        for typ in ('SYSOP', 'BBS', 'DIGI', '', 'OTHER'):
            with self.subTest(typ=typ):
                self.setUp()
                self.check(node_ent(typ=typ), False)

    def test_no_meta_or_changed_value_not_taken(self):
        self.check(SimpleNamespace(TYP='NODE'), False)
        self.setUp()
        self.check(node_ent(crc_of='BBS'), False)        # TYP set later by direct assignment
        self.setUp()
        self.check(None, False)

    def test_node_software_id_alone_not_taken(self):
        ent = SimpleNamespace(TYP='', software_str='{PoPTNode-2.127}', Software='PoPTNode-2.127',
                              meta={'software': [1700000000, 'M', '', 0, udb_meta.value_crc('PoPTNode-2.127')]})
        self.check(ent, False)

    def test_unproven_hop_never_counts(self):
        self.check(node_ent(), False, call_by_alias=True)
        self.setUp()
        self.check(node_ent(), False, call_by_alias=None)

    def test_reconnect_to_a_proven_hop_counts(self):
        self.check(node_ent(), True, call_by_reconnect=True)

    def test_hop_is_node_direct(self):
        self.assertTrue(hop_is_node(SimpleNamespace(user_db_ent=node_ent())))
        self.assertFalse(hop_is_node(SimpleNamespace(user_db_ent=node_ent(src='I'))))


class TestReconnectThenTyped(_Base):
    """ 'm', 'B', 'm' at a node (Testwache, SECURITY>CORE-35) """

    def m(self, answer=ANSWER):
        self.send(b'm\r')
        with self.assertLogs('PoPT', 'INFO'):
            self.assertTrue(self.rx(answer))

    def back(self, line=b'*** reconnected to MD6NOD\r'):
        self.send(b'B\r')
        self.assertTrue(self.rx(line))
        self.conn.user_db_ent = node_ent()          # _set_user_db_ent (a mock here) loads the node entry again

    def test_m_b_m(self):
        self.m()
        self.back()
        self.assertTrue(self.conn.call_unproven if hasattr(self.conn, 'call_unproven') else
                        self.conn.call_by_reconnect)
        self.assertIs(self.conn.call_by_alias, False)
        self.m()
        self.assertEqual(self.conn.to_call_str, 'MD6BBS')
        self.assertIs(self.conn.call_by_alias, True)

    def test_chain_l2_typed_reconnect_l2(self):
        """ L2 hop A (MD6NOD), typed hop B (MD6BBS, itself a sysop NODE), C by a connect command, back to B: B is
            unproven """
        self.m()
        self.conn.user_db_ent = node_ent()          # B is a node of the sysop too
        self.send(b'C MD7XXX\r')
        self.assertTrue(self.rx(b'*** Connected to MD7XXX\r'))
        self.back(b'*** reconnected to MD6BBS\r')
        self.assertEqual(self.conn.to_call_str, 'MD6BBS')
        self.assertIs(self.conn.call_by_alias, True)
        self.send(b'm\r')
        self.assertFalse(self.rx(b'*** Connected to MD7YYY\r'))     # Gegenprobe: a typed hop never counts
        self.back()
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.m()                                    # back on the L2 hop A: works again
        self.assertEqual(self.conn.to_call_str, 'MD6BBS')

    def test_hop_entry_without_state_is_unproven(self):
        fwd_state(self.conn).hops.append(('MD6NOD', ''))
        self.conn.to_call_str = 'MD6BBS'
        self.assertTrue(self.rx(b'*** reconnected to MD6NOD\r'))
        self.assertIs(self.conn.call_by_alias, True)

    def test_reconnect_uses_the_window_up(self):
        self.m()
        self.send(b'B\r')
        self.rx(b'*** reconnected to MD6NOD\r')
        self.conn.user_db_ent = node_ent()
        self.assertFalse(self.rx(b'*** Connected to MD7XXX\r'))


class TestProgressLine(unittest.TestCase):
    def test_progress(self):
        for line in (b'Link setup...', b'*** Link setup', b'Trying MD6BBS', b'NOD:MD6NOD} Trying BOX',
                     b'Connecting...', b'please wait', b'*** wait'):
            self.assertTrue(is_progress_line(line), line)

    def test_no_progress(self):
        for line in (b'*** Connected to MD6BBS', b'Hallo', b'fm MD1AAA to MD2BBB ctl I00 trying', b'',
                     b'*** Link failure with BOX'):
            self.assertFalse(is_progress_line(line), line)


if __name__ == '__main__':
    unittest.main()
