"""
Security review COMP (R42), the parts in ax25Connection:
* B4: a link passes text unchanged in both ways (the RX path skips COMP). Compression that is on with the station
  ends with its off line when the link starts; before only TX stayed packed (one sided).
* B6: an error in the COMP decoder leaves the data as received, logged throttled; it does not end the receive path.
Calls MD<n>xxx, invented.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_comp.conn_comp import ConnComp
from ax25.ax25_l3.ax25Connection import AX25Conn


def _conn():
    conn = AX25Conn.__new__(AX25Conn)
    conn.uid = 'MD2BBB:MD1AAA'
    conn.is_link_remote = False
    conn.is_link = False
    conn.LINK_Connection = None
    conn._popt_handler = SimpleNamespace(connection_manager=SimpleNamespace(link_connections={}))
    return conn


class TestLinkEndsCompression(unittest.TestCase):
    def _comp_on(self):
        comp = ConnComp(notice=lambda text: None, busy=lambda: False)
        comp.peer_offers(b'[PoPT-1.0-C$]')
        self.assertEqual(comp.start(), '')
        self.assertIsNotNone(comp.active())
        return comp

    def test_link_switches_compression_off(self):
        conn = _conn()
        conn.comp = self._comp_on()
        with mock.patch.object(conn.comp, 'stop', wraps=conn.comp.stop) as stop:
            other = SimpleNamespace(uid='MD3CCC:MD1AAA', my_call_str='MD1AAA')
            self.assertTrue(AX25Conn.new_link_connection(conn, other))
        stop.assert_called_once_with()
        self.assertTrue(conn.is_link)

    def test_no_compression_nothing_to_do(self):
        conn = _conn()
        conn.comp = ConnComp(notice=lambda text: None, busy=lambda: False)
        with mock.patch.object(conn.comp, 'stop') as stop:
            AX25Conn.new_link_connection(conn, SimpleNamespace(uid='MD3CCC:MD1AAA', my_call_str='MD1AAA'))
        stop.assert_not_called()

    def test_stub_without_comp(self):
        conn = _conn()
        conn.comp = None
        self.assertTrue(AX25Conn.new_link_connection(conn, SimpleNamespace(uid='MD3CCC:MD1AAA',
                                                                            my_call_str='MD1AAA')))


class TestDecoderError(unittest.TestCase):
    def test_data_passed_on_and_logged(self):
        conn = _conn()
        conn.comp = SimpleNamespace(rx=mock.Mock(side_effect=ValueError('broken table')))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(AX25Conn._comp_rx(conn, b'\x01\x02abc'), bytearray(b'\x01\x02abc'))
        self.assertIn('COMP unpacking failed', '\n'.join(logs.output))

    def test_normal_unpack(self):
        conn = _conn()
        conn.comp = SimpleNamespace(rx=lambda data: b'plain ' + bytes(data))
        self.assertEqual(AX25Conn._comp_rx(conn, b'x'), bytearray(b'plain x'))


if __name__ == '__main__':
    unittest.main()
