"""APRS telemetry, receive only (PRIO 37 T1, SKIZZE_APRS_TELEMETRIE): T# reports from RF and APRS-IS,
PARM/UNIT/EQNS/BITS definitions, conversion, store limits. Never digipeated or gated (user decision Q3).
Examples after APRS 1.0.1 ch. 13 with invented calls MD<n>xxx."""
import unittest

import aprslib

from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import parse_aprs_with_fallback
from ax25aprs.aprs_mon_filter import pack_type
from ax25aprs.aprs_telemetry import (MAX_REPORTS_DEFAULT, MAX_STATIONS_DEFAULT, TelemetryStore, apply_definition,
                                     new_definition, parse_base91, parse_report, telem_limits, update_definition)

REPORT = 'T#005,199,000,255,073,123,01101001'
DEFS = (':MD1TEL-11:PARM.Battery,Btemp,ATemp,Pres,Alt,Camra,Chut,Sun,10m,ATV',
        ':MD1TEL-11:UNIT.v/100,deg.F,deg.F,Mbar,Kft,Click,OPEN,on,on,hi',
        ':MD1TEL-11:EQNS.0,5.2,0,0,.53,-32,3,4.39,49,-32,3,18,1,2,3',
        ':MD1TEL-11:BITS.10110000,Wetterballon 3')


def parsed(info, from_call='MD2OPS'):
    return aprslib.parse(f'{from_call}>APRS:{info}')


class TestParse(unittest.TestCase):

    def test_spec_examples(self):
        self.assertEqual(parse_report(REPORT), {'seq': '005', 'analog': [199.0, 0.0, 255.0, 73.0, 123.0],
                                                'bits': '01101001', 'comment': ''})
        for body in ('T#MIC199,000,255,073,123,01101001', 'T#MIC,199,000,255,073,123,01101001'):
            with self.subTest(body=body):
                report = parse_report(body)
                self.assertEqual((report['seq'], report['analog'][0], report['bits']), ('MIC', 199.0, '01101001'))

    def test_short_decimal_comment_and_junk(self):
        self.assertEqual(parse_report('T#12,1.5,2')['analog'], [1.5, 2.0, None, None, None])
        report = parse_report('T#001,1,2,3,4,5,1100 Akku ok')
        self.assertEqual((report['bits'], report['comment']), ('1100', 'Akku ok'))
        self.assertEqual(parse_report('T#001,x,2,nan,4,5,')['analog'], [None, 2.0, None, 4.0, 5.0])
        for body in ('', 'T#', 'T#005', 'T#005,,,,,', 'X#005,1,2', '!5130.00N', None):
            with self.subTest(body=body):
                self.assertIsNone(parse_report(body))

    def test_rf_frame_now_parsed(self):
        # B1: aprslib does not know 'T#' - the PoPT fallback takes it, receive/display only
        pack = parse_aprs_with_fallback(f'MD1TEL>APRS,WIDE2-1:{REPORT}')
        self.assertEqual(pack['format'], 'telemetry')
        self.assertTrue(pack['popt_fallback'])
        self.assertEqual(pack_type(pack), 'telem')



class TestBase91(unittest.TestCase):
    """ T3: |ss11223344556677| in the comment of a position (APRS 1.1) """

    def test_values_only_as_sent(self):
        report = parse_base91('!5130.00N/00730.00E>Test|ss11|')
        self.assertEqual((report['seq'], report['analog'], report['bits']),
                         ('7544', [1472.0, None, None, None, None], ''))     # aprslib: [1472, 0, 0, 0, 0]
        report = parse_base91('|!!!"!#!$!%!&!"|x')
        self.assertEqual(report['analog'], [1.0, 2.0, 3.0, 4.0, 5.0])
        self.assertEqual(report['bits'], '10000000')                         # bit 1 = least significant
        self.assertEqual(parse_base91('|{{{{|')['seq'], str(90 * 91 + 90))

    def test_not_telemetry(self):
        for text in ('', None, 'Test', '|ss|', '|ss1|', '|ss11223344556677!!|', '|s s1|'):
            with self.subTest(text=text):
                self.assertIsNone(parse_base91(text))

    def test_received_with_a_position(self):
        store = CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[0]))
        with aprs_cfg_patch(store):
            main, _ = make_aprs_main(FakeHandler())
            main._ais = FakeIS()
            main.aprs_ax25frame_rx(0, ax25_conf('MD4POS', 'APRS', ['WIDE2-1'], '!5130.00N/00730.00E>Hallo|ss11|'))
            self.assertEqual([(s['call'], s['seq']) for s in main.telemetry.stations()], [('MD4POS', '7544')])
            self.assertEqual(main.telemetry.reports('MD4POS')[0]['analog'][:2], [1472.0, None])


