"""
AX25Conn.requested_call: the destination our side chose when it built an outgoing connection. A node's
'*** connected to X' line changes to_call_str, not requested_call (DEV-CLI compares the two).
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state
from test_security_connected_to import make_conn


def first_frame(from_call, to_call, via=()):
    return AX25Frame(dict(from_call_str=from_call, to_call_str=to_call, via_calls=list(via), axip_add=('', 0)))


def conn_from(frame, rx):
    conn = AX25Conn.__new__(AX25Conn)
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    conn._init_address(frame.get_frame_conf(), rx)
    return conn


class TestRequestedCall(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(ax25Connection, 'LOG_BOOK')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_outgoing_keeps_the_chosen_destination(self):
        conn = conn_from(first_frame('MD1AAA', 'MD5NOD', via=['MD6DIG']), rx=False)
        self.assertEqual((conn.to_call_str, conn.requested_call), ('MD5NOD', 'MD5NOD'))
        self.assertTrue(conn.is_requested_call())

    def test_ssid_kept(self):
        conn = conn_from(first_frame('MD1AAA', 'MD2XYZ-1'), rx=False)
        self.assertEqual(conn.requested_call, 'MD2XYZ-1')

    def test_incoming_has_none(self):
        conn = conn_from(first_frame('MD2BBB', 'MD1AAA'), rx=True)
        self.assertEqual((conn.to_call_str, conn.requested_call), ('MD2BBB', None))
        self.assertFalse(conn.is_requested_call())
        self.assertFalse(conn.is_requested_call('MD2BBB'))

    def test_node_line_changes_to_call_not_requested_call(self):
        conn = make_conn(incoming=False, to_call='MD5NOD')
        conn._requested_call = 'MD5NOD'
        fwd_state(conn).note_tx(b'C MD1SYS\r', time.time())       # our connect command (KOORDINATION>AX25-34)
        self.assertTrue(conn._set_dest_call_fm_data_inp(b'*** connected to SYS:MD1SYS\r'))
        self.assertEqual(conn.to_call_str, 'MD1SYS')                  # the node said so ...
        self.assertEqual(conn.requested_call, 'MD5NOD')               # ... but we asked for the node
        self.assertFalse(conn.is_requested_call())

    def test_compare_ignores_case_and_ssid_zero(self):
        conn = conn_from(first_frame('MD1AAA', 'MD2BBB'), rx=False)
        self.assertTrue(conn.is_requested_call('md2bbb-0'))
        self.assertFalse(conn.is_requested_call('MD2BBB-1'))

    def test_read_only(self):
        conn = conn_from(first_frame('MD1AAA', 'MD2BBB'), rx=False)
        with self.assertRaises(AttributeError):
            conn.requested_call = 'MD1SYS'

    def test_object_without_init_is_safe(self):
        self.assertIsNone(AX25Conn.__new__(AX25Conn).requested_call)


if __name__ == '__main__':
    unittest.main()
