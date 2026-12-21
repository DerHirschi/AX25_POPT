""" Log audit LOGS>MESHTASTIC-1 (M1-M4): repeated mesh errors write one line per throttle window, not one each. """
import logging
import time
from unittest import mock
import unittest

from cfg import log_helpers
from meshtastic_stream_fake import FakeMeshtasticNode
from ax25.ax25_ports.mesh.meshtastic_stream import MeshtasticStreamDriver
from test_meshtastic_port import PortCase


class TestMeshLogThrottle(PortCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def test_connection_attempts_logged_once(self):
        port = self.make_port()
        with self.assertLogs('PoPT', level='WARNING') as logs:
            for _ in range(5):
                self.assertFalse(port._new_connection(None))
        self.assertEqual(len([line for line in logs.output if 'not possible in mode UI' in line]), 1)

    def test_bridge_error_logged_once_without_text(self):
        port = self.make_port()
        port.bridge = mock.MagicMock()
        port.bridge.on_text.side_effect = ValueError('Hallo geheim')
        pkt = mock.MagicMock(from_id='!0000abcd', payload=b'Hallo geheim')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            for _ in range(4):
                port._rx_mesh_text(pkt)
        self.assertEqual(len(logs.records), 1)
        self.assertNotIn('geheim', logs.output[0].split('\n')[0])
        port.bridge = None


class TestStreamHandlerThrottle(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def test_packet_handler_error_logged_once(self):
        fake = FakeMeshtasticNode()
        driver = MeshtasticStreamDriver(transport_factory=lambda target, timeout: fake.transport(), config_timeout=2.0)
        dev = driver.open({}, 2.0)
        self.addCleanup(dev.close)
        calls = []

        def broken(packet, interface=None):
            calls.append(1)
            raise RuntimeError('boom')
        driver.subscribe(broken, lambda interface=None: None)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            for _ in range(3):
                fake.inject(b'\xf5\x11x', 256)
            deadline = time.monotonic() + 3
            while len(calls) < 3 and time.monotonic() < deadline:
                time.sleep(0.02)
        self.assertEqual(len(calls), 3)
        self.assertEqual(len([r for r in logs.records if r.levelno == logging.ERROR]), 1)


if __name__ == '__main__':
    unittest.main()
