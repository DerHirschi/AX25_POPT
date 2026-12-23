"""KOORDINATION>TNC-18 (spec check, DEV-Plan-Protokoll): the TNC2-EMU port feeds port.emu_hourly.

core/statistics/tnc_provider.py reads port.emu_hourly (HourlyCounters) for the hourly/daily values of the
statistics window: clients, bytes_rx/bytes_tx, frames_in/frames_out, dropped and channels in use. The port
had none, so the statistics showed only the state now.
"""
import socket
import time
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
from ax25.ax25_ports.tnc_emu.hostmode import build_block
from core.statistics.hourly import HourlyCounters
from tests.test_tnc_emu_port import setup_port_cfg, make_handler, PORT_ID


class TestEmuHourly(unittest.TestCase):
    def setUp(self):
        setup_port_cfg()
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        self.addCleanup(self.port.close_device)
        self.sock = None

    def tearDown(self):
        if self.sock is not None:
            self.sock.close()

    def loop(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.port._rx()

    def total(self, name):
        return self.port.emu_hourly.total(name)

    def test_ring_is_there_for_the_provider(self):
        self.assertIsInstance(self.port.emu_hourly, HourlyCounters)

    def test_client_bytes_counted(self):
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.loop(lambda: self.port.transport.connected)
        self.sock.sendall(build_block(0, True, b'V'))
        self.loop(lambda: self.port.transport.tx_bytes > 0)
        self.port._feed_hourly(force=True)
        self.assertEqual(self.total('clients'), 1)
        self.assertEqual(self.total('bytes_rx'), self.port.transport.rx_bytes)
        self.assertEqual(self.total('bytes_tx'), self.port.transport.tx_bytes)
        self.assertGreater(self.total('bytes_tx'), 0)

    def test_only_the_growth_is_added(self):
        self.port.bridge_dropped = 3
        self.port._feed_hourly(force=True)
        self.port._feed_hourly(force=True)
        self.port.bridge_dropped = 5
        self.port._feed_hourly(force=True)
        self.assertEqual(self.total('dropped'), 5)

    def test_counter_started_again_is_the_new_base(self):
        self.port.kiss.frames_in = 10
        self.port._feed_hourly(force=True)
        self.port.kiss.frames_in = 2              # e.g. counters of a new object
        self.port._feed_hourly(force=True)
        self.port.kiss.frames_in = 4
        self.port._feed_hourly(force=True)
        self.assertEqual(self.total('frames_in'), 12)

    def test_channels_in_use_seen_once_per_hour(self):
        chans = self.port.session.table.channels
        chans[0].active = True
        chans[2].active = True
        self.port._feed_hourly(force=True)
        self.port._feed_hourly(force=True)
        self.assertEqual(self.total('channels'), 2)

    def test_not_more_often_than_every_second(self):
        self.port.bridge_dropped = 1
        self.port._feed_hourly(force=True)
        self.port.bridge_dropped = 2
        self.port._feed_hourly()                  # within HOURLY_EVERY_S: nothing yet
        self.assertEqual(self.total('dropped'), 1)


if __name__ == '__main__':
    unittest.main()
