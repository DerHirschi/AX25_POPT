"""
Onward connect through a node (KOORDINATION>AX25-34, user finding 22.12. ~16:50, ax25/ax25_l3/fwd_connect.py):
A) a node with TheNet/NET/ROM/BPQ reports the onward connect as 'ALIAS:CALL} Connected to [ALIAS:]CALL'; PoPT did
   not see it and kept the node's call on the channel.
B) a '*** connected to X' line in text the node only passed on (its monitor, a foreign station's text) switched the
   link to X although nobody connected onward: wrong call, user DB entry, CLI rights, logbook, sound.
Now a 'connected to' counts only after our own connect command over this link (window FWD_CONNECT_WINDOW_S),
'reconnected to' only back to an earlier hop. Calls and aliases are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection, fwd_connect
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import command_target, fwd_state, parse_answer
from log_assert import assert_no_logs


def outgoing_conn(incoming=False):
    return SimpleNamespace(is_incoming_conn=incoming, rx_buf_last_data=bytearray(), to_call_str='MD6NOD',
                           _to_call_alias='', tx_byte_count=0, rx_byte_count=0, rx_buf_rawData=bytearray(),
                           _set_user_db_ent=mock.Mock(), _reinit_cli=mock.Mock(), ch_index=1, my_call_str='MD2DIG',
                           uid='MD2DIG:MD6NOD', port_id=0,
                           _popt_handler=SimpleNamespace(get_gui=lambda: None))


class _Base(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.NOTSET)
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        self.log_book = p.start()
        self.addCleanup(p.stop)
        self.conn = outgoing_conn()

    def send(self, text: bytes, now=None):
        """ our side types a line into the link (AX25Conn.send_data notes it) """
        fwd_state(self.conn).note_tx(text, time.time() if now is None else now)

    def rx(self, data: bytes):
        ret = AX25Conn._set_dest_call_fm_data_inp(self.conn, data)
        self.conn.rx_buf_last_data = data
        return ret

    def remote(self):
        return self.conn.to_call_str, self.conn._to_call_alias


class TestFormats(_Base):
    def test_thenet_format_taken(self):
        self.send(b'C MD4DIG\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD} Connected to DIG:MD4DIG\r'))
        self.assertEqual(self.remote(), ('MD4DIG', 'DIG'))
        self.assertEqual(self.log_book.info.call_count, 1)
        self.assertEqual(self.conn._reinit_cli.call_count, 1)

    def test_bpq_format_without_alias(self):
        self.send(b'connect 2 MD4DIG\r')
        self.assertTrue(self.rx(b'MD6NOD} Connected to MD4DIG\r'))
        self.assertEqual(self.remote(), ('MD4DIG', ''))

    def test_tnn_format_any_case(self):
        self.send(b'c md4xxx\r')
        self.assertTrue(self.rx(b'*** CONNECTED to NOD:MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', 'NOD'))

    def test_command_split_over_two_sends(self):
        self.send(b'C MD4')
        self.send(b'XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))

    def test_answer_line_split_over_two_frames(self):
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'Hello\r*** connec'))
        self.assertTrue(self.rx(b'ted to MD4XXX\rmore'))
        self.assertFalse(self.rx(b' text\r'))
        self.assertEqual(self.log_book.info.call_count, 1)


class TestNotExpected(_Base):
    def test_monitor_text_without_command_no_change(self):
        """ finding B: the node's monitor shows a foreign station's '*** connected to' """
        with assert_no_logs(self, 'PoPT', logging.INFO):
            self.assertFalse(self.rx(b'fm MD5AAA to MD5BBB ctl I00 pid F0\r*** connected to MD9BAD\r'
                                     b'NOD:MD6NOD} Connected to MD9BAD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))
        self.log_book.info.assert_not_called()
        self.conn._set_user_db_ent.assert_not_called()

    def test_monitor_lines_never_looked_at(self):
        for line in (b'fm MD5AAA to MD5BBB ctl I00 pid F0 *** connected to MD9BAD',
                     b'12:00:01 *** connected to MD9BAD', b'MD5AAA>MD5BBB *** connected to MD9BAD'):
            self.assertIsNone(parse_answer(line), line)

    def test_window_runs_out(self):
        self.send(b'C MD4XXX\r', now=time.time() - fwd_connect.FWD_CONNECT_WINDOW_S - 1)
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_first_answer_uses_the_expectation_up(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertFalse(self.rx(b'*** connected to MD9BAD\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))

    def test_busy_ends_without_change(self):
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** Busy from MD4XXX\r'))
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_failure_thenet_format_ends_without_change(self):
        for end in (b'NOD:MD6NOD} Failure with MD4XXX\r', b'*** link failure with MD4XXX\r', b'*** no route to MD4XXX\r'):
            self.send(b'C MD4XXX\r')
            self.assertFalse(self.rx(end))
            self.assertFalse(self.rx(b'NOD:MD6NOD} Connected to MD4XXX\r'), end)
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_own_popt_node_answers_end_without_change(self):
        """ R50 BBS-84: the failure texts of a PoPT node and TNN's bare '*** DISCONNECTED' end the wait """
        for end in (b'*** Failed to connect to MD4XXX > Port 0\r', b'*** Failed to connect to MD4XXX - (Hans) > Port 1\r',
                    b'*** Link Busy: MD4XXX\r', b'*** Busy fm MD4XXX (NOD:MD6NOD)\r',
                    b'*** Disconnected fm MD4XXX (NOD:MD6NOD)\r', b'*** DISCONNECTED\r'):
            self.send(b'C MD4XXX\r')
            self.assertFalse(self.rx(end))
            self.assertFalse(self.rx(b'*** connected to MD4XXX\r'), end)
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_port_at_the_end_sets_the_expectation(self):
        self.send(b'C MD4XXX 2\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))

    def test_other_text_is_no_command(self):
        for text in (b'cq de MD2DIG\r', b'conv\r', b'C\r', b'hello C MD4XXX\r', b'convers MD4XXX\r'):
            self.send(text)
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))

    def test_incoming_connection_never(self):
        self.conn.is_incoming_conn = True
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))
        self.log_book.info.assert_not_called()


