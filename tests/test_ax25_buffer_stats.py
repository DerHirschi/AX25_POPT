"""
port.buffer_stats() (KOORDINATION 21.12., TESTBBS>AX25-14 U3): read-only buffer lengths of a port for the hourly
port dump of DEV-Logs (PRIO 65). Instead of an own log line. No lock waited for, never raises, no calls.
"""
import threading
import unittest
from collections import deque
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from ax25.ax25_ports.ax25Port import AX25Port
from classes.CLbuffers import ByteArrayBuffer, ListBuffer

KEYS = {'port_id', 'connections', 'tx_raw_bytes', 'tx_l3_frames', 'tx_2send', 'unack', 'unack_max', 'digi_buf',
        'digi_links', 'unproto_buf'}


def _port(conns):
    port = AX25Port.__new__(AX25Port)
    port.port_id = 3
    port.connections = {f'c{n}': c for n, c in enumerate(conns)}
    port._digi_buf = ListBuffer()
    port._unProto_buf = ListBuffer()
    port._digi_connections = {}
    return port


class TestBufferStats(unittest.TestCase):
    def test_sums_over_connections(self):
        raw = ByteArrayBuffer()
        raw.buffer_write(b'x' * 500)
        a = SimpleNamespace(tx_buf_unACK={0: 1, 1: 1, 2: 1}, tx_buf_rawData=raw, _tx_buf_l3=deque([1, 2]),
                            tx_buf_2send=[1])
        b = SimpleNamespace(tx_buf_unACK={0: 1}, tx_buf_rawData=ByteArrayBuffer(), _tx_buf_l3=deque(),
                            tx_buf_2send=[])
        port = _port([a, b])
        port._unProto_buf.buffer_write('ui')
        port._digi_connections = {'d1': 1, 'd2': 1}
        stats = port.buffer_stats()
        self.assertEqual(set(stats), KEYS)
        self.assertEqual(stats, dict(port_id=3, connections=2, tx_raw_bytes=500, tx_l3_frames=2, tx_2send=1,
                                     unack=4, unack_max=3, digi_buf=0, digi_links=2, unproto_buf=1))

    def test_no_lock_waited_for(self):
        """ a buffer whose lock another thread holds: buffer_stats returns all the same """
        port = _port([])
        port._digi_buf.buffer_write('frame')
        held, release = threading.Event(), threading.Event()

        def hold():
            with port._digi_buf._threadLock:
                held.set()
                release.wait(5)
        th = threading.Thread(target=hold)
        th.start()
        try:
            held.wait(5)
            self.assertEqual(port.buffer_stats()['digi_buf'], 1)
        finally:
            release.set()
            th.join()

    def test_never_raises(self):
        port = AX25Port.__new__(AX25Port)          # nothing set up
        stats = port.buffer_stats()
        self.assertEqual(set(stats), KEYS)
        self.assertEqual(stats['connections'], 0)


if __name__ == '__main__':
    unittest.main()
