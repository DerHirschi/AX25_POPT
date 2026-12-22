"""
Security review COMP B5 (R42): rx_buf_rawData, the received QSO text that AutoConnTask hands to the PMS forward
start after its connect script, keeps only its newest RX_RAW_MAX bytes. Before it grew over the whole link (COMP TOP:
up to 8/3 bytes per received byte). The newest text (prompt, SID) stays; '*** connected to' still empties it.
"""
import cli  # noqa: F401  (import order)
import unittest

from ax25.ax25_l3.ax25Connection import AX25Conn, RX_RAW_MAX


def _conn():
    conn = AX25Conn.__new__(AX25Conn)
    conn.rx_buf_rawData = bytearray()
    return conn


class TestRxRawBound(unittest.TestCase):
    def test_bounded_newest_bytes_stay(self):
        conn = _conn()
        chunk = bytes(range(256)) * 4
        for _ in range(100):                            # 100 KB received
            conn._add_rx_raw(chunk)
        conn._add_rx_raw(b'[FBB-7.0-AB1FHMRX$]\r>\r')
        self.assertEqual(len(conn.rx_buf_rawData), RX_RAW_MAX)
        self.assertTrue(bytes(conn.rx_buf_rawData).endswith(b'[FBB-7.0-AB1FHMRX$]\r>\r'))
        self.assertIsInstance(conn.rx_buf_rawData, bytearray)

    def test_small_text_unchanged(self):
        conn = _conn()
        conn._add_rx_raw(b'Hallo ')
        conn._add_rx_raw(b'Welt\r')
        self.assertEqual(bytes(conn.rx_buf_rawData), b'Hallo Welt\r')

    def test_one_big_block(self):
        conn = _conn()
        conn._add_rx_raw(b'x' * (RX_RAW_MAX + 10) + b'end')
        self.assertEqual(len(conn.rx_buf_rawData), RX_RAW_MAX)
        self.assertTrue(conn.rx_buf_rawData.endswith(b'end'))

    def test_bytes_buffer_of_stand_ins(self):
        conn = _conn()
        conn.rx_buf_rawData = b'abc'                    # some stand-ins of tests keep bytes
        conn._add_rx_raw(b'def')
        self.assertEqual(bytes(conn.rx_buf_rawData), b'abcdef')

    def test_limit(self):
        self.assertGreaterEqual(RX_RAW_MAX, 16 * 1024)  # a forward prompt and SID fit many times


if __name__ == '__main__':
    unittest.main()
