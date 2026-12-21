"""PRIO 23 G5: APRS monitor analysis - counters in the core (APRSmonStats), hooks in the RX path (count only,
behaviour unchanged), text model and analysis tab, KPI of the statistics provider 'aprs'."""
import gc
import threading
import tkinter as tk
import unittest
from unittest import mock
from types import SimpleNamespace

from ax25aprs.aprs_dec import parse_aprs_fm_ax25frame
from ax25aprs.aprs_mon_stats import PARSE_ERRORS_KEPT, APRSmonStats, is_aprs_candidate
from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from gui.aprs.guiAPRS_Monitor import stats_model

T0 = 1_800_000_000.0
POS = '!5130.00N/00730.00E-test'


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def pack(frm='MD1AAA', path=(), info=POS, port='0', fmt='uncompressed', **extra):
    out = {'from': frm, 'to': 'APRS', 'path': list(path), 'raw': f"{frm}>APRS{''.join(',' + p for p in path)}:{info}",
           'port_id': port, 'format': fmt, 'latitude': 51.5}
    out.update(extra)
    return out


class TestCounters(unittest.TestCase):

    def setUp(self):
        self.clock = Clock()
        self.st = APRSmonStats(clock=self.clock)

    def test_rf_is_types(self):
        self.st.add_packet(pack())
        self.st.add_packet(pack('MD2BBB', info='>status', fmt='status', latitude=None))
        self.st.add_packet(pack('MD5ZZZ', port='I-NET'))
        snap = self.st.snapshot('10m')
        self.assertEqual((snap['total'], snap['rf'], snap['is']), (3, 2, 1))
        self.assertEqual(snap['types'], {'pos': 2, 'status': 1})
        self.assertEqual(snap['series_rf'][-1], 2)
        self.assertEqual(snap['series_is'][-1], 1)
        self.assertEqual(len(snap['series_rf']), 10)

    def test_loudest_and_digis_rf_only(self):
        for _ in range(3):
            self.clock.t += 40                                     # no dupes
            self.st.add_packet(pack('MD3ABC', ['MD1DIG*', 'WIDE2-1*', 'MD4DIG', 'WIDE2-1']))
        self.st.add_packet(pack('MD2BBB', ['WIDE1-1']))
        self.st.add_packet(pack('MD9ISX', ['TCPIP*', 'qAC', 'T2TEST'], port='I-NET'))
        snap = self.st.snapshot('10m')
        self.assertEqual(snap['stations'][0], ('MD3ABC', 3))
        self.assertNotIn('MD9ISX', dict(snap['stations']))
        # only digis up to the last '*', no aliases (WIDE...), nothing from APRS-IS
        self.assertEqual(snap['digis'], [('MD1DIG', 3)])

    def test_dupes_30s(self):
        self.st.add_packet(pack())
        self.clock.t += 10
        self.st.add_packet(pack(path=['MD1DIG*']))                # same sender + info: dupe
        self.clock.t += 31
        self.st.add_packet(pack())                                 # 31 s after the last one: no dupe
        self.st.add_packet(pack('MD2BBB'))                         # other sender: no dupe
        self.assertEqual(self.st.snapshot('10m')['dupes'], 1)

    def test_windows(self):
        self.st.add_packet(pack())
        self.clock.t += 11 * 60
        self.st.add_packet(pack('MD2BBB'))
        self.assertEqual(self.st.snapshot('10m')['total'], 1)
        self.assertEqual(self.st.snapshot('1h')['total'], 2)
        self.clock.t += 2 * 3600
        self.assertEqual(self.st.snapshot('1h')['total'], 0)
        snap = self.st.snapshot('start')
        self.assertEqual(snap['total'], 2)
        self.assertLess(snap['per_min'], 1)
        self.assertEqual(self.st.snapshot('nonsense')['window'], '10m')

    def test_minutes_bounded(self):
        for _ in range(200):
            self.clock.t += 60
            self.st.add_packet(pack(info=f'>{self.clock.t}'))
        self.assertLessEqual(len(self.st._minutes), 60)
        self.assertEqual(self.st.snapshot('start')['total'], 200)

    def test_decisions(self):
        for code in ('digi_ok', 'digi_no_alias', 'digi_no_alias'):
            self.st.add_decision('digi', code)
        self.st.add_decision('igate', 'ig_is_ok')
        snap = self.st.snapshot('10m')
        self.assertEqual(snap['digi'], {'digi_ok': 1, 'digi_no_alias': 2})
        self.assertEqual(snap['igate'], {'ig_is_ok': 1})

    def test_hourly_ring(self):
        # R36 (DEV-Statistik, provider aprs_traffic): the same figures per clock hour, names are the contract
        self.st.add_packet(pack('MD3ABC', ['MD1DIG*', 'WIDE2-1']))
        self.clock.t += 10
        self.st.add_packet(pack('MD3ABC', ['MD4DIG*']))                       # dupe
        self.st.add_packet(pack('MD9ISX', ['TCPIP*', 'qAC', 'T2TEST'], port='I-NET'))
        self.st.add_decision('digi', 'digi_ok')
        (_hour, counts), = self.st.hourly.hours()
        self.assertEqual(counts, {'rx_rf': 2, 'rx_is': 1, 'type:pos': 3, 'dupes': 1, 'st:MD3ABC': 2,
                                  'dg:MD1DIG': 1, 'dg:MD4DIG': 1, 'dec:digi_ok': 1})
        self.clock.t += 3600
        self.st.add_packet(pack('MD2BBB'))
        self.assertEqual([c.get('rx_rf') for _h, c in self.st.hourly.hours()], [2, 1])

    def test_hourly_error_logged_not_raised(self):
        self.st.hourly.add = mock.Mock(side_effect=RuntimeError('ring'))
        from cfg.log_helpers import _THROTTLE
        _THROTTLE.reset(('aprs_mon_stats', 'add_packet'))
        with self.assertLogs('PoPT', level='ERROR'):
            self.st.add_packet(pack())
        self.assertEqual(self.st.snapshot('10m')['rf'], 1)                    # the monitor still counted

    def test_parse_errors_bounded_and_filtered(self):
        for n in range(PARSE_ERRORS_KEPT + 20):
            self.st.add_parse_error(f'MD1AAA>APRS:!bad{n}', 'ParseError: x', '0', pid_hex='0xf0')
        self.st.add_parse_error('MD1AAA>ID:hello this is a text beacon', 'UnknownFormat', '0')
        self.st.add_parse_error('MD1AAA>NODES:!binary', 'UnicodeDecodeError', '0', pid_hex='0xcf')
        errors = self.st.parse_errors()
        self.assertEqual(len(errors), PARSE_ERRORS_KEPT)
        self.assertEqual(errors[-1]['raw'], f'MD1AAA>APRS:!bad{PARSE_ERRORS_KEPT + 19}')
        self.assertEqual(self.st.snapshot('start')['parse_errors'], PARSE_ERRORS_KEPT + 20)

    def test_candidate(self):
        self.assertTrue(is_aprs_candidate('A>B:!x'))
        self.assertTrue(is_aprs_candidate("A>B:`mic-e", '0xf0'))
        self.assertFalse(is_aprs_candidate('A>B:hello'))
        self.assertFalse(is_aprs_candidate('A>B:!x', '0xcf'))
        self.assertFalse(is_aprs_candidate('A>B:'))

    def test_never_raises(self):
        self.st.add_packet(None)
        self.st.add_packet({'path': 5, 'raw': object()})
        self.st.add_decision(None, None)
        self.st.add_parse_error(None, None)
        self.assertIsInstance(self.st.snapshot(), dict)

    def test_threads(self):
        st = APRSmonStats()

        def work(n):
            for i in range(500):
                st.add_packet(pack(f'MD{n}AA', info=f'>{i}'))
                st.add_decision('digi', 'digi_ok')
                st.snapshot('10m')
        threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        snap = st.snapshot('start')
        self.assertEqual((snap['total'], snap['digi']['digi_ok']), (2000, 2000))


