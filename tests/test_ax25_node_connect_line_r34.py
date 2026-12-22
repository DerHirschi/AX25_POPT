"""
R34 side finding: a node's '*** connected to X' line in one frame and the next frame right after it gave TWO
logbook lines (same text, ~1 ms apart), the call change, sound and live path ran twice. The next frame was
looked at together with the whole last frame, so the complete line of the last frame was taken again. Now only
the unfinished tail of the last frame is joined (a line split over two frames still counts once).
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state


def outgoing_conn():
    return SimpleNamespace(is_incoming_conn=False, rx_buf_last_data=bytearray(), to_call_str='MD6NOD',
                           _to_call_alias='', tx_byte_count=0, rx_byte_count=0, rx_buf_rawData=bytearray(),
                           _set_user_db_ent=mock.Mock(), _reinit_cli=mock.Mock(), ch_index=1, my_call_str='MD2DIG',
                           uid='MD2DIG:MD6NOD', port_id=0,
                           _popt_handler=SimpleNamespace(get_gui=lambda: None))


class TestNodeConnectLine(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        self.log_book = p.start()
        self.addCleanup(p.stop)
        self.conn = outgoing_conn()

    def _cmd(self, line: bytes):
        """ our connect command to the node before its answer (KOORDINATION>AX25-34, fwd_connect) """
        fwd_state(self.conn).note_tx(line, time.time())

    def _rx(self, data: bytes):
        """ as AX25Conn RX: look at the frame, then keep it as the last frame """
        ret = AX25Conn._set_dest_call_fm_data_inp(self.conn, data)
        self.conn.rx_buf_last_data = data
        return ret

    def test_line_then_next_frame_counts_once(self):
        self._cmd(b'C MD4XXX\r')
        self.assertTrue(self._rx(b'*** connected to MD4XXX\r'))
        self.assertFalse(self._rx(b'Welcome\r'))
        self.assertEqual(self.log_book.info.call_count, 1)
        self.assertEqual(self.conn.to_call_str, 'MD4XXX')
        self.assertEqual(self.conn._reinit_cli.call_count, 1)

    def test_line_split_over_two_frames(self):
        self._cmd(b'C MD4XXX-2\r')
        self.assertFalse(self._rx(b'Hello\r*** connected '))
        self.assertTrue(self._rx(b'to NOD:MD4XXX-2\rmore'))
        self.assertFalse(self._rx(b' text\r'))
        self.assertEqual(self.log_book.info.call_count, 1)
        self.assertEqual((self.conn.to_call_str, self.conn._to_call_alias), ('MD4XXX-2', 'NOD'))

    def test_reconnected_line_once(self):
        self._cmd(b'C MD4XXX\r')
        self._rx(b'*** connected to MD4XXX\r')
        self._cmd(b'B\r')                                    # our leave command (KOORDINATION>AX25-44)
        self._rx(b'*** reconnected to MD6NOD\r')
        self._rx(b'=>\r')
        self.assertEqual(self.log_book.info.call_count, 2)
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')

    def test_incoming_connection_ignored(self):
        self.conn.is_incoming_conn = True
        self._cmd(b'C MD4XXX\r')
        self.assertFalse(self._rx(b'*** connected to MD4XXX\r'))
        self.log_book.info.assert_not_called()


if __name__ == '__main__':
    unittest.main()
