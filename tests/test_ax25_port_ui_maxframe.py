"""
_tx_UI_buf sends at most parm_MaxFrame UI frames per TX round (bug found by DEV-Plan-Datei: the counter
was never increased, MaxFrame did not limit the UI buffer). Port object without device (object.__new__).
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports.ax25Port import AX25Port
from classes.CLbuffers import ListBuffer


def make_port(max_frame):
    p = object.__new__(AX25Port)
    p._port_cfg = {'parm_MaxFrame': max_frame}
    p._unProto_buf = ListBuffer()
    p.sent = []
    p.tx = lambda frame: p.sent.append(frame)
    return p


class TestUiMaxFrame(unittest.TestCase):
    def test_max_frame_per_round(self):
        p = make_port(2)
        for n in range(5):
            p._unProto_buf.buffer_write(n)
        self.assertTrue(p._tx_UI_buf())
        self.assertEqual(p.sent, [0, 1])
        self.assertTrue(p._tx_UI_buf())
        self.assertTrue(p._tx_UI_buf())
        self.assertEqual(p.sent, [0, 1, 2, 3, 4])
        self.assertFalse(p._tx_UI_buf())

    def test_order_kept_with_max_frame_one(self):
        p = make_port(1)
        for n in range(3):
            p._unProto_buf.buffer_write(n)
        rounds = 0
        while p._tx_UI_buf():
            rounds += 1
            self.assertEqual(len(p.sent), rounds)
        self.assertEqual(p.sent, [0, 1, 2])


if __name__ == '__main__':
    unittest.main()
