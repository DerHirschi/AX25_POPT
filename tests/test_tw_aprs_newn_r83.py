"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user point 7, APRS part), against
doc/protokolle/digipeater.md section 5 (APRS101, New-N paradigm) and doc/protokolle/aprs_digi_hops.md (hop limit,
our optional WIDE7-7):
- only the first element without H bit counts, elements in front must be repeated, their H bits stay;
- WIDEn-N / TRACEn-N with 1 <= N <= n <= 7; WIDEn-0, WIDEn* and N > n are no valid elements: not repeated;
- after our repeat no copy asks for more hops than the limit; n' - N' equals the hops done (New-N);
- our call (or the L2 digi's alias) explicitly as the next element: repeated with H, the rest unchanged, and
  exactly ONE frame goes out - APRS digi alone, L2 digi alone or both on (decision KOORDINATION>TESTWACHE-240);
- WIDE1-1 (fill-in) only as the first hop: behind repeated entries it is not repeated and no later element is
  taken instead (digipeater.md 5.2);
- loop / echo: our own call repeated in the path: never repeated again (also with the dupe filter off);
- the path never grows beyond 8 entries; the destination and the information field stay.
Fakes only (tests/aprs_fakes.py), nothing is sent. Calls MD<n>xxx.
"""
import re
import unittest
from unittest import mock

try:
    from aprs_fakes import CfgStore, FakeHandler, ais_cfg, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
except ImportError:
    from tests.aprs_fakes import CfgStore, FakeHandler, ais_cfg, aprs_cfg_patch, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe
from digi_sim import DIGI, DigiSim
from portgroup_sim import decode
from tw_digi_helpers import ctl_u, path_str, raw_frame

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


class TestFillIn(_Digi):
    """ 5.2 fill-in (APRS101 / New-N, aprs_digi_hops.md 'WIDE1-1 from a direct station'): WIDE1-1 is the first
    hop only """

    def test_direct(self):
        me = self.me + '*'
        self.assertEqual(self.path(['WIDE1-1']), [me])
        self.assertEqual(self.path(['WIDE1-1', 'WIDE2-1']), [me, 'WIDE2-1'])
        self.assertEqual(self.path(['WIDE1-1', 'WIDE2-2']), [me, 'WIDE2-2'])

    def test_behind_repeated_entries_not_repeated(self):
        for path in (['MD1AAA*', 'WIDE1-1'], ['MD1AAA*', 'MD2BBB*', 'WIDE1-1'], ['MD1AAA*', 'WIDE1-1', 'WIDE2-1'],
                     ['MD1AAA*', 'WIDE1-1', 'WIDE2-2'], ['WIDE2*', 'WIDE1-1']):
            with self.subTest(path=path):
                self.assertIsNone(self.path(path))


APRS_CALL = f'{DIGI}-1'         # the APRS digi call = the L2 digi call of DigiSim (SSID 1 = port 1)
ALIAS = 'MD2ALI'


class TestExplicitOwnCallOnce(unittest.TestCase):
    """ KOORDINATION>TESTWACHE-240 (DG83-7 decided): our call or alias as the next element is repeated, and with
    the APRS digi and the L2 digi both on the frame goes out exactly once. Real port receive path of D
    (tests/digi_sim.py: UI handler -> APRSmain, then the L2 digi), APRS core with fakes """

    def _out(self, vias, aprs_on, l2_on, managed=False, alias=''):
        store = CfgStore(ais=ais_cfg(ais_call=APRS_CALL),
                         digi=digi_cfg(digi_active=aprs_on, digi_ports=['1'], digi_dup_time=30),
                         igate=igate_cfg(igate_ports=[]))
        with aprs_cfg_patch(store), \
                DigiSim(digi_cfg=dict(managed_digi=managed, digi_alias=alias), a_connects=False) as sim:
            sim.cfg[DIGI]['digi_enabled'] = l2_on
            main, handler = make_aprs_main(FakeHandler(ports=(1,), stat_calls={1: [DIGI]}))
            port = sim.ports[1]
            port._rx_UI_handler = lambda ax25_frame: main.aprs_ax25frame_rx(1, ax25_frame.get_frame_conf())
            l2 = []
            port.tx_out = lambda fr, ch=0: l2.append(bytes(fr.data_bytes))
            raw = raw_frame('MD1AAA', 'APRS', vias, (), ctl_u('UI', pf=False), 0xF0, b'>explicit')
            port.rx_handler(decode(raw))
            sim.run_for(10)
            out = [path_str(decode(r)).split(',') for r in l2]
            for e in handler.ports[1].sent:
                if e.get('digi'):
                    out.append([c for c in ','.join(e['add_str'].upper().split(' ')[1:]).split(',') if c])
            return out

    def test_explicit_own_call(self):
        me = APRS_CALL
        for vias, want in (([me], [me + '*']), ([me, 'WIDE2-1'], [me + '*', 'WIDE2-1']),
                           ([me, 'MD4XYZ'], [me + '*', 'MD4XYZ'])):
            for aprs_on, l2_on, managed in ((True, False, False), (False, True, False), (False, True, True),
                                            (True, True, False), (True, True, True)):
                with self.subTest(vias=vias, aprs=aprs_on, l2=l2_on, managed=managed):
                    out = self._out(vias, aprs_on, l2_on, managed)
                    self.assertEqual(len(out), 1, out)
                    self.assertEqual(out[0], want)

    def test_alias(self):
        # the alias of the L2 digi (digi_alias); the APRS digi has no alias setting of its own
        for aprs_on in (False, True):
            for managed in (False, True):
                with self.subTest(aprs=aprs_on, managed=managed):
                    out = self._out([ALIAS, 'WIDE2-1'], aprs_on, True, managed, alias=ALIAS)
                    self.assertEqual(len(out), 1, out)
                    self.assertEqual(out[0], [ALIAS + '*', 'WIDE2-1'])

    def test_counter_check_nothing_on(self):
        self.assertEqual(self._out([APRS_CALL], False, False), [])


if __name__ == '__main__':
    unittest.main()
