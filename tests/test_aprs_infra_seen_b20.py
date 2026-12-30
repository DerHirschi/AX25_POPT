"""
B20 (PRIO 122 S3b, USERDB>APRS-5): the APRS core notes which calls it saw as IGate (after qAR/qAo) or digi
(H-marked), read by UserDB/sync - no pseudo calls, no own call (any SSID), one entry per UTC day with via
rf/is, bounded, and nothing is sent because of it. Fakes only, calls MD<n>xxx; APRS-IS never connected.
"""
import cli  # noqa: F401  (test convention: import cli first)
import threading
import unittest

from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ais_cfg, ax25_conf, digi_cfg, \
    igate_cfg, make_aprs_main
from ax25aprs import aprs_infra_seen as M
from ax25aprs.aprs_infra_seen import InfraSeen, infra_of_path

DAY = 86400.0
T0 = 1798761600.0                       # 2027-01-01 00:00 UTC


class Path(unittest.TestCase):
    def test_gate_and_digis(self):
        self.assertEqual(infra_of_path(['MD2DIG*', 'WIDE2-1', 'qAR', 'MD3GAT']),
                         [('APRS-DIGI', 'MD2DIG'), ('IGATE', 'MD3GAT')])
        self.assertEqual(infra_of_path(['MD2DIG-1*', 'MD4DIG*', 'qAo', 'MD3GAT-10']),
                         [('APRS-DIGI', 'MD2DIG-1'), ('APRS-DIGI', 'MD4DIG'), ('IGATE', 'MD3GAT-10')])

    def test_not_counted(self):
        for path in (['TCPIP*', 'qAC', 'MD3SRV'], ['qAS', 'MD3GAT'], ['qAX', 'MD3GAT'], ['qAU', 'MD3GAT'],
                     ['WIDE1*', 'WIDE2-1'], ['RELAY*', 'TRACE3-2*'], ['MD2DIG', 'WIDE2-2'], ['NOGATE*'],
                     ['RFONLY*'], ['TCPXX*', 'qAC', 'T2TEST'], ['qAR'], []):
            with self.subTest(path=path):
                self.assertEqual(infra_of_path(path), [])

    def test_hops_after_the_q_construct_ignored(self):
        self.assertEqual(infra_of_path(['qAR', 'MD3GAT', 'MD5XXX*']), [('IGATE', 'MD3GAT')])

    def test_own_calls_with_any_ssid_out(self):
        self.assertEqual(infra_of_path(['MD9OWN-2*', 'qAR', 'MD9OWN-10'], own_bases=['MD9OWN-7']), [])

    def test_doubles_once(self):
        self.assertEqual(infra_of_path(['MD2DIG*', 'MD2DIG*']), [('APRS-DIGI', 'MD2DIG')])


class Store(unittest.TestCase):
    def setUp(self):
        self.now = T0
        self.seen = InfraSeen(clock=lambda: self.now)

    def test_entry_per_day_and_via(self):
        self.seen.note_packet('MD1SRC', ['MD2DIG*'], 'rf')
        self.seen.note_packet('MD1SRC', ['MD2DIG*'], 'is')
        self.now += DAY
        self.seen.note_packet('md1src', ['md2dig*'], 'rf')
        got = sorted((e['via'], e['day']) for e in self.seen.snapshot())
        self.assertEqual(got, [('is', '270101'), ('rf', '270101'), ('rf', '270102')])
        e = self.seen.snapshot()[0]
        self.assertEqual(set(e), {'role', 'call', 'source', 'via', 'day', 'last'})
        self.assertEqual((e['role'], e['call'], e['source']), ('APRS-DIGI', 'MD2DIG', 'MD1SRC'))

    def test_old_days_dropped(self):
        self.seen.note_packet('MD1SRC', ['MD2DIG*'], 'rf')
        self.now += (M.KEEP_DAYS + 1) * DAY
        self.assertEqual(self.seen.snapshot(), [])

    def test_bounds(self):
        for i in range(M.MAX_CALLS + 10):
            self.seen.note_packet('MD1SRC', [f'MD{i:04d}*'], 'rf')
        calls = {e['call'] for e in self.seen.snapshot()}
        self.assertLessEqual(len(calls), M.MAX_CALLS)
        for i in range(M.MAX_SOURCES + 10):
            self.seen.note_packet(f'MD7S{i:02d}', ['MD2ZZZ*'], 'rf')
        self.assertLessEqual(len({e['source'] for e in self.seen.snapshot() if e['call'] == 'MD2ZZZ'}),
                             M.MAX_SOURCES)

    def test_threads(self):
        def work(n):
            for i in range(300):
                self.seen.note_packet(f'MD{n}SRC', [f'MD{n}D{i % 20:02d}*'], 'rf')
                self.seen.snapshot()
        threads = [threading.Thread(target=work, args=(n,)) for n in range(1, 5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.seen.snapshot()), 80)


class Core(unittest.TestCase):
    """ the real APRSmain: RF and IS receive note, nothing extra is sent """

    def setUp(self):
        self.store = CfgStore(ais=ais_cfg(ais_call='MD9OWN'), digi=digi_cfg(digi_ports=[]),
                              igate=igate_cfg(igate_ports=[]))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.ais = FakeIS()
        self.main._ais = self.ais

    def test_rf_and_is(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APRS', ['MD2DIG*', 'MD9OWN-3*', 'WIDE2-1'],
                                                 '>status'))
        self.main.callback({'raw': 'MD1BBB>APRS,MD4DIG*,qAR,MD3GAT:>hi', 'from': 'MD1BBB', 'to': 'APRS',
                            'path': ['MD4DIG*', 'qAR', 'MD3GAT'], 'format': 'status', 'status': 'hi'})
        got = sorted((e['role'], e['call'], e['source'], e['via']) for e in self.main.infra_seen())
        self.assertEqual(got, [('APRS-DIGI', 'MD2DIG', 'MD1AAA', 'rf'), ('APRS-DIGI', 'MD4DIG', 'MD1BBB', 'is'),
                               ('IGATE', 'MD3GAT', 'MD1BBB', 'is')])
        self.assertEqual(self.ais.lines, [])
        ports = self.handler.ports
        self.assertTrue(all(not p.sent for p in (ports.values() if hasattr(ports, 'values') else ports)))

    def test_bad_packet_does_not_stop_receive(self):
        self.main._infra_note({'from': None, 'path': 7}, 'rf')
        self.assertEqual(self.main.infra_seen(), [])


if __name__ == '__main__':
    unittest.main()
