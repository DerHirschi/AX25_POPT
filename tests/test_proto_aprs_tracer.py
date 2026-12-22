"""Protocol tests: APRS tracer model (ax25aprs/aprs_tracer_model.py, DEV-APRS T1), hard input.

Echo packets come from RF and APRS-IS; snapshot data and old runtime data come from disk. Calls MD<n>xxx, all
lines synthetic in the real TNC2 format. Skipped before the T1 merge. Findings as expectedFailure (DEV-APRS).
"""
import copy
import math
import unittest

import cli  # noqa: F401  (import order)

try:
    from ax25aprs.aprs_tracer_model import TracerModel, igate_fm_path, path_digis, tracer_stamp
except ImportError:
    TracerModel = None

from tests.proto_helpers import rng, FUZZ_CASES

T0 = 1766370000.0
STATIONS = {'MD2DIG': {'pos': (50.1, 8.1), 'symbol': ('/', '#')}, 'MD2DIG-2': {'pos': (50.2, 8.2), 'symbol': ('/', '#')}}


def echo(ts=T0, path=('MD2DIG', 'WIDE1*'), port='1', **kw):
    pack = {'from': 'MD1TRC', 'comment': f'PoPT-Tracer #JO40#{ts}#', 'path': list(path), 'via': '', 'port_id': port}
    pack.update(kw)
    return pack


def model():
    return TracerModel(clock=lambda: T0 + 30, station=STATIONS.get, home=lambda: (50.0, 8.0))


def readers(m):
    m.runs()
    m.timeline()
    m.ways()
    m.snapshot()


@unittest.skipIf(TracerModel is None, 'no aprs_tracer_model (T1 not merged)')
class TestRealPaths(unittest.TestCase):
    """ path forms seen on air / APRS-IS that the DEV-APRS tests do not use """

    def test_untraced_wide2_counted_down(self):
        self.assertEqual([d['call'] for d in path_digis('MD2DIG*,WIDE2-1')], ['MD2DIG'])

    def test_ssid_digi_and_igate(self):
        self.assertEqual([d['call'] for d in path_digis('MD2DIG-2,WIDE1*,qAR,MD3IG-10')], ['MD2DIG-2'])
        self.assertEqual(igate_fm_path('MD2DIG-2,WIDE1*,qAR,MD3IG-10'), ('qAR', 'MD3IG-10'))

    def test_internet_sourced(self):
        self.assertEqual(path_digis('TCPIP*,qAC,MD5SRV'), [])
        self.assertEqual(igate_fm_path('TCPIP*,qAC,MD5SRV')[0], 'qAC')

    def test_stamp_forms(self):
        self.assertEqual(tracer_stamp('%PoPT-Tracer ##1766370000.123456#'), 1766370000.123456)
        self.assertEqual(tracer_stamp('=5000.00N/00800.00E%PoPT-Tracer #JO40ab#1766370000#'), 1766370000.0)
        for bad in ('PoPT-Tracer #JO40#nan#', 'PoPT-Tracer #JO40#1e9#', 'PoPT-Tracer #JO40#-1766370000#', None, 5):
            self.assertIsNone(tracer_stamp(bad), bad)

    def test_echo_over_untraced_and_internet(self):
        m = model()
        m.sent(T0)
        self.assertIsNotNone(m.echo(echo(path=('MD2DIG*', 'WIDE2-1'))))
        self.assertIsNotNone(m.echo(echo(path=('MD2DIG*', 'WIDE2-1', 'qAR', 'MD3IG-10'), port='I-NET')))
        readers(m)


@unittest.skipIf(TracerModel is None, 'no aprs_tracer_model (T1 not merged)')
class TestHostileData(unittest.TestCase):

    @unittest.expectedFailure   # TESTWACHE 22.12. (TR-1, klein): rtt 'nan' in old data -> ValueError in _count_way
    def test_legacy_rtt_not_finite(self):
        m = model()
        for rtt in ('nan', 'inf', '-inf', '1e308', None, [], -5):
            m.import_legacy({'MD2DIG,WIDE1*': [echo(rtt=rtt)]})
        readers(m)

    @unittest.expectedFailure   # TESTWACHE 22.12. (TR-2, klein): broken snapshot raises in restore or in the readers
    def test_restore_mutated_snapshot(self):
        """ restore() of damaged saved data: False, or True and every reader still works; never an exception """
        base = model()
        base.sent(T0)
        base.add_echo(echo(), rx_ts=T0 + 5)
        base.add_echo(echo(path=('MD2DIG', 'WIDE1*', 'qAR', 'MD3IG'), port='I-NET'), rx_ts=T0 + 7)
        snap = base.snapshot()
        r = rng('tracer-restore')
        odd = (None, 5, 'x', [], {}, ['A'], float('nan'), -1, 10 ** 30, '1e400', [[1]])

        def mut(o):
            if isinstance(o, dict):
                o = dict(o)
                if o and r.random() < .3:
                    o[r.choice(list(o))] = r.choice(odd)
                return {k: mut(v) for k, v in o.items()}
            if isinstance(o, list):
                return [mut(v) for v in o]
            return o

        crashes = []
        for _ in range(FUZZ_CASES * 3):
            data = mut(copy.deepcopy(snap))
            m = model()
            try:
                if m.restore(data):
                    readers(m)
                    m.purge()
                    m.add_echo(echo(path=('MD4DIG', 'WIDE2*')))
            except Exception as ex:       # noqa: BLE001 - the finding
                crashes.append(repr(ex)[:80])
        self.assertEqual(crashes[:3], [], f'{len(crashes)} crashes')

    def test_echo_fields_fuzz(self):
        """ echo packets with odd field types (aprslib gives lists/str, but other front ends feed it too) """
        r = rng('tracer-echo')
        odd = (None, 'MD2DIG,WIDE1*', ['MD2DIG*'], ['qAR', 'MD3IG*'], [], '', 'I-NET', 0, '1')
        for _ in range(FUZZ_CASES * 3):
            m = model()
            m.sent(T0)
            pack = echo(ts=r.choice((T0, T0 + 1, '1766370000.5', T0 - 10 ** 6)))
            for k in ('path', 'via', 'port_id', 'from'):
                if r.random() < .5:
                    pack[k] = r.choice(odd)
            m.add_echo(pack)
            readers(m)
            for run in m.runs():
                self.assertFalse(isinstance(run.get('ts'), float) and math.isnan(run['ts']))


if __name__ == '__main__':
    unittest.main()
