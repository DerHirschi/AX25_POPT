"""
Fehlerjagd r42 (digi dupe check under load); user N137 22.12.: yes, window settable, 0 = off, counted per port:

    - APRS dupe rule: source + destination + information field within digi_dup_time, path ignored. Before,
      the raw packet with its path was the key: heard direct, after MD2DIG* and after WIDE2* it went out
      three times within 30 s.
    - several port RX threads: check-and-set under one lock (before: with 8 threads ws digipeated 778 of
      3000 packets twice)
Example calls MD<n>xxx only; nothing is sent (fakes).
"""
import threading
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe


def pk(raw, port='0'):
    pack = parse_aprs_fm_aprsframe(raw)
    pack['port_id'] = port
    return pack


class _Base(unittest.TestCase):
    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=['0', '1']), igate=igate_cfg(igate_ports=[])))
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.digi = self.main._digi


class TestDupeKey(_Base):
    def test_same_packet_via_other_digis_once(self):
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE1-1,WIDE2-1:>hello')))
        self.assertIsNone(self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG*,WIDE2-1:>hello')))
        self.assertIsNone(self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG,WIDE2*,WIDE2-1:>hello')))

    def test_other_text_or_destination_is_new(self):
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello again')))
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APZPOP,WIDE2-2:>hello')))
        self.assertIsNotNone(self.digi.handle_rx(pk('MD2BBB>APRS,WIDE2-2:>hello')))

    def test_dup_time_still_counts(self):
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1000.0):
            self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1029.0):
            self.assertIsNone(self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG*,WIDE2-1:>hello')))
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1031.0):
            self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))

    def test_key(self):
        self.assertEqual(self.digi.dupe_key({'raw': 'md1aaa>APRS,WIDE1-1*:>a:b', 'port_id': 1}),
                         ('1', 'MD1AAA', 'APRS', '>a:b'))

    def test_each_port_gets_its_copy(self):
        # TESTWACHE>APRS-4 (D1): the digi sends on the port it heard on; a second channel gets its own copy
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>r', port='0')))
        self.assertIsNotNone(self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG*,WIDE2-1:>r', port='1')))
        self.assertIsNone(self.digi.handle_rx(pk('MD1AAA>APRS,MD3DIG*,WIDE2-1:>r', port='1')))
        self.assertIsNone(self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>r', port='0')))


class TestWindowAndCount(_Base):
    def _digi_with(self, window):
        self.main._digi = None
        with aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=['0', '1'], digi_dup_time=window),
                                     igate=igate_cfg(igate_ports=[]))):
            main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        return main

    def test_zero_is_off(self):
        digi = self._digi_with(0)._digi
        for _ in range(3):
            self.assertIsNotNone(digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))

    def test_window_from_settings_and_clamped(self):
        from ax25aprs.aprs_digi import dupe_window
        self.assertEqual(dupe_window(10), 10)
        self.assertEqual((dupe_window(-5), dupe_window(99999), dupe_window('x'), dupe_window(None)), (0, 600, 30, 30))
        digi = self._digi_with(10)._digi
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1000.0):
            self.assertIsNotNone(digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1009.0):
            self.assertIsNone(digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))
        with mock.patch('ax25aprs.aprs_digi.time.time', return_value=1011.0):
            self.assertIsNotNone(digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello')))

    def test_dropped_counted_per_port(self):
        with mock.patch.object(self.main, 'count_stat') as count:
            self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello', port='0'))
            self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG*,WIDE2-1:>hello', port='0'))
            self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello', port='1'))
            self.digi.handle_rx(pk('MD1AAA>APRS,MD2DIG*,WIDE2-1:>hello', port='1'))
        self.assertEqual([c.args for c in count.call_args_list], [('digi_dupe:0',), ('digi_dupe:1',)])
        hourly = self.main.mon_stats.hourly
        self.digi.handle_rx(pk('MD1AAA>APRS,WIDE2-2:>hello', port='1'))     # real ring: per port and total
        self.assertEqual(hourly.total('digi_dupe:1'), 1)
        self.assertGreaterEqual(hourly.total('dec:digi_dupe'), 1)


class TestThreads(_Base):
    def test_each_packet_once_with_eight_port_threads(self):
        packs = [pk(f'MD1AAA>APRS,WIDE2-2:>n{n}', port=str(n % 2)) for n in range(2000)]
        passed, lock = [], threading.Lock()
        barrier = threading.Barrier(8)

        def run():
            barrier.wait()
            for pack in packs:
                if self.digi.handle_rx(dict(pack)) is not None:
                    with lock:
                        passed.append(pack['raw'])
        threads = [threading.Thread(target=run) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)
        self.assertEqual(len(passed), len(set(passed)))
        self.assertEqual(len(passed), 2000)


if __name__ == '__main__':
    unittest.main()
