"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user point 7, APRS part), against
doc/protokolle/digipeater.md section 5 (APRS101, New-N paradigm) and doc/protokolle/aprs_digi_hops.md (hop limit,
our optional WIDE7-7):
- only the first element without H bit counts, elements in front must be repeated, their H bits stay;
- WIDEn-N / TRACEn-N with 1 <= N <= n <= 7; WIDEn-0, WIDEn* and N > n are no valid elements: not repeated;
- after our repeat no copy asks for more hops than the limit; n' - N' equals the hops done (New-N);
- our call explicitly as the next element: repeated with H, the rest unchanged;
- loop / echo: our own call repeated in the path: never repeated again (also with the dupe filter off);
- the path never grows beyond 8 entries; the destination and the information field stay.
Fakes only (tests/aprs_fakes.py), nothing is sent. Calls MD<n>xxx.
"""
import re
import unittest
from unittest import mock

try:
    from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
except ImportError:
    from tests.aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe

ELEM = re.compile(r'^(WIDE|TRACE)(\d)-(\d+)$')


class _Digi(unittest.TestCase):
    LIMIT = 2
    DUP = 30

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=['0'], digi_max_hops=self.LIMIT, digi_dup_time=self.DUP),
                              igate=igate_cfg(igate_ports=[]))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.digi = self.main._digi
        self.me = self.digi._mycall.upper()
        self.now = 1000.0
        clock = mock.patch('ax25aprs.aprs_digi.time.time', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    _n = 0

    def path(self, path):
        """ the path of our copy through the digi's receive path (handle_rx), None: not repeated """
        _Digi._n += 1
        vias = ','.join(path)
        out = self.rx(f'MD1AAA>APRS,{vias}:>t{_Digi._n}') if vias else self.rx(f'MD1AAA>APRS:>t{_Digi._n}')
        return None if out is None else [p.upper() for p in out['path']]

    def rx(self, raw, at=None):
        self.now = at if at is not None else self.now + 100.0      # past the dupe window by default
        pack = parse_aprs_fm_aprsframe(raw)
        pack['port_id'] = '0'
        return self.digi.handle_rx(pack)


class TestNewNMatrix(_Digi):
    """ 5.2, 5.3: every WIDEn-N, first hop and behind two repeated digis, limits 2 and 7 """

    def _check_all(self):
        me = self.me + '*'
        for kind in ('WIDE', 'TRACE'):
            for n in range(1, 8):
                for big_n in range(0, 9):
                    for front in ([], ['MD1AAA*'], ['MD1AAA*', 'MD2BBB*']):
                        elem = f'{kind}{n}-{big_n}'
                        if front and n == 1 and big_n == 1:
                            continue        # WIDE1-1 behind other digis: fill-in or not, left open here
                        with self.subTest(path=front + [elem], limit=self.LIMIT):
                            new = self.path(front + [elem])
                            used = n - big_n
                            valid = 1 <= big_n <= n
                            if not valid or used >= self.LIMIT:
                                self.assertIsNone(new)
                                continue
                            self.assertIsNotNone(new)
                            self.assertEqual(new[:len(front)], front)       # H bits in front stay
                            self.assertEqual(new[len(front)], me)
                            rest = new[len(front) + 1:]
                            self.assertLessEqual(len(new), 8)
                            self.assertLessEqual(len(rest), 1)
                            if rest:
                                m = ELEM.match(rest[0])
                                self.assertIsNotNone(m, rest)
                                n2, nn2 = int(m.group(2)), int(m.group(3))
                                self.assertEqual(m.group(1), kind)
                                self.assertGreaterEqual(nn2, 1)
                                self.assertLessEqual(nn2, self.LIMIT - used - 1)    # never more than the limit
                                self.assertEqual(n2 - nn2, used + 1)                # New-N: n' - N' = hops done
                                self.assertLessEqual(n2, max(n, self.LIMIT))


class TestMatrixLimit2(TestNewNMatrix):
    LIMIT = 2

    def test_matrix(self):
        self._check_all()


