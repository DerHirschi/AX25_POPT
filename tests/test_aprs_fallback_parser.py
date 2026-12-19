"""PoPT fallback parser (F6): IGate status frames '<IGATE,...' are recognised (IGate table),
receive/display only - never digipeated or gated; other unknown formats stay dropped."""
import unittest
from unittest import mock

import aprslib

from aprs_fakes import (CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg,
                        make_aprs_main)
from ax25aprs.aprs_dec import parse_aprs_with_fallback

IGATE_STATUS = '<IGATE,MSG_CNT=3,LOC_CNT=12'


class TestParser(unittest.TestCase):

    def test_igate_status(self):
        pack = parse_aprs_with_fallback(f'MD1AAA>APDW17,WIDE2-2:{IGATE_STATUS}')
        self.assertEqual(pack['format'], 'igate')
        self.assertTrue(pack['popt_fallback'])
        self.assertEqual(pack['raw'], f'MD1AAA>APDW17,WIDE2-2:{IGATE_STATUS}')
        self.assertEqual(pack['from'], 'MD1AAA')

    def test_bytes_like_aprs_is(self):
        pack = parse_aprs_with_fallback(f'MD1AAA>APDW17,TCPIP*,qAC,T2TEST:{IGATE_STATUS}\r\n'.encode())
        self.assertEqual(pack['raw'], f'MD1AAA>APDW17,TCPIP*,qAC,T2TEST:{IGATE_STATUS}')

    def test_known_formats_unchanged(self):
        raw = 'MD1AAA>APDR16,WIDE1-1:!5130.00N/00730.00E-x'
        self.assertEqual(parse_aprs_with_fallback(raw), aprslib.parse(raw))

    def test_other_unknown_still_raises(self):
        with self.assertRaises(aprslib.UnknownFormat):
            parse_aprs_with_fallback('MD1AAA>MD2XXX:hello')
        with self.assertRaises(aprslib.UnknownFormat):
            parse_aprs_with_fallback('MD1AAA>APRS:<capabilities only')


class TestReceiveOnly(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[0]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.ais = FakeIS()
        self.main._ais = self.ais
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def test_rf_igate_status_not_digipeated_not_gated(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDW17', ['MD3CCC*', 'WIDE2-2'], IGATE_STATUS))
        self.assertEqual(self.port.sent + self.port.refused, [])
        self.assertEqual(self.ais.lines, [])
        tab = self.main.get_igates_tab()
        self.assertEqual(tab['MD1AAA']['last']['data']['LOC_CNT'], 12)

    def test_rf_unknown_text_still_dropped(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'MD2XXX', ['WIDE2-2'], 'hello'))
        self.assertEqual(len(self.main.ais_rx_buff), 0)
        self.assertEqual(self.port.sent, [])

    def test_is_stream_parser_unchanged(self):
        # APRS-IS already used the PoPT parser before A1 (aprs_is_override.APRS_IS._parse)
        from ax25aprs import aprs_is_override
        is_client = aprs_is_override.APRS_IS('MD9DIG', '-1', 'localhost', 10093, True)
        self.assertIs(is_client._parse, aprs_is_override.parse)

if __name__ == '__main__':
    unittest.main()