class TestParserHook(unittest.TestCase):

    def test_return_value_unchanged_and_told(self):
        seen = []
        bad = ax25_conf('MD1AAA', 'APRS', [], '!5130.00X/00730.00E-')
        self.assertEqual(parse_aprs_fm_ax25frame(bad), {})
        self.assertEqual(parse_aprs_fm_ax25frame(bad, on_error=lambda raw, err: seen.append((raw, err))), {})
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0][0].startswith('MD1AAA>APRS:!'))
        self.assertTrue(seen[0][1])
        good = ax25_conf('MD1AAA', 'APRS', [], POS)
        self.assertEqual(parse_aprs_fm_ax25frame(good, on_error=lambda *a: seen.append(a))['from'], 'MD1AAA')
        self.assertEqual(len(seen), 1)

    def test_undecodable_payload(self):
        seen = []
        conf = ax25_conf('MD1AAA', 'APRS', [], b'!\xff\xfe')
        self.assertEqual(parse_aprs_fm_ax25frame(conf, on_error=lambda raw, err: seen.append(err)), {})
        self.assertIn('UnicodeDecodeError', seen[0])

    def test_broken_callback_ignored(self):
        def boom(*_a):
            raise RuntimeError('x')
        self.assertEqual(parse_aprs_fm_ax25frame(ax25_conf('MD1AAA', 'APRS', [], '!bad'), on_error=boom), {})


