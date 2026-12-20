"""F12: the IGate monitor shows an IS -> RF packet only if the port really accepted the frame."""
import unittest
from unittest import mock

import aprslib

from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main

POS = '!5130.00N/00730.00E-test'
IS_MSG = 'MD5ZZZ>APRS,TCPIP*,qAC,T2TEST::MD1AAA   :hallo{7'


class TestIGateMonIsToRf(unittest.TestCase):

    def setUp(self):
        # the gating logic behind the IS -> RF lock (A3) is what is tested here
        self._lock = mock.patch('ax25aprs.aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED', True)
        self._lock.start()
        self.addCleanup(self._lock.stop)
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[0]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.main._ais = FakeIS()
        self.port = self.handler.ports[0]
        self.gui_packs = []
        self.main.gui_add_igate_mon_pack = self.gui_packs.append
        # MD1AAA heard on RF port 0 (direct; since N59 it is also gated to IS - not part of these tests)
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        self.buf = self.main._i_gate.get_igate_mon_buf()
        self.buf.clear()
        self.gui_packs.clear()

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def test_refused_frame_not_shown(self):
        self.main.callback(aprslib.parse(IS_MSG))
        self.assertEqual(len(self.port.refused), 1)
        self.assertEqual(list(self.buf), [])
        self.assertEqual(self.gui_packs, [])

    def test_sent_frame_shown(self):
        pack = aprslib.parse(IS_MSG)
        pack['raw_message_text'] = ':MD1AAA   :hallo{7'
        self.main.callback(pack)
        self.assertEqual(len(self.port.sent), 1)
        self.assertEqual(len(self.buf), 1)
        self.assertEqual(self.buf[0]['from'], 'MD5ZZZ')
        self.assertEqual(len(self.gui_packs), 1)

    def test_send_as_ui_return_value(self):
        self.assertFalse(self.main.send_APRS_as_UI({'port_id': ''}))
        self.assertFalse(self.main.send_APRS_as_UI({'port_id': 'x'}))
        self.assertFalse(self.main.send_APRS_as_UI({'port_id': '7', 'from': 'MD1AAA'}))
        self.assertFalse(self.main.send_APRS_as_UI({'port_id': '0', 'from': 'MD1AAA'}))
        self.assertTrue(self.main.send_APRS_as_UI({'port_id': '0', 'from': 'MD1AAA', 'path': [],
                                                   'raw_message_text': '>status'}))


if __name__ == '__main__':
    unittest.main()
