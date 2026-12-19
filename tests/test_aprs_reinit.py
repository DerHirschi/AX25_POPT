"""APRSmain.reinit(): no crash without APRS-IS connection (F4); digi/IGate take over changed
settings like at start, without restart (F5)."""
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main

POS = '!5130.00N/00730.00E-test'


class TestReinit(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, info, path=('WIDE2-2',)):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', list(path), info))

    def test_reinit_without_ais_no_crash(self):
        self.assertIsNone(self.main.get_ais)
        self.main.reinit()          # AttributeError before (F4)
        self.assertEqual(self.handler.beacon_reinit, 1)

    def test_digi_settings_apply_on_reinit(self):
        self.rx(POS + '1')
        self.assertEqual(self.port.sent, [])
        self.store.digi['digi_ports'] = [0]
        self.main.reinit()
        self.rx(POS + '2')
        self.assertEqual(self.port.sent[0]['add_str'], 'APZPOP MD9DIG* WIDE2-1')   # same as at start
        self.store.digi['digi_active'] = False
        self.main.reinit()
        self.rx(POS + '3')
        self.assertEqual(len(self.port.sent), 1)

    def test_no_call_disables_digi_and_igate_on_reinit(self):
        self.store.digi['digi_ports'] = [0]
        self.store.ais['ais_call'] = ''
        self.main.reinit()
        self.rx(POS)
        self.assertEqual(self.port.sent, [])
        self.assertFalse(self.main._i_gate._igate_active)

    def test_igate_dup_time_on_reinit(self):
        self.store.igate['igate_dup_time'] = 5
        self.main.reinit()
        self.assertEqual(self.main._i_gate._igate_dup_time, 5)


if __name__ == '__main__':
    unittest.main()
