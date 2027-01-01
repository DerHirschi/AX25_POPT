"""APRS digi: path elements from the air that used to crash or log errors (A1, F2)."""
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from log_capture import LogCapture


class TestDigiPathElements(unittest.TestCase):

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[])))
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, path, info='>status'):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APRS', path, info))

    def test_trace_without_ssid_no_exception_no_send(self):
        self.rx(['TRACE'])                      # TypeError before the fix
        self.rx(['TRACE', 'WIDE2-1'], '>two')  # stays "not digipeated", as when it crashed
        self.assertEqual(self.port.sent, [])
        # the packet now reaches the monitor/RX processing
        self.assertEqual([p['from'] for p in self.main.ais_rx_buff], ['MD1AAA', 'MD1AAA'])

    def test_trace_with_ssid_unchanged(self):
        self.rx(['TRACE2-2'])
        self.assertEqual(self.port.sent[0]['add_str'], 'APRS MD9DIG* TRACE2-1')

    def test_invalid_ssid_debug_only(self):
        with LogCapture() as cap:
            self.rx(['WIDE1-1-X', 'WIDE2-1'])
        self.assertFalse([r for r in cap.records if r.levelname in ('ERROR', 'WARNING')])
        # digipeater.md 5.2 (CORE-337 DG83-4): the invalid element is the first one without H - nothing behind it
        # is ours (before: 'WIDE1-1-X MD9DIG*', H behind an unrepeated element)
        self.assertEqual(self.port.sent, [])


if __name__ == '__main__':
    unittest.main()
