"""
APRS digi dupe check (64c2cfd9, N137): source + destination + information field within digi_dup_time, path
ignored; check-and-set under a lock. Testwache view beside DEV-APRS's tests/test_aprs_digi_dupes.py:
1. One packet heard direct, after another digi (MD2DIG*) and after WIDE2* with other packets in between: exactly
   one copy out within the window; the copy has our call in the path.
2. Window edge: 29.99 s still a dupe, 30.0 s new; digi_dup_time 0 = no dupe check; a changed window takes effect
   with reinit (the cache is kept).
3. Several digi ports: the digi sends on the port it heard on. The same packet heard on port 0 and on port 1 is
   two channels - expectedFailure APRS-D1: the key has no port, the copy for port 1 is dropped (old code: only an
   identical raw packet with the same path was dropped). Per-port dupe check as aprx (one dupe store per
   transmitter) - decision of DEV-APRS / coordination.
4. Several port threads, each packet heard on two ports at the same time: never more than one copy per port.
Calls MD<n>xxx only; nothing is sent (fakes).
"""
import threading
import unittest
from unittest import mock

try:
    from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
except ImportError:
    from tests.aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe


def pk(raw, port='0'):
    pack = parse_aprs_fm_aprsframe(raw)
    pack['port_id'] = port
    return pack


class _Base(unittest.TestCase):
    PORTS = ['0', '1']
    DUP = 30

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=list(self.PORTS), digi_dup_time=self.DUP),
                              igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.digi = self.main._digi
        self.now = 1000.0
        clock = mock.patch('ax25aprs.aprs_digi.time.time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def rx(self, raw, port='0', at=None):
        if at is not None:
            self.now = at
        return self.digi.handle_rx(pk(raw, port))


class TestOneCopy(_Base):
    def test_direct_digi_wide2_with_traffic_between(self):
        out = [self.rx('MD1AAA>APRS,WIDE1-1,WIDE2-1:>hello', at=1000.0)]
        self.rx('MD3CCC>APRS,WIDE2-2:>other', at=1002.0)
        out.append(self.rx('MD1AAA>APRS,MD2DIG*,WIDE2-1:>hello', at=1005.0))
        self.rx('MD3CCC>APRS,MD2DIG*,WIDE2-1:>other', at=1006.0)
        out.append(self.rx('MD1AAA>APRS,MD2DIG,WIDE2*:>hello', at=1012.0))
        out.append(self.rx('MD1AAA>APRS,MD5XYZ*,WIDE2-1:>hello', at=1029.0))
        sent = [o for o in out if o is not None]
        self.assertEqual(len(sent), 1, sent)
        self.assertIn(self.digi._mycall + '*', [p.upper() for p in sent[0]['path']], sent[0]['path'])

    def test_same_text_other_source_or_destination_passes(self):
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>hi', at=1000.0))
        self.assertIsNotNone(self.rx('MD1AAA-7>APRS,WIDE2-2:>hi', at=1001.0))
        self.assertIsNotNone(self.rx('MD1AAA>APZPOP,WIDE2-2:>hi', at=1002.0))


class TestWindow(_Base):
    def test_edge(self):
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>edge', at=1000.0))
        self.assertIsNone(self.rx('MD1AAA>APRS,MD2DIG*,WIDE2-1:>edge', at=1029.99))
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>edge', at=1030.0))

    def test_reinit_takes_a_new_window(self):
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>w', at=1000.0))
        self.store.digi['digi_dup_time'] = 5
        self.digi.reinit()
        self.assertIsNone(self.rx('MD1AAA>APRS,WIDE2-2:>w', at=1004.0))
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>w', at=1006.0))


class TestWindowOff(_Base):
    DUP = 0

    def test_zero_is_off(self):
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>z', at=1000.0))
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>z', at=1000.0))
        self.assertIsNotNone(self.rx('MD1AAA>APRS,MD2DIG*,WIDE2-1:>z', at=1001.0))


class TestPorts(_Base):
    PORTS = ['0', '1', '2']

    def test_not_digipeated_on_a_port_that_is_no_digi_port(self):
        self.assertIsNone(self.rx('MD1AAA>APRS,WIDE2-2:>p', port='5', at=1000.0))
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>p', port='0', at=1001.0))

    def test_once_per_port_on_the_same_port(self):
        self.assertIsNotNone(self.rx('MD1AAA>APRS,WIDE2-2:>q', port='0', at=1000.0))
        self.assertIsNone(self.rx('MD1AAA>APRS,MD2DIG*,WIDE2-1:>q', port='0', at=1003.0))

    @unittest.expectedFailure       # APRS-D1 (Testwache 22.12.): dupe key without the port
    def test_each_port_gets_its_copy(self):
        """ heard on port 0 (direct) and on port 1 (another channel, via MD2DIG): the digi sends on the port it
            heard on, so port 1's channel never gets the packet from us. aprx keeps one dupe store per
            transmitter. """
        a = self.rx('MD1AAA>APRS,WIDE2-2:>r', port='0', at=1000.0)
        b = self.rx('MD1AAA>APRS,MD2DIG*,WIDE2-1:>r', port='1', at=1001.0)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b, 'port 1 got no copy: dupe of the copy sent on port 0')
        self.assertEqual((a['txport'], b['txport']), ('0', '1'))


class TestThreads(_Base):
    def test_two_ports_six_threads_at_most_one_copy_per_port(self):
        packs = [(f'MD1AAA>APRS,WIDE2-2:>t{n}', port) for n in range(600) for port in ('0', '1')]
        out, lock = [], threading.Lock()
        barrier = threading.Barrier(6)

        def run():
            barrier.wait()
            for raw, port in packs:
                res = self.digi.handle_rx(pk(raw, port))
                if res is not None:
                    with lock:
                        out.append((raw, res['txport']))
        threads = [threading.Thread(target=run) for _ in range(6)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)
        self.assertEqual(len(out), len(set(out)), 'a copy twice on the same port')
        self.assertEqual(len({raw for raw, _p in out}), 600, 'a packet never went out')


if __name__ == '__main__':
    unittest.main()
