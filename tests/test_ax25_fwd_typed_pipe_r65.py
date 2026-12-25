"""
Onward connect detection and app bindings (bug hunt R65 F1/F2, KOORDINATION): data a pipe backend (or the TNC
emulator) sends over the link is no line of our operator - it never sets an expected connect nor opens the short
command window (fwd_connect 6.); data coming in on such a link is never looked at for a node's answer. The link
holder text goes straight into the send buffer and never reaches the detection. Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import fwd_state
from test_ax25_fwd_connect_r42 import outgoing_conn


def _send_conn(app_bind=None):
    return SimpleNamespace(_await_disco=False, ft_obj=None, _link_holder_reset=mock.Mock(), is_incoming_conn=False,
                           tx_buf_rawData=mock.Mock(), _send_gui_QSO_tx=mock.Mock(), app_bind=app_bind)


class TestPipeTx(unittest.TestCase):
    def test_app_binding_data_opens_nothing(self):
        conn = _send_conn(app_bind=object())
        AX25Conn.send_data(conn, b'C MD4XXX\r')
        AX25Conn.send_data(conn, b'm\r')
        st = fwd_state(conn)
        self.assertIsNone(st.expecting(time.time()))
        self.assertFalse(st.typed(time.time()))

    def test_operator_line_still_noted(self):
        """ Gegenprobe: without an app binding the same lines are noted """
        conn = _send_conn()
        AX25Conn.send_data(conn, b'm\r')
        self.assertTrue(fwd_state(conn).typed(time.time()))
        AX25Conn.send_data(conn, b'C MD4XXX\r')
        self.assertEqual(fwd_state(conn).expecting(time.time())['target'], 'MD4XXX')


class TestPipeRx(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(ax25Connection, 'LOG_BOOK')
        p.start()
        self.addCleanup(p.stop)

    def test_answer_on_a_pipe_link_ignored(self):
        conn = outgoing_conn()
        fwd_state(conn).note_tx(b'C MD4XXX\r', time.time())
        conn.app_bind = object()
        self.assertFalse(AX25Conn._set_dest_call_fm_data_inp(conn, b'*** connected to MD4XXX\r'))
        self.assertEqual(conn.to_call_str, 'MD6NOD')

    def test_answer_without_pipe_taken(self):
        """ Gegenprobe """
        conn = outgoing_conn()
        fwd_state(conn).note_tx(b'C MD4XXX\r', time.time())
        self.assertTrue(AX25Conn._set_dest_call_fm_data_inp(conn, b'*** connected to MD4XXX\r'))
        self.assertEqual(conn.to_call_str, 'MD4XXX')


class TestLinkHolder(unittest.TestCase):
    def test_link_holder_text_opens_nothing(self):
        conn = SimpleNamespace(link_holder_on=True, link_holder_timer=0.0, link_holder_interval=1,
                               user_db_ent=None, link_holder_text='hold\r', tx_buf_rawData=mock.Mock())
        AX25Conn._link_holder_cron(conn)
        conn.tx_buf_rawData.buffer_write.assert_called_once_with(b'hold\r')
        self.assertIsNone(getattr(conn, '_fwd_connect', None))


if __name__ == '__main__':
    unittest.main()