class TestDefinitions(unittest.TestCase):

    def defn(self):
        out = None
        for info in DEFS:
            out = update_definition(out, parsed(info), now=1.0)
        return out

    def test_spec_conversion(self):
        values = apply_definition(self.defn(), parse_report(REPORT))
        name, value, unit, raw = values['analog'][0]
        self.assertEqual((name, unit, raw), ('Battery', 'v/100', 199.0))
        self.assertAlmostEqual(value, 1034.8)                  # spec: 10.348 volts in hundredths
        self.assertAlmostEqual(values['analog'][1][1], 0.53 * 0 - 32)
        self.assertEqual(values['bits'][0], ('Camra', '0', False, 'Click'))  # sense 1, bit 0: not active
        self.assertEqual(values['bits'][1], ('Chut', '1', False, 'OPEN'))   # sense 0, bit 1: not active
        self.assertEqual(values['bits'][2][2], True)                        # sense 1, bit 1
        self.assertEqual(self.defn()['title'], 'Wetterballon 3')

    def test_without_definition_raw_values_and_names(self):
        values = apply_definition(None, parse_report('T#1,10,20'))
        self.assertEqual(values['analog'][0], ('A1', 10.0, '', 10.0))
        self.assertEqual(values['analog'][4], ('A5', None, '', None))
        self.assertEqual(values['bits'][7], ('B8', '', False, ''))

    def test_partial_lists_and_bad_coefficients(self):
        defn = update_definition(None, {'tEQNS': [[0, 2, 1], ['x', 1, 0], [1, 2]]})
        self.assertEqual(defn['eqns'][0], [0.0, 2.0, 1.0])
        self.assertEqual(defn['eqns'][1], [0.0, 1.0, 0.0])     # unreadable: stays the identity
        self.assertEqual(defn['eqns'][2], [0.0, 1.0, 0.0])     # incomplete as well
        defn = update_definition(defn, parsed(':MD1TEL   :PARM.Spannung'))
        self.assertEqual(defn['names'][:2], ['Spannung', ''])
        self.assertEqual(defn['eqns'][0], [0.0, 2.0, 1.0])     # other parts kept
        self.assertEqual(new_definition()['bit_sense'], '11111111')


class TestStore(unittest.TestCase):

    def test_limits(self):
        self.assertEqual(telem_limits({}), (MAX_REPORTS_DEFAULT, MAX_STATIONS_DEFAULT))
        self.assertEqual(telem_limits({'aprs_telem_max_reports': 0, 'aprs_telem_max_stations': 'x'}),
                         (1, MAX_STATIONS_DEFAULT))
        store = TelemetryStore(limits=(3, 2), clock=lambda: 5.0)
        for n in range(5):
            store.add_report('MD1AAA', parse_report(f'T#{n},{n}'))
        self.assertEqual([r['seq'] for r in store.reports('md1aaa')], ['2', '3', '4'])
        store.add_report('MD2BBB', parse_report('T#1,1'))
        store.add_report('MD3CCC', parse_report('T#1,1'))
        self.assertEqual([s['call'] for s in store.stations()], ['MD3CCC', 'MD2BBB'])   # oldest heard left
        store.set_limits((1, 1))
        self.assertEqual([(s['call'], s['count']) for s in store.stations()], [('MD3CCC', 1)])

    def test_reports_are_copies_and_since(self):
        times = iter([10.0, 20.0])
        store = TelemetryStore(limits=(10, 10), clock=lambda: next(times))
        store.add_report('MD1AAA', parse_report('T#1,1'))
        store.add_report('MD1AAA', parse_report('T#2,2'))
        self.assertEqual([r['seq'] for r in store.reports('MD1AAA', since=15.0)], ['2'])
        store.reports('MD1AAA')[0]['analog'][0] = 99
        self.assertEqual(store.reports('MD1AAA')[0]['analog'][0], 1.0)

    def test_definitions_roundtrip(self):
        store = TelemetryStore(limits=(10, 10), clock=lambda: 7.0)
        self.assertTrue(store.add_definition('MD1TEL-11', parsed(DEFS[0])))
        self.assertFalse(store.add_definition('MD1TEL-11', parsed(DEFS[0])))
        snap = store.defs_snapshot()
        other = TelemetryStore(limits=(10, 10))
        other.load_defs(dict(snap, MD9BAD='x', MD8BAD={'eqns': 'zz'}))
        self.assertEqual(other.definition('MD1TEL-11')['names'][0], 'Battery')
        self.assertEqual(other.definition('MD8BAD')['eqns'][0], [0.0, 1.0, 0.0])
        other.load_defs(None)




