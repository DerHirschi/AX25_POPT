"""N162 (4), user decision 25.12. via coordination: the digi repeats foreign packets unchanged - their
destination (tocall) stays, APZPOP (APRS_SW_ID) only in our own packets. Fakes only, no radio. Calls MD<n>xxx."""
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_constant import APRS_SW_ID

POS = '!5130.00N/00730.00E-test'


class TestDigiKeepsDestination(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_active=False, igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def _digi_sent(self):
        return [e for e in self.port.sent if e.get('digi')]

    def test_foreign_tocall_kept(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        sent = self._digi_sent()
        self.assertEqual(len(sent), 1)
        dest = sent[0]['add_str'].split(' ')[0]
        self.assertEqual(dest, 'APDR16')
        self.assertNotIn(APRS_SW_ID, sent[0]['add_str'])
        self.assertEqual(sent[0]['own_call'], 'MD1AAA')
        self.assertEqual(sent[0]['text'], POS.encode())

    def test_foreign_tocall_with_ssid_kept(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APRS-2', ['WIDE2-2'], POS))
        sent = self._digi_sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]['add_str'].split(' ')[0], 'APRS-2')

    def test_digi_without_destination_not_sent(self):
        with self.assertLogs('PoPT', 'WARNING'):
            ok = self.main.send_APRS_as_UI({'port_id': '0', 'from': 'MD1AAA', 'path': ['MD9OWN*'], 'digi': True,
                                            'raw_message_text': POS})
        self.assertFalse(ok)
        self.assertEqual(self.port.sent, [])

    def test_own_packet_has_apzpop(self):
        self.assertTrue(self.main.send_APRS_as_UI({'port_id': '0', 'from': 'MD9OWN', 'to': 'APDR16', 'path': [],
                                                   'raw_message_text': '>status'}))
        self.assertEqual(self.port.sent[-1]['add_str'].split(' ')[0], APRS_SW_ID)


if __name__ == '__main__':
    unittest.main()
