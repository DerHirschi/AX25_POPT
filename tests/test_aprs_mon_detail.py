"""APRS monitor detail view (PRIO 23 G4): Tk-free model (RAW split, hops, seen count, fields, decision
lines). Invented calls only."""
import unittest
from datetime import datetime, timedelta

from gui.aprs.guiAPRS_Monitor import detail_model as dm

T0 = datetime(2026, 12, 20, 19, 42, 11)


def tr(key):
    return {'aprs_det_hops': '{n} hops', 'aprs_det_seen_fmt': '{n}x {s}s {rf}rf {is_}is'}.get(key, key)


def pk(port='1', minutes=0, seconds=0, raw='MD3ABC>APDR16,MD1DIG*,WIDE2-1:!5130.00N/00730.00E>Test', **kw):
    out = {'from': 'MD3ABC', 'to': 'APDR16', 'port_id': port, 'format': 'uncompressed', 'raw': raw,
           'path': ['MD1DIG*', 'WIDE2-1'], 'rx_time': T0 + timedelta(minutes=minutes, seconds=seconds),
           'latitude': 51.5, 'longitude': 7.5, 'locator': 'JO31AA', 'distance': 4.2, 'comment': 'Test',
           'symbol_table': '/', 'symbol': '>'}
    out.update(kw)
    return out


class TestDetailModel(unittest.TestCase):

    def test_split_raw(self):
        self.assertEqual(dm.split_raw('MD3ABC>APDR16,MD1DIG*,WIDE2-1:!x:y'),
                         ('MD3ABC>APDR16', ['MD1DIG*', 'WIDE2-1'], '!x:y'))
        self.assertEqual(dm.split_raw('MD3ABC>APRS:>hi'), ('MD3ABC>APRS', [], '>hi'))
        self.assertEqual(dm.split_raw('garbage'), ('garbage', [], ''))
        self.assertEqual(dm.split_raw(None), ('', [], ''))

    def test_hops(self):
        hops = dm.path_hops(['MD1DIG', 'MD2DIG*', 'WIDE2-1'])
        self.assertEqual([(h['call'], h['used'], h['kind']) for h in hops],
                         [('MD1DIG', True, 'digi'), ('MD2DIG', True, 'digi'), ('WIDE2-1', False, 'alias')])
        self.assertEqual(dm.hops_used(['MD1DIG', 'MD2DIG*', 'WIDE2-1']), 2)
        hops = dm.path_hops(['WIDE1-1', 'qAR', 'MD5IGT'])
        self.assertEqual([h['kind'] for h in hops], ['alias', 'q', 'igate'])
        self.assertEqual(dm.path_hops(['TCPIP*'])[0]['kind'], 'is')
        self.assertEqual(dm.path_hops(None), [])

    def test_seen_counts_rf_and_is_in_window(self):
        pack = pk()
        buf = [pack, pk(port='I-NET', seconds=3, raw='MD3ABC>APDR16,TCPIP*,qAC,MD5IGT:!5130.00N/00730.00E>Test'),
               pk(seconds=10), pk(minutes=5), pk(raw='MD3ABC>APDR16:other'), {'from': 'MD9XXX'}, None]
        self.assertEqual(dm.seen(pack, buf), {'total': 3, 'rf': 2, 'is': 1})
        self.assertEqual(dm.seen({'from': ''}, buf)['total'], 0)

    def test_newest_packet_and_fields(self):
        buf = [pk(comment='old'), pk(comment='new'), pk(**{'from': 'MD4XYZ'})]
        self.assertEqual(dm.newest_packet_of('MD3ABC', buf)['comment'], 'new')
        self.assertIsNone(dm.newest_packet_of('MD8NONE', buf))
        fields = dict(dm.fields(pk(path=['A', 'B'], comment='x' * 300)))
        self.assertNotIn('raw', fields)
        self.assertEqual(fields['path'], 'A, B')
        self.assertEqual(fields['rx_time'], '2026-12-20 19:42:11')
        self.assertTrue(fields['comment'].endswith('…'))

    def test_rows_with_decisions(self):
        decisions = {'igate': [(T0.timestamp(), 'ig_is_ok', '')],
                     'digi': [(T0.timestamp(), 'digi_wide1_not_direct', '')]}
        rows = dict(dm.detail_rows(pk(), [pk()], decisions, tr))
        self.assertIn('MD1DIG* → WIDE2-1', rows['aprs_mon_c_path'])
        self.assertIn('1 hops', rows['aprs_mon_c_path'])
        self.assertIn('JO31AA', rows['aprs_det_position'])
        self.assertIn('4.2 km', rows['aprs_det_position'])
        self.assertEqual(rows['aprs_det_seen'], '1x 30s 1rf 0is')
        self.assertIn('aprs_dec_ig_is_ok', rows['IGate'])
        self.assertIn('aprs_dec_digi_wide1_not_direct', rows['Digi'])
        lines = dm.decision_lines(decisions, tr)
        self.assertEqual([(p, s) for p, s, _t in lines], [('igate', True), ('digi', False)])
        rows = dict(dm.detail_rows(pk(), [], {}, tr))
        self.assertEqual(rows['aprs_det_own'], 'aprs_det_no_decision')
        self.assertEqual(dm.detail_rows(None, [], {}, tr), [])


if __name__ == '__main__':
    unittest.main()
