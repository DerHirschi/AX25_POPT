"""PRIO 23 G4 / F5: IGate and digi note why they did or did not gate / digipeat a packet (display only).
Every case also checks that what is sent stays exactly as before (same frames as without the notes)."""
import threading
import unittest

from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main

from ax25aprs.aprs_decisions import DIGI_CODES, IGATE_CODES, DecisionLog, is_sent


class TestDecisionLog(unittest.TestCase):

    def test_bounded_and_per_packet(self):
        log = DecisionLog(max_packets=3, per_packet=2)
        for n in range(5):
            log.note(f'P{n}', 'digi_dupe', now=n)
        self.assertEqual(len(log), 3)
        self.assertEqual(log.get('P0'), [])
        for n in range(3):
            log.note('P4', f'c{n}', now=10 + n)
        self.assertEqual([c for _t, c, _d in log.get('P4')], ['c1', 'c2'])

    def test_never_raises(self):
        log = DecisionLog()
        log.note(None, 'digi_ok')
        log.note('', 'digi_ok')
        log.note(object(), object(), object())          # odd values: kept as text, no exception
        self.assertEqual(log.get(None), [])

    def test_threads(self):
        log = DecisionLog(max_packets=500)
        threads = [threading.Thread(target=lambda k=k: [log.note(f'{k}-{n}', 'ig_dupe') for n in range(300)])
                   for k in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(log), 500)

    def test_codes(self):
        self.assertTrue(is_sent('digi_ok'))
        self.assertFalse(is_sent('digi_dupe'))
        self.assertEqual(len(set(DIGI_CODES + IGATE_CODES)), len(DIGI_CODES) + len(IGATE_CODES))


class _Base(unittest.TestCase):
    DIGI = {}
    IGATE = {}

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(**self.DIGI), igate=igate_cfg(**self.IGATE)))
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, path, info='>status', frm='MD1AAA'):
        self.main.aprs_ax25frame_rx(0, ax25_conf(frm, 'APRS', path, info))
        return self.main.ais_rx_buff[-1]['raw']

    def codes(self, raw, part):
        return [code for _t, code, _d in self.main.get_decisions(raw)[part]]


class TestDigiReasons(_Base):
    DIGI = dict(digi_ports=[0])
    IGATE = dict(igate_ports=[])

    def test_each_case(self):
        raw = self.rx(['WIDE1-1'])
        self.assertEqual(self.codes(raw, 'digi'), ['digi_ok'])
        self.assertEqual(self.main.get_decisions(raw)['digi'][0][2], 'MD9DIG*')
        self.assertEqual(len(self.port.sent), 1)
        self.rx(['WIDE1-1'])                                            # same packet again
        self.assertEqual(self.codes(raw, 'digi'), ['digi_ok', 'digi_dupe'])
        self.assertEqual(len(self.port.sent), 1)
        cases = [
            (['MD9DIG*', 'WIDE2-1'], '>loop', 'digi_loop'),
            (['WIDE2-0'], '>hops', 'digi_hops_used'),
            (['MD1DIG*', 'WIDE1-1'], '>notdirect', 'digi_wide1_not_direct'),
            (['TRACE'], '>trace', 'digi_trace_nossid'),
            (['MD1XYZ'], '>alias', 'digi_no_alias'),
            ([], '>nopath', 'digi_no_path'),
        ]
        for path, info, code in cases:
            with self.subTest(code=code):
                raw = self.rx(path, info)
                self.assertEqual(self.codes(raw, 'digi'), [code])
        raw = self.rx(['WIDE1-1'], '>own', frm='MD9OWN')
        self.assertEqual(self.codes(raw, 'digi'), ['digi_own_call'])
        self.assertEqual(len(self.port.sent), 1)                         # nothing else was sent

    def test_process_path_returns_its_reason(self):
        """ the reason is returned, not kept in the instance (several port RX threads) """
        digi = self.main._digi
        self.assertEqual(digi._process_path({'path': ['WIDE2-0']}), (None, 'digi_hops_used'))
        self.assertEqual(digi._process_path({'path': ['MD1XYZ']}), (None, 'digi_no_alias'))
        self.assertEqual(digi._process_path({'path': ['WIDE2-2']}), (['MD9DIG*', 'WIDE2-1'], 'digi_ok'))
        self.assertFalse(hasattr(digi, '_path_reason'))

    def test_sent_frame_unchanged(self):
        self.rx(['WIDE2-2'])
        self.assertEqual(self.port.sent[0]['add_str'], 'APZPOP MD9DIG* WIDE2-1')


class TestDigiFillinReason(_Base):
    DIGI = dict(digi_ports=[0], digi_trace_all=False)
    IGATE = dict(igate_ports=[])

    def test_fillin_no_wide2(self):
        raw = self.rx(['WIDE2-1'])
        self.assertEqual(self.codes(raw, 'digi'), ['digi_fillin_wide'])
        self.assertEqual(self.port.sent, [])


class TestDigiOffReasons(_Base):
    DIGI = dict(digi_ports=[1])
    IGATE = dict(igate_ports=[])

    def test_other_port(self):
        raw = self.rx(['WIDE1-1'])
        self.assertEqual(self.codes(raw, 'digi'), ['digi_port'])
        self.assertEqual(self.port.sent, [])


