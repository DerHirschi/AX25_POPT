"""
FT-QSO1 hook in the RX path of AX25Conn (_process_recv_data, OK of DEV-AX25 AX25>FILETRANSFER-13): after
_bbsFwd_rx, before the FT header lookup, ft_discard_rx() drops the block rests of an aborted DIDADIT reception.
Without a state it is a no-op: the data go on unchanged to the QSO window and the CLI.
"""
import os
import unittest
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ft import ax25FileTransfer as ft_mod
from ax25.ax25_ft import ft_didadit as dd
from cfg.popt_config import POPT_CFG

BLOCK_REST = dd.build_block(dd.DATA, dd.pack_data(8192, os.urandom(100)), md5=b'0' * 16)[:120]


def _conn(**kw):
    conn = AX25Conn.__new__(AX25Conn)
    conn.__dict__.update(rx_byte_count=0, rx_pack_count=0, app_bind=None, l3_link=None, _incoming_conn=False,
                         _rx_pid=0xF0, is_link=False, comp=None, ft_obj=None, ft_queue=[], ft_discard=None,
                         rx_buf_last_data=bytearray(b'MD1ABC de MD2DEF>\r'), cli=[], qso=[], notes=[], gaps=0)
    conn.__dict__.update(kw)
    conn._bbsFwd_rx = lambda data: False
    conn._prp_rx = lambda data: data
    conn._send_gui_QSO_rx = conn.qso.append
    conn._set_dest_call_fm_data_inp = lambda data: None
    conn._add_rx_raw = lambda data: None
    conn.exec_cli = lambda inp=b'': conn.cli.append(bytes(inp)) or True
    conn.send_sys_Msg_to_gui = conn.notes.append
    conn._fwd_rx_gap = lambda: conn.__dict__.update(gaps=conn.gaps + 1)
    return conn


class TestHook(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda *a: 1)
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_state_is_a_no_op(self):
        for data in (b'hello\r', BLOCK_REST):
            with self.subTest(data=data[:8]):
                conn = _conn()
                AX25Conn._process_recv_data(conn, bytearray(data))
                self.assertEqual(conn.cli, [data])          # unchanged to the CLI
                self.assertEqual(conn.qso, [bytearray(data)])
                self.assertEqual(conn.rx_buf_last_data, data)
                self.assertEqual((conn.notes, conn.gaps), ([], 0))

    def test_block_rests_are_dropped_then_text_goes_on(self):
        conn = _conn()
        conn.ft_discard = ft_mod.SessionDiscard(conn, 100)
        AX25Conn._process_recv_data(conn, bytearray(BLOCK_REST))
        self.assertEqual((conn.cli, conn.qso), ([], []))
        self.assertEqual(conn.rx_buf_last_data, b'')         # AutoConn/BBS detection: no line before the abort
        self.assertEqual(conn.gaps, 1)
        AX25Conn._process_recv_data(conn, bytearray(b'hello again\r'))
        self.assertEqual(conn.cli, [b'hello again\r'])
        self.assertIsInstance(conn.rx_buf_last_data, bytearray)     # the frame object goes on, not a bytes copy
        self.assertIsNone(conn.ft_discard)
        self.assertEqual(len(conn.notes), 1)
        self.assertIn(f'({100 + len(BLOCK_REST)} ', conn.notes[0])

    def test_a_new_didadit_start_is_not_dropped(self):
        conn = _conn()
        conn.ft_discard = ft_mod.SessionDiscard(conn)
        tags = dict(FILENAME='n.bin', SIZE=10, MD5='0' * 32)
        start = b'\r#DIDADIT#\r' + dd.build_block(dd.INFO, dd.text_block_data(tags.items()))
        with mock.patch.object(AX25Conn, '_ft_check_incoming_ft') as lookup:
            AX25Conn._process_recv_data(conn, bytearray(start))
        lookup.assert_called_once()                         # the header lookup sees the frame
        self.assertIsNone(conn.ft_discard)


if __name__ == '__main__':
    unittest.main()
