"""
Internal TXD / digi TXD of a port on time.monotonic (review R16 nit): a wall clock step back (NTP, manual
setting) used to push the TXD into the future and mute the port (and with B7 the whole port group).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port


class Clocks:
    def __init__(self):
        self.wall, self.mono = 1_800_000_000.0, 500.0

    def time(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def sleep(self, _s):
        pass


class TestTxdMonotonic(unittest.TestCase):
    def setUp(self):
        self.clk = Clocks()
        patch = mock.patch.object(port_mod, 'time', self.clk)
        patch.start()
        self.addCleanup(patch.stop)

    def test_wall_clock_step_back_does_not_mute_the_port(self):
        sent = []
        port = SimpleNamespace(port_id=0, _loop_is_running=True, _loop_watchdog=0, _rx=lambda: None,
                               _task_Port=lambda: None, _port_cfg={'parm_TXD': 400})
        AX25Port._set_TXD(port)
        self.assertAlmostEqual(port._TXD, 500.4)
        self.clk.wall -= 3600                       # clock set back by one hour
        self.clk.mono += 0.5                        # 0.5 s really passed

        def tx():
            sent.append(1)
            port._loop_is_running = False
        port._tx_handler = tx
        AX25Port._port_loop(port)
        self.assertEqual(sent, [1])

    def test_digi_txd(self):
        port = SimpleNamespace(_parm_digi_TXD=1600, _digi_buf=SimpleNamespace(is_empty=False))
        AX25Port._set_digi_TXD(port)
        self.assertAlmostEqual(port._digi_TXD, 501.6)
        self.clk.wall -= 3600
        self.assertFalse(AX25Port._tx_digi_buf(port))       # still waiting: 1.6 s not over
        self.clk.mono += 2
        port._digi_buf = SimpleNamespace(is_empty=True)
        self.assertFalse(AX25Port._tx_digi_buf(port))       # empty: nothing to send, no wait


if __name__ == '__main__':
    unittest.main()