class TestIGateReasons(_Base):
    DIGI = dict(digi_ports=[])
    IGATE = dict(igate_ports=[0])

    def test_rf_to_is_cases(self):
        raw = self.rx(['MD1DIG*', 'WIDE2-1'])
        self.assertEqual(self.codes(raw, 'igate'), ['ig_is_ok'])
        self.rx(['MD1DIG*', 'WIDE2-1'])
        self.assertEqual(self.codes(raw, 'igate'), ['ig_is_ok', 'ig_dupe'])
        raw = self.rx(['WIDE1-1'], '>direct')
        self.assertEqual(self.codes(raw, 'igate'), ['ig_is_ok'])                # N59: heard direct -> gated
        raw = self.rx(['MD1DIG*', 'NOGATE'], '>nogate')
        self.assertEqual(self.codes(raw, 'igate'), ['ig_nogate'])
        self.assertEqual(self.port.sent, [])                            # IGate never sends on RF here


class TestIGateDirectHeard(_Base):
    """ N59 (user decision): packets heard directly go to APRS-IS; TCPIP/TCPXX/NOGATE/RFONLY never """
    DIGI = dict(digi_ports=[])
    IGATE = dict(igate_ports=[0])

    def setUp(self):
        super().setUp()
        self.ais = FakeIS()
        self.main._ais = self.ais

    def test_direct_heard_gated(self):
        for path, info in ((['WIDE1-1', 'WIDE2-1'], '>direct wide'), ([], '>no path')):
            with self.subTest(path=path):
                self.rx(path, info)
                self.assertTrue(self.ais.lines[-1].startswith('MD1AAA>APRS'), self.ais.lines)
                self.assertIn(',qAR,MD9DIG:' + info, self.ais.lines[-1])
        self.assertEqual(self.port.sent, [])                            # nothing on RF

    def test_digipeated_still_gated(self):
        self.rx(['MD1DIG*', 'WIDE2-1'])
        self.assertEqual(len(self.ais.lines), 1)

    def test_excluded_paths_not_gated(self):
        cases = (['TCPIP'], ['TCPIP*'], ['TCPXX*'], ['NOGATE'], ['RFONLY'], ['WIDE1-1', 'NOGATE'])
        for n, path in enumerate(cases):
            with self.subTest(path=path):
                raw = self.rx(path, f'>x{n}')
                self.assertIn(self.codes(raw, 'igate')[-1], ('ig_nogate', 'ig_internet'))
        self.assertEqual(self.ais.lines, [])

    def test_thirdparty_inner_path_checked(self):
        for info in ('}MD2BBB>APRS,TCPIP,MD7GW*:>inner', '}MD2CCC>APRS,NOGATE:>inner2'):
            raw = self.rx(['WIDE1-1'], info)
            self.assertEqual(self.main.ais_rx_buff[-1].get('format'), 'thirdparty')
            self.assertEqual(self.codes(raw, 'igate'), ['ig_nogate'])
        self.assertEqual(self.ais.lines, [])
        self.rx(['WIDE1-1'], '}MD2DDD>APRS,MD7DIG*:>inner ok')                  # inner path clean: gated
        self.assertEqual(len(self.ais.lines), 1)

    def test_q_construct_not_gated_again(self):
        # R20c: a packet that already passed APRS-IS (q construct + IGate call in the path) stays off IS
        for n, path in enumerate((['MD1DIG*', 'qAR', 'MD7IG'], ['qAO', 'MD7IG'], ['WIDE1-1', 'qAC', 'T2TEST'])):
            with self.subTest(path=path):
                raw = self.rx(path, f'>q{n}')
                self.assertEqual(self.codes(raw, 'igate'), ['ig_internet'])
        self.rx(['WIDE1-1'], '}MD2EEE>APRS,qAR,MD7IG:>inner q')             # also inside a third party packet
        self.assertEqual(self.ais.lines, [])

    def test_q_construct_helpers(self):
        from ax25aprs.aprs_igate import dupe_key, is_q_construct
        for hop in ('qAR', 'qAO', 'qAC', 'qAS', 'qAR*'):
            self.assertTrue(is_q_construct(hop), hop)
        for hop in ('QAR', 'qar', 'qA', 'qA1', 'WIDE1-1', '', None):
            self.assertFalse(is_q_construct(hop), hop)
        self.assertEqual(dupe_key('MD1AAA>APRS,WIDE1-1,MD1DIG*:>x:y'), 'MD1AAA>APRS:>x:y')
        self.assertEqual(dupe_key('MD1AAA>APRS:>x'), 'MD1AAA>APRS:>x')
        self.assertEqual(dupe_key('garbage'), 'garbage')

    def test_same_packet_direct_and_via_digi_gated_once(self):
        # R20c: the dupe key holds no path - direct copy and digipeated copy are one packet
        self.rx(['WIDE1-1', 'WIDE2-1'], '>once')
        raw = self.rx(['MD1DIG*', 'WIDE2-1'], '>once')
        self.assertEqual(len(self.ais.lines), 1)
        self.assertEqual(self.codes(raw, 'igate'), ['ig_dupe'])

    def test_dupe_still_blocked(self):
        self.rx(['WIDE1-1'], '>same')
        self.rx(['WIDE1-1'], '>same')
        self.assertEqual(len(self.ais.lines), 1)


class TestIGateOffReason(_Base):
    DIGI = dict(digi_ports=[])
    IGATE = dict(igate_rf_to_is=False)

    def test_off(self):
        raw = self.rx(['MD1DIG*'])
        self.assertEqual(self.codes(raw, 'igate'), ['ig_is_off'])


if __name__ == '__main__':
    unittest.main()
