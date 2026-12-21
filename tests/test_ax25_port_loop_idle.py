"""
Port loop pause (CLEANUP>AX25-2): 1 ms while frames come and go, 10 ms after LOOP_IDLE_ROUNDS rounds
without RX or TX; any RX or TX makes it fast again. Port built without __init__, sleep recorded.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf


def run_loop(rx_at=(), tx_at=(), rounds=120):
    port = AX25Port.__new__(AX25Port)
    port.port_id = 1
    port._loop_is_running = True
    port._TXD = 0.0
    n = {'round': 0}
    sleeps = []

    def rx():
        if n['round'] in rx_at:
            buf = RxBuf()
            buf.raw_data = b'frame'
            return buf
        return None

    def sleep(s):
        sleeps.append(s)
        n['round'] += 1
        if n['round'] >= rounds:
            port._loop_is_running = False

    port._rx = rx
    port._process_rx_buf = lambda buf: None
    port._task_Port = lambda: None
    port._tx_handler = lambda: n['round'] in tx_at
    with mock.patch.object(port_mod.time, 'sleep', sleep):
        port._port_loop()
    return sleeps


class TestLoopIdle(unittest.TestCase):
    def test_slows_down_when_idle(self):
        sleeps = run_loop()
        k = port_mod.LOOP_IDLE_ROUNDS
        self.assertEqual(set(sleeps[:k - 1]), {port_mod.LOOP_SLEEP_S})
        self.assertEqual(set(sleeps[k:]), {port_mod.LOOP_IDLE_SLEEP_S})
        self.assertLessEqual(port_mod.LOOP_IDLE_SLEEP_S, 0.02)          # TX wait stays far below TXD

    def test_rx_and_tx_make_it_fast_again(self):
        sleeps = run_loop(rx_at={80}, tx_at={100}, rounds=105)
        self.assertEqual(sleeps[79], port_mod.LOOP_IDLE_SLEEP_S)
        self.assertEqual(sleeps[80], port_mod.LOOP_SLEEP_S)              # frame received
        self.assertEqual(sleeps[100], port_mod.LOOP_SLEEP_S)             # frame sent
        self.assertEqual(set(sleeps[81:100]), {port_mod.LOOP_SLEEP_S})


if __name__ == '__main__':
    unittest.main()
