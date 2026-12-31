"""
GCV-104 (Jagd R83 J83-5, KOORDINATION>CORE-301): the forced cleanup (cleanup_force: shutdown, and since GCV-81 a SABM
right after the DISC) removed the object with lines still in rx_tx_buf_guiData. The QSO stream takes them only on a
channel (end_line of connection_manager.end_connection); channel 0 and a station without the stream (headless: QSO
store by qso_drain_task every 0.5 s) never read a removed object: the last lines of the old QSO were gone. Checked:
it happens (conn_cleanup with cleanup_force does not wait for the buffer, the drain task runs only every 0.5 s and
the SABM came 3 ms after the DISC, test_gcv102). Now drain_left_qso moves them to the QSO store first.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401
from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn, drain_left_qso
from ax25.ax25_ports.ax25Port import AX25Port
from classes.CLbuffers import ListBuffer
from core.qso_store import QsoStore

UID = 'MD1AAA:MD2BBB'


def conn_with(lines, ch=0, streamed=False, force=True, store=None):
    store = QsoStore() if store is None else store
    conn = mock.Mock(tx_buf_ctl=[], _prp_remote=None, uid=UID, ch_index=ch, cleanup_force=force)
    conn.__dict__['_link_ended'] = True
    conn.l3_state_id = 1
    buf = ListBuffer()
    for item in lines:
        buf.buffer_write(item)
    conn.rx_tx_buf_guiData = buf
    conn._popt_handler.ui_streams = SimpleNamespace(qso_on=streamed)
    conn._popt_handler.get_qso_store = lambda: store
    return conn, buf, store


LINES = [('RX', b'73 last line of the old QSO\r', 0), ('SYS', '*** note', 0)]


class Kept(unittest.TestCase):
    def test_forced_cleanup_keeps_the_lines(self):
        for ch, streamed in ((0, False), (0, True), (4, False)):
            with self.subTest(ch=ch, streamed=streamed):
                conn, buf, store = conn_with(LINES, ch, streamed)
                AX25Conn.conn_cleanup(conn)
                conn.own_port.del_connections.assert_called_once_with(conn=conn)
                self.assertTrue(buf.is_empty)
                self.assertEqual([e[1:] for e in store.get_qso(UID)], [('RX', LINES[0][1]), ('SYS', '*** note')])

    def test_channel_with_stream_left_to_end_line(self):
        """ counter-check: on a channel with the QSO stream on end_line pumps the buffer into the stream """
        conn, buf, store = conn_with(LINES, 3, True)
        AX25Conn.conn_cleanup(conn)
        self.assertFalse(buf.is_empty)
        self.assertEqual(store.get_uids(), [])
        conn._popt_handler.connection_manager.end_connection.assert_called_once_with(conn)

    def test_without_force_it_waits_as_before(self):
        conn, buf, store = conn_with(LINES, 0, False, force=False)
        AX25Conn.conn_cleanup(conn)
        conn.own_port.del_connections.assert_not_called()
        self.assertEqual((buf.is_empty, store.get_uids()), (False, []))

    def test_sabm_after_the_disc(self):
        """ the way of GCV-81 (AX25Port._ended_link_gone), as the repro of the Testwache """
        conn, buf, store = conn_with(LINES, 0, False, force=False)
        conn.conn_cleanup = lambda: AX25Conn.conn_cleanup(conn)
        port = SimpleNamespace(connections={})
        frame = SimpleNamespace(ctl_byte=SimpleNamespace(flag='SABM'), addr_uid=UID)
        self.assertTrue(AX25Port._ended_link_gone(port, conn, frame))
        self.assertTrue(buf.is_empty)
        self.assertEqual(len(store.get_qso(UID)), 2)

    def test_store_failure_still_removes(self):
        store = mock.Mock()
        store.drain_conn.side_effect = RuntimeError('boom')
        conn, _buf, _store = conn_with(LINES, store=store)
        with mock.patch.object(ax25Connection, 'logger') as log:
            AX25Conn.conn_cleanup(conn)
        self.assertTrue(log.warning.called)
        conn.own_port.del_connections.assert_called_once_with(conn=conn)

    def test_no_handler(self):
        conn = SimpleNamespace(uid=UID, ch_index=0, rx_tx_buf_guiData=ListBuffer())
        self.assertEqual(drain_left_qso(conn), 0)


if __name__ == '__main__':
    unittest.main()
