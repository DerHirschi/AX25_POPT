"""APRS messages (F7): received retries/copies are stored and notified once; an ACK is still
sent for every copy (send behaviour unchanged)."""
import datetime
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main


class TestMessageDupes(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]
        self.notified = []
        self.main.aprs_sms.register_callback(self.notified.append)
        self.t = 100000.0

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, info, path=('WIDE1-1',), from_call='MD1AAA', dt=0):
        self.t += dt
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=self.t):
            self.main.aprs_ax25frame_rx(0, ax25_conf(from_call, 'APDR16', list(path), info))

    def pool(self, typ='message'):
        return self.main.get_aprs_msg_pool()[typ]

    def test_retry_to_us_stored_once_acked_twice(self):
        self.rx(':MD9OWN   :hi{12')
        self.rx(':MD9OWN   :hi{12', path=('MD3CCC*', 'WIDE2-1'), dt=60)
        self.assertEqual(len(self.pool()), 1)
        self.assertEqual(len(self.notified), 1)
        self.assertEqual([s['text'] for s in self.port.sent], [b':MD1AAA   :ack12'] * 2)

    def test_new_msgno_is_new_message(self):
        self.rx(':MD9OWN   :hi{12')
        self.rx(':MD9OWN   :hi{13', dt=5)
        self.assertEqual(len(self.pool()), 2)

    def test_numbered_window(self):
        self.rx(':MD2BBB   :hallo{1')
        self.rx(':MD2BBB   :hallo{1', dt=2 * 3600 + 1)
        self.assertEqual(len(self.pool()), 2)

    def test_unnumbered(self):
        self.rx(':MD2BBB   :hallo')
        self.rx(':MD2BBB   :hallo', dt=60)
        self.rx(':MD2BBB   :hallo', dt=31 * 60)
        self.assertEqual(len(self.pool()), 2)

    def test_bulletin_repeats(self):
        for n in range(5):
            self.rx(':BLN1     :Treffen am Samstag', dt=1800)
        self.assertEqual(len(self.pool('bulletin')), 1)

    def test_pool_from_config_counts_as_seen(self):
        now = datetime.datetime.now()
        self.store.ais['aprs_msg_pool'] = {'message': [dict(format='message', **{'from': 'MD1AAA'},
                                                            addresse='MD2BBB', message_text='x', msgNo='5',
                                                            rx_time=now)],
                                           'bulletin': []}
        with mock.patch('ax25aprs.aprs_sms.time.time', return_value=now.timestamp() + 60):
            main, _ = make_aprs_main(FakeHandler())
            main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], ':MD2BBB   :x{5'))
        self.assertEqual(len(main.get_aprs_msg_pool()['message']), 1)


if __name__ == '__main__':
    unittest.main()