class TestStationHooks(unittest.TestCase):

    def setUp(self):
        self._p = aprs_cfg_patch(CfgStore(digi=digi_cfg(digi_ports=[0]), igate=igate_cfg(igate_ports=[0])))
        self._p.__enter__()
        self.handler = FakeHandler()
        self.main, _ = make_aprs_main(self.handler)
        self.main._ais = FakeIS()

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def test_counts_rx_and_decisions(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], POS))
        snap = self.main.mon_stats.snapshot('10m')
        self.assertEqual((snap['rf'], snap['types']), (1, {'pos': 1}))
        self.assertEqual(snap['digi'].get('digi_ok'), 1)
        self.assertEqual(snap['igate'].get('ig_is_ok'), 1)
        # behaviour unchanged: digipeated once, gated once
        self.assertEqual(len(self.handler.ports[0].sent), 1)
        self.assertEqual(len(self.main._ais.lines), 1)

    def test_parse_error_kept_nothing_else_happens(self):
        self.main.aprs_ax25frame_rx(0, ax25_conf('MD1AAA', 'APDR16', ['WIDE1-1'], '!5130.00X/00730.00E-'))
        self.assertEqual(len(self.main.ais_rx_buff), 0)
        self.assertEqual(self.handler.ports[0].sent, [])
        self.assertEqual(self.main._ais.lines, [])
        errors = self.main.mon_stats.parse_errors()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]['port_id'], '0')
        self.assertEqual(self.main.mon_stats.snapshot('10m')['total'], 0)

    def test_is_counted(self):
        import aprslib
        self.main.callback(aprslib.parse('MD5ZZZ>APRS,TCPIP*,qAC,T2TEST:' + POS))
        self.assertEqual(self.main.mon_stats.snapshot('10m')['is'], 1)



class TestCounterErrorsLogged(unittest.TestCase):
    """ AP-10 B11 (DEV-Cleanup): an error in a counter is logged once per minute with the reason (no silent
    pass), nothing is raised into the RX / decision path, and counting goes on afterwards """

    def setUp(self):
        from cfg.log_helpers import _THROTTLE
        for name in ('add_packet', 'add_decision', 'add_parse_error'):
            _THROTTLE.reset(('aprs_mon_stats', name))

    def test_decision_error_logged_once_then_counting_goes_on(self):
        clock = Clock()
        stats = APRSmonStats(clock=clock)

        class BadCode:
            def __str__(self):
                raise TypeError('bad code')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            stats.add_decision('digi', BadCode())
            stats.add_decision('digi', BadCode())                   # throttled: no second line
        self.assertEqual(len(logs.records), 1)
        self.assertIn('add_decision failed', logs.output[0])
        self.assertIn('bad code', logs.output[0])
        stats.add_decision('digi', 'digi_ok')
        self.assertEqual(stats.snapshot('start')['digi'].get('digi_ok'), 1)

    def test_clock_error_in_parse_error_and_packet(self):
        def broken():
            raise RuntimeError('clock')
        stats = APRSmonStats(clock=Clock())
        stats._clock = broken                                      # the clock fails later
        with self.assertLogs('PoPT', level='ERROR') as logs:
            stats.add_parse_error('MD1AAA>APRS:!xx', 'bad', '0')
            stats.add_packet(pack())
        self.assertEqual(len(logs.records), 2)
        self.assertTrue(all('clock' in line for line in logs.output))


class TestModel(unittest.TestCase):

    def test_sparkline(self):
        self.assertEqual(stats_model.sparkline([]), '')
        self.assertEqual(stats_model.sparkline([0, 0]), '▁▁')
        line = stats_model.sparkline([0, 1, 8])
        self.assertEqual((line[0], line[-1]), (' ', '█'))

    def test_fmt_int(self):
        self.assertEqual(stats_model.fmt_int(1284), '1 284')
        self.assertEqual(stats_model.fmt_int(None), '0')

    def test_type_shares(self):
        shares = stats_model.type_shares({'wx': 1, 'pos': 3, 'x': 0})
        self.assertEqual([(t, n) for t, n, _ in shares], [('pos', 3), ('wx', 1)])
        self.assertAlmostEqual(shares[0][2], 75.0)

    def test_decision_split(self):
        counts = {'ig_is_ok': 5, 'ig_dupe': 2, 'ig_nogate': 3, 'ig_rf_ok': 9, 'digi_ok': 1}
        sent, not_sent, reasons = stats_model.decision_split(counts, stats_model.IGATE_RF_TO_IS)
        self.assertEqual((sent, not_sent, reasons), (5, 5, [('ig_nogate', 3), ('ig_dupe', 2)]))
        self.assertEqual(stats_model.decision_split(counts, stats_model.IGATE_IS_TO_RF)[:2], (9, 0))

    def test_lines(self):
        st = APRSmonStats(clock=Clock())
        st.add_packet(pack('MD3ABC', ['MD1DIG*']))
        st.add_decision('digi', 'digi_no_alias')
        lines = stats_model.analysis_lines(st.snapshot('10m'), lambda k: k)
        text = '\n'.join(''.join(t for t, _ in line) for line in lines)
        for want in ('aprs_ana_packets', 'MD3ABC 1', 'MD1DIG 1', 'aprs_mon_t_pos', 'aprs_dec_digi_no_alias'):
            self.assertIn(want, text)
        self.assertEqual(stats_model.analysis_lines(None, lambda k: k), [[('aprs_ana_no_data', 'dim')]])

    def test_error_rows(self):
        rows = stats_model.error_rows([{'time': 1, 'raw': 'a'}, {'time': 2, 'raw': 'b', 'port_id': 0}], str)
        self.assertEqual([r[3] for r in rows], ['b', 'a'])