class TestLimitSettings(unittest.TestCase):
    """ T4: limits in the APRS settings (tab Monitor) """

    def test_limits_from_text(self):
        from ax25aprs.aprs_telemetry import limits_from_text
        self.assertEqual(limits_from_text('800', ' 50 '),
                         ({'aprs_telem_max_reports': 800, 'aprs_telem_max_stations': 50}, []))
        values, bad = limits_from_text('1', '99999')                         # clamped to the range
        self.assertEqual(values, {'aprs_telem_max_reports': 10, 'aprs_telem_max_stations': 2000})
        self.assertEqual(bad, ['aprs_telem_max_reports', 'aprs_telem_max_stations'])
        values, bad = limits_from_text('abc', None)                          # not a number: default
        self.assertEqual(values, {'aprs_telem_max_reports': MAX_REPORTS_DEFAULT,
                                  'aprs_telem_max_stations': MAX_STATIONS_DEFAULT})
        self.assertEqual(len(bad), 2)

    def test_tab_applies_limits_without_reinit(self):
        import tkinter as tk
        from types import SimpleNamespace
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Monitor import APRSmonitorSettings
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        store = TelemetryStore(limits=(500, 300))
        for i in range(30):
            store.add_report('MD1TEL', parse_report(f'T#{i:03d},1,2,3,4,5,00000000'), '0', 'RF', rx_time=1000 + i)
        cfg = {}
        win = SimpleNamespace(get_aprs_cfg=lambda: cfg,
                              popt_main_gui=SimpleNamespace(get_AIS_mainGUI=lambda: SimpleNamespace(telemetry=store)))
        tab = APRSmonitorSettings(root, win)
        self.assertEqual((tab.reports_var.get(), tab.stations_var.get()), ('500', '300'))
        self.assertFalse(tab.save_config())                                 # unchanged: nothing to do
        self.assertEqual(cfg, {})
        tab.reports_var.set('3')                                            # below the range: 10
        self.assertFalse(tab.save_config())                                 # never asks for a reinit (beacons)
        self.assertEqual(cfg, {'aprs_telem_max_reports': 10, 'aprs_telem_max_stations': 300})
        self.assertEqual(tab.reports_var.get(), '10')
        self.assertEqual([r['seq'] for r in store.reports('MD1TEL')][-1], '029')
        self.assertEqual(len(store.reports('MD1TEL')), 10)                  # oldest went first


