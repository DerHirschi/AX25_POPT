import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 162 S4 (sketch DEV-Direwolf/planung/SKIZZE_P162_GUETE_MH_STATISTIK.md 3): the day values of the Dire Wolf
receive quality kept with the MH entry (MyHeard.rxq days [ordinal, med, min, max, frames, fx25, il2p]) -
(1) port statistics view 'Quality': rx_level_med (median of the station medians weighted by frames, band min..max)
and fx_share per port and day; nothing at hour / minute ('day values only'), no series for a port without values;
(2) the station view: the switch Hours | Days with the median line and its band, only when mh.rxq has day values.
Invented calls (MD<n>xxx).
"""
import os
import time
import tkinter as tk
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

from core.statistics import port_provider as pp
from core.statistics.types import Query
from gui.UserDB import peer_rx_view as rxv
from tests.display_ok import display_ok

TODAY = date.today().toordinal()


def day(back, med, lo, hi, n, fx=0, il2p=0):
    return [TODAY - back, med, lo, hi, n, fx, il2p]


class TestPortDays(unittest.TestCase):
    def test_weighted_median_band_and_fx_share(self):
        rxqs = [{'days': [day(1, 40, 30, 50, 10, fx=5), day(0, 60, 55, 70, 1)]},
                {'days': [day(1, 80, 70, 90, 30, fx=15)]},
                {'days': [day(1, 20, 10, 25, 5)]}]
        got = pp.rxq_port_days(rxqs)
        self.assertEqual(got[TODAY - 1], (80.0, 10.0, 90.0, round(100 * 20 / 45, 1)))   # 30 of 45 frames: 80
        self.assertEqual(got[TODAY], (60.0, 55.0, 70.0, 0.0))

    def test_damaged_and_empty_days_left_out(self):
        rxqs = [{'days': [day(1, 40, 30, 50, 0), [TODAY, 'x', 1, 2, 3, 0, 0], [TODAY], None, day(2, 5, 5, 5, 2)]},
                None, {'days': None}, {}]
        self.assertEqual(pp.rxq_port_days(rxqs), {TODAY - 2: (5.0, 5.0, 5.0, 0.0)})


class TestPortSeries(unittest.TestCase):
    def setUp(self):
        ents = {0: {'MD2AAA': NS(rxq={'days': [day(1, 40, 30, 50, 10, fx=5), day(0, 60, 55, 70, 4)]}),
                    'MD2AAB': NS(rxq=None), 'MD2AAC': NS()},
                1: {'MD2AAD': NS(rxq=None)}}                 # port 1: no Dire Wolf values
        rows_asked = []
        mh = NS(port_statistic=NS(_db=object()), get_mh_db_by_port=lambda p: ents.get(p, {}),
                PortStat_get_data_by_port_range=lambda p, a, b: rows_asked.append(p) or [])
        self.rows_asked = rows_asked
        ports = {0: NS(portname='DW'), 1: NS(portname='AXIP')}
        self.prov = pp.PortStatProvider(lambda: mh, lambda: ports, get_port_cfgs=lambda: {})

    def query(self, metrics, res='day', days=3):
        end = datetime.combine(date.today() + timedelta(days=1), datetime.min.time()).timestamp()
        return self.prov.series(Query(metrics, end - days * 86400, end, res))

    def test_day_series_of_the_dw_port_only(self):
        got = self.query(['rx_level_med', 'fx_share'])
        self.assertEqual({(s.metric_id, s.entity_id) for s in got.series}, {('rx_level_med', '0'), ('fx_share', '0')})
        level = next(s for s in got.series if s.metric_id == 'rx_level_med')
        self.assertEqual(level.values, [None, 40.0, 60.0])
        self.assertEqual((level.vmin, level.vmax), ([None, 30.0, 55.0], [None, 50.0, 70.0]))
        fx = next(s for s in got.series if s.metric_id == 'fx_share')
        self.assertEqual(fx.values, [None, 50.0, 0.0])
        self.assertEqual(self.rows_asked, [])                # no PortStatistic rows read for them

    def test_counter_check_hour_gives_nothing(self):
        got = self.query(['rx_level_med', 'fx_share'], res='hour', days=1)
        self.assertEqual(got.series, [])

    def test_mixed_with_counters(self):
        got = self.query(['rx_level_med', 'frames'])
        self.assertEqual(sorted({s.metric_id for s in got.series}), ['frames', 'rx_level_med'])
        self.assertEqual(sorted(self.rows_asked), [0, 1])

    def test_metrics_and_view(self):
        metrics = {m.id: m for m in self.prov.metrics()}
        self.assertEqual(metrics['rx_level_med'].resolutions, ['day'])
        self.assertEqual(metrics['fx_share'].unit, 'percent')
        quality = next(v for v in self.prov.views() if v.id == 'quality')
        refs = [p.refs for p in quality.panels]
        self.assertIn(['rx_level_med'], refs)
        self.assertIn(['fx_share'], refs)

    def test_mh_without_the_method(self):
        prov = pp.PortStatProvider(lambda: NS(), lambda: {0: NS(portname='A')}, get_port_cfgs=lambda: {})
        end = time.time()
        self.assertEqual(prov.series(Query(['fx_share'], end - 86400, end, 'day')).series, [])


class TestNoDataText(unittest.TestCase):
    def key(self, res, refs, metrics):
        from gui.plots.statistic.panels import ChartPanel
        return ChartPanel._no_data_key(NS(_metrics=metrics), NS(resolution=res), refs)

    def test_day_only_hint(self):
        m = {'rx_level_med': {'resolutions': ['day']}, 'frames': {'resolutions': ['minute', 'hour', 'day']}}
        self.assertEqual(self.key('hour', ['rx_level_med'], m), 'stat_win_day_only')
        self.assertEqual(self.key('day', ['rx_level_med'], m), 'stat_win_no_data')      # counter check
        self.assertEqual(self.key('hour', ['frames'], m), 'stat_win_no_data')
        self.assertEqual(self.key('hour', ['rx_level_med', 'frames'], m), 'stat_win_no_data')
        self.assertEqual(self.key('hour', ['x'], {}), 'stat_win_no_data')               # an older core


class TestDayView(unittest.TestCase):
    def test_day_rows_from_mh_rxq(self):
        stored = {'days': [day(2, 40, 30, 50, 10), day(0, 60, 55, 70, 4), day(1, 9, 9, 9, 0)]}
        self.assertEqual(rxv.day_rows(stored), [tuple(day(2, 40, 30, 50, 10)[:5]), tuple(day(0, 60, 55, 70, 4)[:5])])
        self.assertEqual(rxv.day_rows(None), [])

    def test_band_lowest_at_the_bottom_gap_kept(self):
        rows = [(10, 40, 30, 50, 1), (12, 60, 55, 70, 1)]
        line, band = rxv.band_points(rows, 100, 40, pad=0)
        self.assertEqual(line, [0.0, 30.0, 100.0, 10.0])
        self.assertEqual(band, [0.0, 20.0, 100.0, 0.0, 100.0, 15.0, 0.0, 40.0])
        self.assertEqual(rxv.band_points(rows[:1], 100, 40), ([], []))

    def test_tip(self):
        rows = [(TODAY - 1, 40, 30, 50, 3), (TODAY, 60, 55, 70, 4)]
        self.assertEqual(rxv.day_tip(rows, str), f'{TODAY - 1} – {TODAY}, 2 d, n=7')
        self.assertEqual(rxv.day_tip([], str), '')


def rx_record(levels, port=0):
    from UserDB import peer_params as ppar
    rec = ppar.empty_record('MD2ABC', port, now=1000)
    rec['samples']['rx_level'] = [[v, 1.0, 1000 + i * 600, 0] for i, v in enumerate(levels)]
    return rec


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFrameSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def frame(self, rec, stored, sent=7):
        from gui.UserDB.guiUserDB_peer_params import GuiPeerParams
        self.asked = []

        def read(_call, done):
            done(True, '', [rec])
            return 1

        def ask_days(call, port, done):
            self.asked.append((call, port))
            if sent:
                done(True, '', stored)
            return sent
        frame = GuiPeerParams(self.root, read, 1, ask_days=ask_days)
        self.addCleanup(frame.destroy)
        frame.pack()
        frame.show('MD2ABC')
        self.root.update_idletasks()
        return frame

    def test_switch_with_day_values(self):
        stored = {'days': [day(2, 40, 30, 50, 10), day(0, 60, 55, 70, 4)]}
        frame = self.frame(rx_record([50, 52, 54], port=2), stored)
        self.assertEqual(self.asked, [('MD2ABC', 2)])
        self.assertEqual(frame._span_box.winfo_manager(), 'grid')
        self.assertTrue(frame._spark.find_withtag('rx_level'))           # hours first, as before
        frame._span_var.set('days')
        frame._draw_rx()
        self.assertTrue(frame._spark.find_withtag('rx_days'))
        self.assertTrue(frame._spark.find_withtag('rx_band'))
        self.assertFalse(frame._spark.find_withtag('rx_level'))
        self.assertIn('2 d, n=14', frame._spark_tip)
        frame._show_port()                                              # the same port: not asked again
        self.assertEqual(self.asked, [('MD2ABC', 2)])

    def test_counter_check_no_day_values_no_switch(self):
        frame = self.frame(rx_record([50, 52, 54], port=2), None)
        self.assertEqual(frame._span_box.winfo_manager(), '')
        self.assertTrue(frame._spark.find_withtag('rx_level'))

    def test_only_day_values_box_shown(self):
        frame = self.frame(rx_record([], port=2), {'days': [day(1, 40, 30, 50, 10), day(0, 60, 55, 70, 4)]})
        self.assertEqual(frame._rx_box.winfo_manager(), 'grid')
        self.assertTrue(frame._spark.find_withtag('rx_days'))

    def test_not_sent_asked_again(self):
        frame = self.frame(rx_record([50, 52], port=2), None, sent=0)
        frame._show_port()
        self.assertEqual(self.asked, [('MD2ABC', 2), ('MD2ABC', 2)])
        self.assertEqual(frame._span_box.winfo_manager(), '')



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSwitchFits(unittest.TestCase):
    """ the switch Hours | Days takes no width: the frame with day values is not wider than without, the switch
        stays in its room (SPAN_W) - every ttk theme, every GUI language, normal and +10 % fonts """
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def widths(self, lang, stored):
        from gui.UserDB.guiUserDB_peer_params import GuiPeerParams
        rec = rx_record([50, 52, 54, 999, 1], port=2)
        frame = GuiPeerParams(self.root, lambda _c, done: done(True, '', [rec]) or 1, lang,
                              ask_days=lambda c, p, done: done(True, '', stored) or 7)
        try:
            frame.pack()
            frame.show('MD2ABC-15')
            frame.update_idletasks()
            return frame.winfo_reqwidth(), frame._span_box.winfo_reqwidth(), frame._span_box.winfo_manager()
        finally:
            frame.destroy()

    def misfits(self):
        from settings_fit_base import all_langs
        from gui.UserDB.guiUserDB_peer_params import SPAN_W
        stored = {'days': [day(2, 40, 30, 50, 10), day(0, 60, 55, 70, 4)]}
        out = []
        for lang in all_langs():
            plain, _w, _m = self.widths(lang, None)
            wide, span, shown = self.widths(lang, stored)
            if shown != 'grid' or wide > plain or span > SPAN_W:
                out.append((lang, plain, wide, span, shown))
        return out

    def test_every_theme(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from settings_fit_base import THEMES
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            for theme in THEMES:
                if theme not in style.theme_names():
                    continue
                style.theme_use(theme)
                for factor in (1.0, 1.1):
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
                    if factor != 1.0:
                        guiCL_fit.scale_fonts(self.root, factor)
                    self.assertEqual(self.misfits(), [], (theme, factor))
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(theme0)


if __name__ == '__main__':
    unittest.main()