class TestProviderKpi(unittest.TestCase):

    def test_kpi_from_monitor(self):
        from ax25aprs.aprs_stat_provider import APRSStatProvider
        st = APRSmonStats()
        st.add_packet(pack())
        prov = APRSStatProvider(get_db=lambda: None, get_mon_stats=lambda: st)
        kpis = {k.id: k for k in prov.kpis(T0 - 3600, T0)}
        self.assertEqual(kpis['rx_10m'].value, 1.0)
        self.assertEqual(kpis['rx_10m'].unit, 'count')
        self.assertLessEqual(len(kpis['rx_10m'].cli_label), 12)
        self.assertEqual(len(kpis['rx_10m'].trend), 10)
        self.assertNotIn('rx_10m', {k.id for k in APRSStatProvider(get_db=lambda: None).kpis(T0 - 3600, T0)})

    def test_make_finds_monitor(self):
        from ax25aprs import aprs_stat_provider
        st = APRSmonStats()
        core = SimpleNamespace(get_database=lambda: None, get_aprs_ais=lambda: SimpleNamespace(mon_stats=st))
        prov = aprs_stat_provider.make(core)
        self.assertIn('rx_10m', {k.id for k in prov.kpis(T0 - 3600, T0)})


class TestTab(unittest.TestCase):

    def setUp(self):
        from gui.aprs.guiAPRS_Monitor.mon_stats_tab import MonStatsFrame
        self.root = tk.Tk()
        self.root.withdraw()
        self.stats = APRSmonStats()
        self.stats.add_packet(pack('MD3ABC', ['MD1DIG*']))
        self.stats.add_parse_error('MD1AAA>APRS:!bad', 'ParseError: bad', '0')
        self.frame = MonStatsFrame(self.root, get_stats=lambda: self.stats)
        self.frame.pack()

    def tearDown(self):
        self.root.destroy()
        self.root = self.frame = self.stats = None
        gc.collect()

    def text(self):
        return self.frame.text.get('1.0', 'end')

    def test_refresh_and_window(self):
        self.assertIn('MD3ABC', self.text())
        self.stats.add_packet(pack('MD7NEW'))
        self.frame.window_var.set('start')
        self.frame.refresh()
        self.assertIn('MD7NEW', self.text())

    def test_errors_toggle_and_copy(self):
        self.assertEqual(self.frame.err_tree.get_children(), ())
        self.frame.toggle_errors()
        rows = self.frame.err_tree.get_children()
        self.assertEqual(len(rows), 1)
        self.frame.err_tree.selection_set(rows[0])
        self.frame._error_selected()
        self.assertEqual(self.frame.raw_var.get(), 'MD1AAA>APRS:!bad')
        self.frame.copy_raw()
        self.assertEqual(self.root.clipboard_get(), 'MD1AAA>APRS:!bad')
        self.stats.add_parse_error('MD2BBB>APRS:!bad2', 'ParseError', '1')
        self.frame.refresh()
        self.assertEqual(len(self.frame.err_tree.get_children()), 2)
        self.assertEqual(self.frame.raw_var.get(), 'MD1AAA>APRS:!bad')        # selection kept
        self.frame.toggle_errors()
        self.assertNotIn(str(self.frame._err_f), self.frame._pw.panes())

    def test_no_core(self):
        from gui.aprs.guiAPRS_Monitor.mon_stats_tab import MonStatsFrame
        frame = MonStatsFrame(self.root, get_stats=lambda: None)
        self.assertTrue(frame.text.get('1.0', 'end').strip())


if __name__ == '__main__':
    unittest.main()