class TestMonitorModel(unittest.TestCase):
    """ PRIO 37 T2: the Tk-free model of the monitor tab """

    def setUp(self):
        from gui.aprs.guiAPRS_Monitor import telem_model
        self.m = telem_model
        defn = None
        for info in DEFS:
            defn = update_definition(defn, parsed(info), now=1.0)
        self.defn = defn
        self.reports = [dict(parse_report('T#1,199,0,,,,01'), time=100.0), dict(parse_report('T#2,,0'), time=200.0),
                        dict(parse_report('T#3,100,0,,,,10'), time=300.0)]

    def test_series_gaps_and_since(self):
        series = self.m.channel_series(self.reports, self.defn)
        self.assertEqual([s[1] for s in series], ['Battery', 'Btemp'])
        self.assertEqual(series[0][4][1], None)                       # missing value: a gap
        self.assertAlmostEqual(series[0][4][2], 520.0)
        self.assertEqual(len(self.m.channel_series(self.reports, self.defn, since=250.0)[0][3]), 1)
        self.assertEqual(self.m.channel_series([], self.defn), [])

    def test_lines_lamps_rows(self):
        self.assertEqual(self.m.latest_lines(self.reports, self.defn)[0], 'Battery 520 v/100')
        self.assertEqual(self.m.bit_lamps(self.reports, self.defn), [('Camra', True, 'Click'), ('Chut', True, 'OPEN')])
        self.assertEqual(self.m.bit_history(self.reports, self.defn, 0), '○·●')
        self.assertEqual(self.m.fmt_value(None), '–')
        self.assertEqual(self.m.fmt_value(-0.0001), '0')
        stations = [{'call': 'MD1TEL-11', 'title': '', 'seq': '3', 'time': 300.0, 'count': 3, 'port_id': '0',
                     'source': 'RF', 'defined': False}]
        (iid, values, tags), = self.m.station_rows(stations, lambda c: self.reports, lambda k: k)
        self.assertEqual((iid, values[1], values[4], tags), ('MD1TEL-11', 'aprs_tel_no_def', '2+2', ('off',)))
        self.assertEqual(self.m.period_seconds('x'), 3600.0)

    def test_detail_rows(self):
        tr = lambda k: k                                              # noqa: E731
        rows = dict(self.m.detail_rows({'format': 'telemetry', 'from': 'MD1TEL-11', 'telemetry_raw': REPORT},
                                       lambda c: self.defn, tr))
        self.assertEqual(rows['Battery'], '1034.8 v/100   (aprs_tel_raw 199)')
        self.assertIn('○ Camra', rows['aprs_tel_bits'])
        rows = dict(self.m.detail_rows({'format': 'telemetry', 'from': 'X', 'telemetry_raw': 'T#1,5'},
                                       lambda c: None, tr))
        self.assertEqual(rows['A1'], '5')
        rows = self.m.detail_rows(dict(parsed(DEFS[0]), format='telemetry-message'), lambda c: None, tr)
        self.assertEqual(rows, [('aprs_tel_def_for', 'MD1TEL-11  (PARM)')])
        self.assertEqual(self.m.detail_rows({'format': 'uncompressed'}, lambda c: None, tr), [])
        pos = aprslib.parse('MD4POS>APRS:!5130.00N/00730.00E>Hallo|ss11|')
        self.assertEqual(dict(self.m.detail_rows(pos, lambda c: None, tr))['A1'], '1472')


    def test_raw_line(self):
        self.assertEqual(self.m.raw_line(parse_report('T#005,199,000,255,073,123,01101001')),
                         'T#005,199,0,255,73,123,01101001')
        self.assertEqual(self.m.raw_line(parse_report('T#1,5')), 'T#1,5,,,,')
        self.assertEqual(self.m.raw_line(parse_base91('|ss11|')), 'T#7544,1472,,,,')
        self.assertEqual(self.m.raw_line(None), '')

class TestReceive(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[0]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.ais = FakeIS()
        self.main._ais = self.ais
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def test_rf_report_stored_not_digipeated_not_gated(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1TEL', 'APRS', ['WIDE1-1', 'WIDE2-1'], REPORT))
        self.assertEqual(self.port.sent + self.port.refused, [])
        self.assertEqual(self.ais.lines, [])
        self.assertEqual([(s['call'], s['source'], s['port_id']) for s in self.main.telemetry.stations()],
                         [('MD1TEL', 'RF', '0')])
        self.assertEqual(self.main.mon_stats.parse_errors(), [])          # B1: no longer a parser error

    def test_is_report(self):
        from ax25aprs import aprs_is_override
        self.main.callback(aprs_is_override.parse(f'MD2TEL>APRS,TCPIP*,qAC,T2TEST:{REPORT}'))
        self.assertEqual([(s['call'], s['source']) for s in self.main.telemetry.stations()], [('MD2TEL', 'IS')])

    def test_definitions_kept_and_saved(self):
        from ax25aprs.aprs_runtime import get_runtime
        for info in DEFS:
            self.main.aprs_ax25frame_rx(0, ax25_conf('MD1TEL', 'APRS', ['WIDE1-1'], info))
        self.assertEqual(self.main.telemetry.definition('MD1TEL-11')['title'], 'Wetterballon 3')
        self.assertEqual(self.main.get_aprs_msg_pool()['message'], [])      # not a chat message
        self.main._save_telem_runtime()
        self.assertEqual(get_runtime('aprs_telem_defs')['MD1TEL-11']['names'][0], 'Battery')


if __name__ == '__main__':
    unittest.main()