class TestDestination(_Base):
    def test_typed_call_ssid_exact(self):
        """ KOORDINATION>AX25-36 (2): a typed call must be the call of the answer, SSID exact, -0 = none """
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** connected to MD4XXX-2\r'))
        self.assertTrue(self.rx(b'*** connected to MD4XXX-0\r'))
        self.send(b'C NOD:MD5BOX-1\r')
        self.assertTrue(self.rx(b'MD4XXX-0} Connected to BOX:MD5BOX-1\r'))
        self.assertEqual(self.remote(), ('MD5BOX-1', 'BOX'))

    def test_other_call_never_taken(self):
        """ Security SOLL S1: another call than typed is foreign text, also as the only answer """
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** connected to MD9BAD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_typed_alias_takes_the_resolved_call(self):
        """ KOORDINATION>AX25-36 (2): an alias typed, the node answers with the call it resolved to. GCV-107: the
            assignment is not known, the prompt of the call confirms it """
        self.send(b'C DIGI\r')
        self.assertFalse(self.rx(b'*** connected to MD4XXX\r'))
        self.assertTrue(self.rx(b'MD4XXX> '))
        self.assertEqual(self.remote(), ('MD4XXX', ''))

    def test_chat_line_is_no_command(self):
        """ Security SOLL S1: 'c u later' set an expectation (destination 'U') """
        self.send(b'c u later\r')
        self.assertIsNone(fwd_state(self.conn).expect)
        self.assertFalse(self.rx(b'*** connected to MD1XYZ\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))

    def test_foreign_answer_before_the_node_answer(self):
        """ Security SOLL S1: after a real 'C MD1ABC' foreign text comes first; the node's answer is taken """
        self.send(b'C MD1ABC\r')
        self.assertFalse(self.rx(b'*** connected to MD1XYZ\r'))
        self.assertTrue(self.rx(b'*** connected to MD1ABC\r'))
        self.assertEqual(self.remote(), ('MD1ABC', ''))
        self.assertEqual(self.log_book.info.call_count, 1)

    def test_other_destination_not_taken_beside_the_right_one(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD9BAD\r*** connected to MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))
        self.assertEqual(self.log_book.info.call_count, 1)

    def test_other_destination_not_taken_after_another_answer(self):
        self.send(b'C MD4XXX\r')
        self.assertFalse(self.rx(b'*** connected to MD9BAD\r'))
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))


