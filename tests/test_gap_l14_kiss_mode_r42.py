"""Gap audit r42 part 2, L14 (KOORDINATION>TNC-19): the device is not in KISS mode / the TNC is in command mode.

The port runs, but no frame will ever come; before only the log said so and the probe result stood passively in
the port settings. Now one monitor line (throttled, port_notice) for: data without a KISS frame on a KISS stream
port, TNC probe 'command mode and no KISS start command', 'consent needed', 'auto KISS failed'.
Counter checks: real KISS frames and a TNC prompt give no line; a TNC in KISS or with a start command none either.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port_KISS, port_notice
from ax25.ax25_ports.ax25Port_KISS import KISSSerial, KissTCP
from ax25.ax25_ports.tnc_probe import COMMAND, SILENT, ProbeResult
from device_fakes import FakeKissTnc, drain_rx, make_port, minimal_handler, port_cfg, ui_frame_bytes, wait_for

AX25 = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'L14')


class _Notices(unittest.TestCase):
    def setUp(self):
        port_notice.reset()
        self.addCleanup(port_notice.reset)
        self.sent = []
        self.handler = minimal_handler()
        self.handler.api = SimpleNamespace(sysmsg_to_gui=self.sent.append)


class TestNoKissFrame(_Notices):
    def _port(self):
        tnc = FakeKissTnc(0)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(8, 'KISSTCP', tnc.address), self.handler)
        self.addCleanup(port.close_device)
        self.assertTrue(wait_for(lambda: tnc.accepted >= 1))
        return tnc, port

    def _drain(self, port, seconds=0.6):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            port._rx()

    def test_text_gives_one_line(self):
        tnc, port = self._port()
        for _n in range(3):
            tnc.send(b'cmd:\r\nEH?\r\nthis is no KISS at all\r\n')
            self._drain(port, 0.3)
        self.assertEqual(len(self.sent), 1, self.sent)
        self.assertIn('8', self.sent[0])

    def test_kiss_frames_no_line(self):
        tnc, port = self._port()
        tnc.hear(AX25)
        self.assertEqual(drain_rx(port), [AX25])
        self.assertEqual(self.sent, [])


class _ProbePort:
    """ just what KISSSerial._tnc_probe needs """

    def __init__(self, handler, result, cfg, start=True):
        self.port_id = 9
        self._logTag = 'Port 9: '
        self._popt_handler = handler
        self._port_cfg = cfg
        self.device = None
        self.tnc_protocol = SimpleNamespace(is_enabled=True, device_start=lambda: b'\xc0' if start else b'')
        self._result = result


class TestProbeLines(_Notices):
    def _probe(self, mode=COMMAND, auto='', start=False, auto_on=False):
        result = ProbeResult('cmd:')
        result.mode = mode
        probe = mock.Mock()
        probe.run.return_value = result
        probe.auto_kiss.return_value = auto
        port = _ProbePort(self.handler, result, dict(parm_tnc_auto_kiss=auto_on), start)
        with mock.patch.object(ax25Port_KISS, 'TncProbe', return_value=probe), \
                mock.patch.object(ax25Port_KISS, 'serial_io', return_value=(None, None)), \
                self.assertLogs('PoPT', 'INFO'):
            KISSSerial._tnc_probe(port, 'cmd:')
        return port

    def test_command_mode_no_start(self):
        self._probe()
        self.assertEqual(len(self.sent), 1)

    def test_consent(self):
        self._probe(auto='consent', auto_on=True)
        self.assertEqual(len(self.sent), 1)            # the consent line only, not also 'command mode'

    def test_auto_kiss_failed(self):
        self._probe(auto='failed', auto_on=True)
        self.assertEqual(len(self.sent), 1)

    def test_start_command_no_line(self):
        self._probe(start=True)
        self.assertEqual(self.sent, [])

    def test_silent_no_line(self):
        self._probe(mode=SILENT)
        self.assertEqual(self.sent, [])

    def test_auto_kiss_ok_no_line(self):
        self._probe(auto='kiss', auto_on=True)
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