class TestMatrixLimit7(TestNewNMatrix):
    LIMIT = 7

    def test_matrix(self):
        self._check_all()

    def test_wide7_7_optional(self):
        # aprs_digi_hops.md: with limit 7 a WIDE7-7 goes on as MYCALL*,WIDE7-6
        self.assertEqual(self.path(['WIDE7-7']), [self.me + '*', 'WIDE7-6'])


class TestOrder(_Digi):
    """ 5.2: only the first element without H counts """

    def test_element_behind_an_unrepeated_call(self):
        for path in (['MD4XYZ', 'WIDE2-2'], ['MD4XYZ', 'WIDE1-1'], ['MD1AAA*', 'MD4XYZ', 'WIDE2-1']):
            with self.subTest(path=path):
                self.assertIsNone(self.path(path))

    def test_repeated_entries_stay_a_prefix(self):
        # AX.25 2.2: H set only on a leading run of the path; an unrepeated element never in front of ours
        for path in (['MD1AAA*', 'WIDE1-1', 'WIDE2-1'], ['MD1AAA*', 'WIDE1-1'], ['MD4XYZ', 'WIDE2-2'],
                     ['WIDE1-1', 'WIDE2-1'], ['MD1AAA*', 'MD4XYZ', 'TRACE2-2']):
            with self.subTest(path=path):
                new = self.path(path)
                if new is None:
                    continue
                flags = [p.endswith('*') for p in new]
                self.assertEqual(flags, sorted(flags, reverse=True), new)

    def test_used_up_element(self):
        for path in (['WIDE2*'], ['WIDE2-0'], ['MD1AAA*', 'WIDE1*'], ['WIDE1*', 'WIDE2*']):
            with self.subTest(path=path):
                self.assertIsNone(self.path(path))

    def test_used_up_then_next_element(self):
        # 'WIDE1*' (a fill-in digi without trace) in front: the next element counts, the '*' stays
        self.assertEqual(self.path(['WIDE1*', 'WIDE2-1']), ['WIDE1*', self.me + '*'])

    def test_explicit_own_call(self):
        me = self.me
        self.assertEqual(self.path([me]), [me + '*'])
        self.assertEqual(self.path([me, 'WIDE2-1']), [me + '*', 'WIDE2-1'])
        self.assertEqual(self.path(['MD1AAA*', me, 'MD4XYZ']), ['MD1AAA*', me + '*', 'MD4XYZ'])


class TestLoopAndEcho(_Digi):
    """ 5.5: our own call repeated in the path - our own copy heard back or a loop - never again """
    DUP = 0

    def test_own_call_repeated(self):
        me = self.me + '*'
        for path in ([me, 'WIDE2-1'], ['MD1AAA*', me, 'WIDE3-1'], [me, 'MD1AAA*', 'WIDE2-1'], [me]):
            with self.subTest(path=path):
                self.assertIsNone(self.path(path))

    def test_own_copy_heard_back(self):
        out = self.rx('MD1AAA>APRS,WIDE2-2:>echo')
        self.assertIsNotNone(out)
        path = ','.join(out['path'])
        self.assertIsNone(self.rx(f'MD1AAA>APRS,{path}:>echo'))


class TestPacket(_Digi):
    """ 5.4: the path stays within 8 entries """

    def test_first_hop_through_handle_rx(self):
        # destination and text: tests/test_aprs_digi_dest.py
        out = self.rx('MD1AAA>APZXYZ,WIDE2-2:!5230.00N/01320.00E-hello')
        self.assertIsNotNone(out)
        self.assertEqual(out['path'], [self.me + '*', 'WIDE2-1'])

    def test_eight_entries_at_most(self):
        front = [f'MD4XX{i}*' for i in range(7)]
        new = self.path(front + ['WIDE2-2'])
        if new is not None:
            self.assertLessEqual(len(new), 8)
            self.assertEqual(new[:7], front)
            self.assertEqual(new[7], self.me + '*')


if __name__ == '__main__':
    unittest.main()