class TestReconnected(_Base):
    def test_back_to_the_earlier_hops(self):
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to NOD4:MD4XXX\r'))
        self.send(b'C MD5YYY\r')
        self.assertTrue(self.rx(b'*** connected to MD5YYY\r'))
        self.send(b'B\r')                                    # our leave command (KOORDINATION>AX25-44)
        self.assertTrue(self.rx(b'*** reconnected to NOD4:MD4XXX\r'))
        self.assertEqual(self.remote(), ('MD4XXX', 'NOD4'))
        self.send(b'quit\r')
        self.assertTrue(self.rx(b'NOD:MD6NOD} Reconnected to NOD:MD6NOD\r'))
        self.assertEqual(self.remote(), ('MD6NOD', ''))   # the stored hop had no alias (PP AX25-50)
        self.assertEqual(fwd_state(self.conn).hops, [])

    def test_reconnected_to_no_earlier_hop_ignored(self):
        self.assertFalse(self.rx(b'*** reconnected to MD9BAD\r'))
        self.send(b'C MD4XXX\r')
        self.assertTrue(self.rx(b'*** connected to MD4XXX\r'))
        self.assertFalse(self.rx(b'*** reconnected to MD9BAD\r'))
        self.assertEqual(self.remote(), ('MD4XXX', ''))


class TestSendData(unittest.TestCase):
    def _conn(self, incoming=False):
        return SimpleNamespace(_await_disco=False, ft_obj=None, _link_holder_reset=mock.Mock(),
                               is_incoming_conn=incoming, tx_buf_rawData=mock.Mock(), _send_gui_QSO_tx=mock.Mock())

    def test_send_data_notes_the_command(self):
        conn = self._conn()
        self.assertTrue(AX25Conn.send_data(conn, b'C MD4XXX\r'))
        self.assertEqual(fwd_state(conn).expect['target'], 'MD4XXX')

    def test_file_transfer_and_incoming_not_noted(self):
        conn = self._conn()
        AX25Conn.send_data(conn, b'C MD4XXX\r', file_trans=True)
        self.assertIsNone(getattr(conn, '_fwd_connect', None))
        conn = self._conn(incoming=True)
        AX25Conn.send_data(conn, b'C MD4XXX\r')
        self.assertIsNone(getattr(conn, '_fwd_connect', None))

    def test_expect_onward_connect_for_a_bare_alias(self):
        conn = outgoing_conn()
        conn.rx_buf_last_data = bytearray()
        with mock.patch.object(ax25Connection, 'LOG_BOOK'):
            AX25Conn.expect_onward_connect(conn, 'BOX')
            self.assertTrue(AX25Conn._set_dest_call_fm_data_inp(conn, b'*** connected to BOX:MD5BOX\r'))
        self.assertEqual((conn.to_call_str, conn._to_call_alias), ('MD5BOX', 'BOX'))

    def test_command_target(self):
        self.assertEqual(command_target(b'C 2 MD4XXX'), 'MD4XXX')
        self.assertEqual(command_target(b'connect md4xxx via MD2DIG'), 'MD4XXX')
        self.assertEqual(command_target(b'  CO NOD:MD4XXX'), 'NOD:MD4XXX')
        self.assertEqual(command_target(b'C MD4XXX v MD2DIG,MD3DIG'), 'MD4XXX')
        self.assertEqual(command_target(b'C BOX'), 'BOX')
        self.assertEqual(command_target(b'C MD4XXX 0'), 'MD4XXX')                 # R50: port at the end
        self.assertEqual(command_target(b'C MD4XXX via MD2DIG 12'), 'MD4XXX')
        for line in (b'C', b'C 2', b'cq MD4XXX', b'conv MD4XXX', b'', b'73', b'c u later', b'C MD4XXX!',
                     b'C MD4XXX hello', b'con MD4XXX', b'C MD4XXX via', b'C TOOLONGALIAS', b'C MD4XXX 123',
                     b'C MD4XXX via 2'):
            self.assertIsNone(command_target(line), line)


if __name__ == '__main__':
    unittest.main()
