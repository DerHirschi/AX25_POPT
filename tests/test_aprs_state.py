"""aprs_state(): read-only status snapshot for the system schema (DEV-GUI), incl. IGate directions."""
import threading
import unittest
from unittest import mock

import aprslib

from aprs_fakes import (CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg,
                        make_aprs_main)
from ax25aprs.aprs_rate import RateCounter

POS = '!5130.00N/00730.00E-test'
KEYS = {'ais', 'server', 'rx_per_min', 'tx_per_min', 'beacon', 'beacons', 'digi', 'igate'}
IGATE_KEYS = {'active', 'rf_to_is', 'is_to_rf', 'is_to_rf_locked', 'rf_to_is_10min', 'is_to_rf_10min'}


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class TestRateCounter(unittest.TestCase):

    def test_window(self):
        clock = _Clock()
        rc = RateCounter(max_window=600, bucket=10, clock=clock)
        rc.add()
        rc.add(2)
        self.assertEqual(rc.count(60), 3)
        clock.t += 70
        rc.add()
        self.assertEqual(rc.count(60), 1)
        self.assertEqual(rc.count(600), 4)
        clock.t += 700
        self.assertEqual(rc.count(600), 0)

    def test_bounded(self):
        clock = _Clock()
        rc = RateCounter(max_window=60, bucket=5, clock=clock)
        for _ in range(1000):
            rc.add()
            clock.t += 1
        self.assertLessEqual(len(rc._buckets), 60 // 5 + 2)

    def test_threads(self):
        rc = RateCounter()
        threads = [threading.Thread(target=lambda: [rc.add() for _ in range(500)]) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(rc.count(600), 2000)


class TestAprsState(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[0]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.handler = FakeHandler(stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)

    def test_keys_and_readonly(self):
        state = self.main.aprs_state()
        self.assertEqual(set(state), KEYS)
        self.assertEqual(set(state['igate']), IGATE_KEYS)
        with self.assertRaises(TypeError):
            state['ais'] = 'up'
        with self.assertRaises(TypeError):
            state['igate']['active'] = False

    def test_ais_off_by_default(self):
        state = self.main.aprs_state()
        self.assertEqual(state['ais'], 'off')
        self.assertEqual(state['server'], '')

    def test_ais_connecting_and_up(self):
        self.main._ais_active = True
        self.main._ais_server_name = 'aprs.example.org'
        self.assertEqual(self.main.aprs_state()['ais'], 'connecting')
        self.main._ais = FakeIS()
        self.main.loop_is_running = True
        state = self.main.aprs_state()
        self.assertEqual(state['ais'], 'up')
        self.assertEqual(state['server'], 'aprs.example.org')

    def test_server_name_never_ip(self):
        name = self.main._server_display_name
        self.assertEqual(name('192.0.2.10'), '')
        self.assertEqual(name('2001:db8::1'), '')
        self.assertEqual(name('[2001:db8::1]'), '')
        self.assertEqual(name('aprs.example.org'), 'aprs.example.org')
        self.assertEqual(name(''), '')

    def test_igate_directions(self):
        ig = self.main.aprs_state()['igate']
        self.assertTrue(ig['active'])
        self.assertTrue(ig['rf_to_is'])
        # IS -> RF is switched on in the config but locked (user decision, question 5)
        self.assertFalse(ig['is_to_rf'])
        self.assertTrue(ig['is_to_rf_locked'])
        with mock.patch('ax25aprs.aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED', True):
            ig = self.main.aprs_state()['igate']
        self.assertTrue(ig['is_to_rf'])
        self.assertFalse(ig['is_to_rf_locked'])

    def test_igate_off(self):
        self.store.igate['igate_active'] = False
        self.main._i_gate.reinit()
        ig = self.main.aprs_state()['igate']
        self.assertEqual((ig['active'], ig['rf_to_is'], ig['is_to_rf'], ig['is_to_rf_locked']),
                         (False, False, False, False))

    def test_counters(self):
        self.main._ais = FakeIS()
        # gated RF -> IS (digipeated by another station) and digipeated by us (WIDE1-1)
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['MD3CCC*', 'WIDE2-1'], POS))
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD2BBB', 'APDR16', ['WIDE1-1'], POS))
        self.main.callback(aprslib.parse('MD5ZZZ>APRS,TCPIP*,qAC,T2TEST:' + POS))
        state = self.main.aprs_state()
        self.assertEqual(state['rx_per_min'], 3)
        self.assertEqual(state['igate']['rf_to_is_10min'], 1)
        self.assertEqual(state['igate']['is_to_rf_10min'], 0)
        # one line to IS + both frames digipeated on RF (WIDE2-1 after a used digi, WIDE1-1)
        self.assertEqual(len(self.main._ais.lines), 1)
        self.assertEqual(len(self.handler.ports[0].sent), 2)
        self.assertEqual(state['tx_per_min'], 3)

    def test_failed_is_send_not_counted(self):
        class BrokenIS(FakeIS):
            def sendall(self, line):
                raise aprslib.ConnectionError('gone')
        self.main._ais = BrokenIS()
        self.assertFalse(self.main.ais_tx('MD1AAA>APRS:>x'))
        self.assertEqual(self.main.aprs_state()['tx_per_min'], 0)

    def test_beacons(self):
        self.assertEqual(self.main.aprs_state()['beacon'], 'off')
        self.store.beacons = {
            'MD1AAA': {'be_from': 'MD1AAA', 'be_enabled': True},
            'MD1BBB': {'be_from': 'MD1BBB', 'be_enabled': False},
            'NOCALL': {'be_from': 'NOCALL', 'be_enabled': True},
        }
        self.main.reinit()
        state = self.main.aprs_state()
        self.assertEqual((state['beacon'], state['beacons']), ('on', 1))

    def test_digi_flag(self):
        self.assertTrue(self.main.aprs_state()['digi'])
        self.store.digi['digi_active'] = False
        self.main._digi.reinit()
        self.assertFalse(self.main.aprs_state()['digi'])

    def test_any_thread(self):
        results = []
        t = threading.Thread(target=lambda: results.append(self.main.aprs_state()))
        t.start()
        t.join()
        self.assertEqual(results[0]['ais'], 'off')


if __name__ == '__main__':
    unittest.main()
