"""
Testwache PRIO 147, Tk times of more windows at x1 and x20 (coordination 28.12.): the BBS forward queue window and
the others of the order, with the bounds of test_tw_load_tk_p147 (user goal "free of lags": under 1 s from the
start of the window until its table shows rows, under 100 ms for one Tk call). Real windows on the stand-in main
window of test_gui_userdb_mh_fit (facade over a fake core: queries inline, slow jobs in the worker), data from
tw_bloat_p147; first picture pumps core round, collector, Tk and the window's tasker. Calls MD<n>xxx.
"""
import cli  # noqa: F401
import os
import time
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401
import bbs.bbs_ui_port  # noqa: F401
import tw_bloat_p147 as bl
from cfg_tmpdir import TmpDataDirMixin
from test_mh_conn_hist import _MHCase
from test_gui_userdb_mh_fit import _NoTiles, root_win
from test_tw_load_mh_p147 import note
from test_tw_load_tk_p147 import FIRST_PICTURE_S, TK_CALL_S, TK_FACTORS, real_mh
from tests.display_ok import display_ok
import tk_calib


class _Calib:
    """ R82 (coordination 30.12.): the bounds scaled with the calibration of the measuring host (tests/tk_calib);
        factor above tk_calib.MAX_FACTOR: skip with the reason. A test may set self.factor before (counter checks) """
    factor = None

    def calibrate(self, root):
        if self.factor is None:
            self.factor, self.calib_text = tk_calib.calib_factor(root)
        else:
            self.calib_text = f'calibration set x{self.factor:.2f}'
        if tk_calib.too_slow(self.factor):
            self.skipTest(f'host too loaded for a time statement: {self.calib_text} > x{tk_calib.MAX_FACTOR:.0f}')

    def bounds(self, name, first, worst, first_limit=None, step=None, step_limit=None):
        """ step = the longest single main-loop step of the first picture: bounded like one Tk call (a hang in the
            window during its start counts as a hang, not as a slow first picture) """
        note('tk', name, self.calib_text)
        bad = tk_calib.judge(name, first, worst, FIRST_PICTURE_S if first_limit is None else first_limit,
                             TK_CALL_S, self.factor)
        step_limit = FIRST_STEP_S if step_limit is None else step_limit
        if step is not None and step > step_limit * self.factor:
            bad.append(f'{name}: start step {step * 1000:.0f} ms > {step_limit * 1000:.0f} x{self.factor:.2f}')
        return bad


FIRST_STEP_S = 0.4     # the longest single step of the first picture (vps 30.12.: 5-183 ms); x4 = 1.6 s < a 2 s hang
STAT_STEP_X20_S = 1.0  # stat window x20: one step of 909 ms on vps (charts built in one go; reported 30.12.)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Tk(_Calib, TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.calibrate(self.root)
        from gui.MapView import tkMapView_override as mv
        p = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        p.start()
        self.addCleanup(p.stop)

    def env(self, factor, **core):
        rw = root_win(self.root, bl.userdb(10), real_mh(10))
        rw.get_ui_client = lambda: rw.ui_client
        for name in ('get_fwd_q_icon_16', 'get_conn_typ_icon_16'):
            setattr(rw.guiIcon, name, lambda: {})
        for k, v in core.items():
            setattr(rw.facade_core, k, v)
        return rw

    def pump(self, rw, win):
        from test_ui_port_s2_facade import tasker_round
        tasker_round(rw.facade_core)
        rw.facade_core.ui_jobs.run_fast()
        rw.ui_collector.drain()
        tick = getattr(win, 'tasker', None)
        if callable(tick):
            tick()
        self.root.update()

    @staticmethod
    def close(win):
        for part in ('_map_widget',):
            try:
                getattr(win, part).destroy()
            except (tk.TclError, AttributeError):
                pass
        try:
            tk.Toplevel.destroy(win)
        except tk.TclError:
            pass

    def measure(self, name, factor, rw, make, ready, call):
        t = time.perf_counter()
        win = make(rw)
        self.root.update()
        end = t + 15.0
        step = 0.0
        while not ready(win) and time.perf_counter() < end:
            s0 = time.perf_counter()
            self.pump(rw, win)
            step = max(step, time.perf_counter() - s0)
            time.sleep(0.002)
        first = time.perf_counter() - t
        try:
            self.assertTrue(ready(win), f'{name} x{factor}: no rows within 15 s')
            calls = []
            for _ in range(3):
                t = time.perf_counter()
                call(win)
                self.root.update()
                calls.append(time.perf_counter() - t)
            worst = max(calls)
        finally:
            self.close(win)
        note('tk', name, f'x{factor}', f'first picture {first * 1000:.0f} ms', f'Tk call max {worst * 1000:.0f} ms',
             f'start step {step * 1000:.0f} ms')
        return self.bounds(f'{name} x{factor}', first, worst, step=step)


class FwdQueueWindow(_Tk):
    def test_fwd_queue_window(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q

        def make(rw):
            return BBS_fwd_Q(rw)

        def ready(win):
            return len(win._tree.get_children()) > 0

        def call(win):
            win._data = []                         # the next snapshot counts as new: the table is built again
            win._fwd_q_polled = time.monotonic()   # no new load: only the build of the table is measured
            win._update_fwdQ_tree()
        bad = []
        warm = self.env(1, get_bbs=lambda b=bl.BbsStub(10, 3, 3): b)
        self.measure('warm-up', 1, warm, make, ready, call)
        for factor in TK_FACTORS:
            bbs = bl.BbsStub(bl.BASE['fwd_queue'] * factor, bl.BASE['fwd_nodes'], bl.BASE['fwd_paths'])
            bbs.get_active_fwd_q_tab()             # the stub's table made before: only PoPT's time is measured
            rw = self.env(factor, get_bbs=lambda b=bbs: b)
            bad += self.measure('fwd queue window', factor, rw, make, ready, call)
        self.assertEqual([], bad)


class RouteAuditWindowTimes(_Calib, _MHCase):
    """ the route audit window (AX.25 routes area, period 1 year) over the facade stats.* on a real StatisticsHub
        (its thread) with Ax25RoutesProvider over a real SQLite ConnHistory: 120609 entries over 99 x factor
        stations, the last 85 days; first picture = start until the route table shows rows """
    def setUp(self):
        super().setUp()
        if not display_ok():
            self.skipTest('needs a display (xvfb-run)')
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.calibrate(self.root)
        self.sql.check_tables_exists('conn_hist')

    def hub_for(self, factor):
        from core.statistics.ax25_routes_provider import Ax25RoutesProvider
        from core.statistics.hub import StatisticsHub
        self.sql.conn_hist_delete_all()
        t0 = datetime.now() - timedelta(days=85)
        self.sql.conn_hist_import(bl.conn_hist_entries(bl.BASE['conn_hist'], bl.BASE['conn_targets'] * factor, t0))
        mh = self.make_mh([])
        mh._lock, mh._MH_db = __import__('threading').RLock(), {}   # MH.__new__ (as _MHCase): path_stats reads them
        hub = StatisticsHub(None, factories=())
        hub.register(Ax25RoutesProvider(lambda: mh))
        self.addCleanup(hub.stop, timeout=2.0)
        return hub

    def measure(self, factor):
        from gui.route_audit.window import RouteAuditWindow
        from stats_facade_fake import stats_facade
        core = SimpleNamespace(get_statistics=lambda h=self.hub_for(factor): h)
        rw = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                             get_ui_client=lambda: stats_facade(core),
                             get_PH_mainGUI=lambda: self.fail('live core asked'))
        t = time.perf_counter()
        win = RouteAuditWindow(rw)
        try:
            win._set_period('1y')
            areas = [a for a in win._nav.get_children('') if a not in ('overview', 'suggestions')]
            win._nav.selection_set(areas[0])
            end = t + 20.0
            step = 0.0
            while time.perf_counter() < end and not (win._rows and not win._pending
                                                      and win._table.tree.get_children('')):
                s0 = time.perf_counter()
                win.update()
                step = max(step, time.perf_counter() - s0)
                time.sleep(0.002)
            first = time.perf_counter() - t
            shown = len(win._table.tree.get_children(''))
            self.assertTrue(shown, f'route audit x{factor}: no rows within 20 s')
            table = SimpleNamespace(rows=list(win._rows))
            calls = []
            for _ in range(3):
                t = time.perf_counter()
                win._table.set_rows([])                    # the table built anew from the rows (route_hops, texts)
                win._show_routes(table)
                win.update()
                calls.append(time.perf_counter() - t)
            worst = max(calls)
        finally:
            win.destroy_win()
        note('tk', 'route audit', f'x{factor}', f'{shown} rows', f'first picture {first * 1000:.0f} ms',
             f'Tk call max {worst * 1000:.0f} ms', f'start step {step * 1000:.0f} ms')
        return self.bounds(f'route audit x{factor}', first, worst, step=step)

    def test_route_audit_window(self):
        bad = []
        for factor in TK_FACTORS:
            bad += self.measure(factor)
        self.assertEqual([], bad)


STAT_FIRST_PICTURE_X20_S = 3.0


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class StatWindowTimes(_Calib, TmpDataDirMixin, unittest.TestCase):
    """ the statistics window, area ports, its first view (24 h) over the facade stats.* on a real StatisticsHub
        (thread) with PortStatProvider over the PortStatistic minute rows of 3 x factor ports (a day each);
        first picture = start, area chosen, until every request is answered; one Tk call = all panels drawn anew """
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.calibrate(self.root)

    def measure(self, factor):
        from core.statistics import port_provider as pp
        from core.statistics.hub import StatisticsHub
        from gui.plots.statistic.window import StatWindow
        from stats_facade_fake import stats_facade
        ports = bl.BASE['stat_ports'] * factor
        mh = bl.PortStatMH(ports, 1440, datetime.now())
        mh.heard_calls_since = lambda *_a, **_k: set()
        names = {p: SimpleNamespace(portname=f'PORT{p}', port_typ='KISSSER') for p in range(ports)}
        hub = StatisticsHub(None, factories=())
        hub.register(pp.PortStatProvider(lambda: mh, lambda: names,
                                         get_port_cfgs=lambda: {p: {'parm_baud': 1200} for p in range(ports)}))
        self.addCleanup(hub.stop, timeout=2.0)
        core = SimpleNamespace(get_statistics=lambda: hub)
        rw = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                             get_PH_mainGUI=lambda: core, get_ui_client=lambda: stats_facade(core))
        t = time.perf_counter()
        win = StatWindow(rw)
        try:
            area = next(a for a in win.model.nav() if a['available'] and a['id'] == 'ports')
            self.assertTrue(win.model.select('ports', area['views'][0]['id']))
            end = t + 20.0
            step = 0.0
            while time.perf_counter() < end:
                s0 = time.perf_counter()
                self.root.update()
                step = max(step, time.perf_counter() - s0)
                if not win._pending and win._widgets:
                    break
                time.sleep(0.002)
            first = time.perf_counter() - t
            self.assertFalse(win._pending, f'stat window x{factor}: requests open after 20 s')
            charts = [w for w in win._widgets.values() if hasattr(w, 'set_data') and getattr(w, 'result', None)]
            self.assertTrue(charts, f'stat window x{factor}: no chart with data')
            calls = []
            for _ in range(3):
                t = time.perf_counter()
                for w in charts:
                    w.set_data(keep=True)
                self.root.update()
                calls.append(time.perf_counter() - t)
            worst = max(calls)
        finally:
            win.destroy_win()
        note('tk', 'stat window ports', f'x{factor}', f'{len(charts)} charts', f'first picture {first * 1000:.0f} ms',
             f'Tk call max {worst * 1000:.0f} ms', f'start step {step * 1000:.0f} ms')
        # coordination 28.12. (R77): x20 may take 3 s for its first picture (Scheduler 03f48da99 about 2.1 s, the
        # rest is the hub's computation, a candidate for R78); x1 keeps FIRST_PICTURE_S
        limit = STAT_FIRST_PICTURE_X20_S if factor > 1 else FIRST_PICTURE_S
        return self.bounds(f'stat window x{factor}', first, worst, first_limit=limit, step=step,
                           step_limit=STAT_STEP_X20_S if factor > 1 else None)

    def test_stat_window_ports(self):
        bad = []
        for factor in TK_FACTORS:
            bad += self.measure(factor)
        self.assertEqual([], bad)


class _AisWin(bl.AisStub):
    """ what the APRS monitor window reads more than the aprs.* sizes test """
    ais_loc = 'JO40AB'

    def get_igates_tab(self):
        return {}

    def get_igate_mon(self):
        return []

    def get_digi_mon(self):
        return []

    def get_decisions(self, _raw):
        return {'igate': [], 'digi': []}


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class AprsMonitorWindowTimes(_Calib, unittest.TestCase):
    """ the APRS monitor window (harness of test_aprs_mon_window: map and chat fakes, facade AprsUiClient) with
        the receive buffer full (5000, it fills within hours on a live station) and 360 x factor stations, 100 x
        factor objects; first picture = start until the packet table shows rows; Tk calls: a new packet, a filter
        applied (the tables built again) """
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.calibrate(self.root)
        from test_aprs_mon_window import _Chat, _Map
        for patch in (mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.SafeTkinterMapView', _Map),
                      mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.APRSChatFrame', _Chat),
                      mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.load_filter_cfg', return_value={}),
                      mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.save_filter_cfg', lambda *_a: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def drain(self, mon, client, rw):
        """ tasker rounds as the main loop runs them; self.step = the longest single round (tasker + deliver,
            or the Tk update at the end) - what blocks the main loop at once """
        for _ in range(400):
            t = time.perf_counter()
            more = mon.tasker()
            client.deliver(rw)
            self.step = max(self.step, time.perf_counter() - t)
            if (not more or not (mon._tasker_q or mon._tasker_q_prio)) and not client.slow_results:
                break
        t = time.perf_counter()
        self.root.update()
        self.step = max(self.step, time.perf_counter() - t)

    def measure(self, factor):
        from cfg.constant import APRS_MAX_BUFFER
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        ais = _AisWin(nodes=bl.BASE['aprs_nodes'] * factor, objects=bl.BASE['aprs_objects'] * factor,
                      msgs=bl.BASE['aprs_msgs'] * factor, buffer=APRS_MAX_BUFFER)
        client = AprsUiClient(aprs_core(ais), slow_jobs=True)
        rw = aprs_gui(client, main_win=self.root, text_size=10,
                      guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {}, get_aprs_icon_tab_24=lambda: {}),
                      add_win_gc=lambda w: None, add_thread_gc=lambda t: None)
        self.step = 0.0
        t = time.perf_counter()
        mon = AISmonitor(rw)
        try:
            end = t + 20.0
            while time.perf_counter() < end and not mon._tables['packets'].column_values('from'):
                self.drain(mon, client, rw)
            first = time.perf_counter() - t
            start_step = self.step
            rows = len(mon._tables['packets'].column_values('from'))
            self.assertTrue(rows, f'aprs monitor x{factor}: no rows within 20 s')
            calls, totals = {}, {}
            for i in range(3):
                self.step = 0.0
                t = time.perf_counter()
                mon.pack_to_mon(bl.aprs_packet(900000 + i))
                self.drain(mon, client, rw)
                calls.setdefault('new packet', []).append(max(self.step, 0.0))
                totals.setdefault('new packet', []).append(time.perf_counter() - t)
            bar = mon._filter_bar
            for pattern in ('MD1*', '', 'MD2*'):
                self.step = 0.0
                t = time.perf_counter()
                bar.calls_var.set(pattern)
                bar.apply()                         # the click itself: counted as one step
                self.step = time.perf_counter() - t
                self.drain(mon, client, rw)
                calls.setdefault('filter', []).append(self.step)
                totals.setdefault('filter', []).append(time.perf_counter() - t)
        finally:
            mon.destroy_win()
            tk.Toplevel.destroy(mon)
        worst = {k: max(v) for k, v in calls.items()}
        note('tk', 'aprs monitor', f'x{factor}', f'{rows} rows', f'first picture {first * 1000:.0f} ms',
             *(f'{k} longest step {v * 1000:.0f} ms (all rounds {max(totals[k]) * 1000:.0f} ms)'
               for k, v in worst.items()), f'start step {start_step * 1000:.0f} ms')
        return self.bounds(f'aprs monitor x{factor}', first, max(worst.values()), step=start_step)

    def test_aprs_monitor_window(self):        # R77 (DEV-Meshtastic): open mark removed, green
        bad = []
        for factor in TK_FACTORS:
            bad += self.measure(factor)
        self.assertEqual([], bad)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class ConverseWindowTimes(_Calib, unittest.TestCase):
    """ the converse window over the facade converse.* (tests/converse_win_facade: real handlers, answer at once,
        plain() as the wire - no size bound: x20 is refused over the real port, TW-P147-6, so this shows the time
        after a fix) with a running converse of 25/25 x factor users, 20 x factor channels, 5 x factor links;
        first picture = start until the picture is there; one Tk call = one page drawn (each page of the nav) """
    def setUp(self):
        import importlib
        from converse_win_facade import use_facade
        from test_converse_window_b import LATE_IMPORTS
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.calibrate(self.root)
        for name in LATE_IMPORTS:
            importlib.import_module(name)
        self.conv = None
        use_facade(self, lambda: self.conv)

    def measure(self, factor):
        from gui.converse_win.window import ConverseWin
        self.conv = bl.ConvStub(bl.BASE['conv_local'] * factor, bl.BASE['conv_remote'] * factor,
                                bl.BASE['conv_channels'] * factor, bl.BASE['conv_links'] * factor)
        rw = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(converse_win=None))
        t = time.perf_counter()
        win = ConverseWin(rw, start=lambda target: target())
        try:
            end = t + 20.0
            while time.perf_counter() < end and not win._data:
                win._refresh()
                self.root.update()
            first = time.perf_counter() - t
            self.assertTrue(win._data, f'converse x{factor}: no picture within 20 s')
            calls = {}
            for name in list(win._pages):
                t = time.perf_counter()
                win._show_page(name)
                self.root.update()
                calls[name] = time.perf_counter() - t
            # R78 (coordination): as in the app - the query (converse.win_state, in the app a worker job) apart and
            # without a Tk limit; only the Tk part (_show) against TK_CALL_S
            ask = 0.0
            for _ in range(2):
                t = time.perf_counter()
                win._data = win._poller.get()
                ask = max(ask, time.perf_counter() - t)
                t = time.perf_counter()
                win._show()
                self.root.update()
                calls['refresh'] = max(calls.get('refresh', 0.0), time.perf_counter() - t)
        finally:
            win.destroy_win()
        worst = max(calls.values())
        note('tk', 'converse window', f'x{factor}', f'first picture {first * 1000:.0f} ms', f'query {ask * 1000:.0f} ms',
             ' '.join(f'{k} {v * 1000:.0f}' for k, v in calls.items()), 'ms')
        return self.bounds(f'converse x{factor}', first, worst)

    def test_converse_window(self):
        bad = []
        for factor in TK_FACTORS:
            bad += self.measure(factor)
        self.assertEqual([], bad)


# ============================================================== counter check: a hang of 2 s is red at every factor
HANG_S = 2.0


def _hang_once(func, when=lambda *a, **k: True):
    """ func wrapped: the first call for which when(...) is true sleeps HANG_S before it runs """
    state = {'done': False}

    def wrapped(*args, **kwargs):
        if not state['done'] and when(*args, **kwargs):
            state['done'] = True
            time.sleep(HANG_S)
        return func(*args, **kwargs)
    return wrapped


class HangBoundsEveryFactor(unittest.TestCase):
    """ coordination 30.12.: the scaled bounds keep a 2 s hang red at every factor up to tk_calib.MAX_FACTOR (above
        it the time tests skip); in a Tk call and as the longest step of the first picture """
    def test_every_factor(self):
        f = 1.0
        while f <= tk_calib.MAX_FACTOR + 1e-9:
            self.assertTrue(tk_calib.judge('x', 0.1, HANG_S, FIRST_PICTURE_S, TK_CALL_S, f), f)
            self.assertGreater(HANG_S, FIRST_STEP_S * f, f)
            f += 0.25
        self.assertTrue(tk_calib.too_slow(tk_calib.MAX_FACTOR + 0.01))
        self.assertFalse(tk_calib.too_slow(tk_calib.MAX_FACTOR))

    def test_forced_factor(self):
        with mock.patch.dict(os.environ, {'POPT_FUNK_TK_CALIB': '2.5'}):
            self.assertEqual(2.5, tk_calib.calib_factor(None)[0])
        with mock.patch.dict(os.environ, {'POPT_FUNK_TK_CALIB': '0.3'}):
            self.assertEqual(1.0, tk_calib.calib_factor(None)[0])     # never below 1


class StatWindowHang(StatWindowTimes):
    """ the real statistics window at x1 with the largest factor allowed: a hang of 2 s in a chart is red """
    factor = tk_calib.MAX_FACTOR
    test_stat_window_ports = None

    def test_hang_in_tk_call(self):
        from gui.plots.statistic.panels import ChartPanel
        def after_start(panel, *_a, keep=False, **_k):        # a redraw once the first picture is there
            top = panel.winfo_toplevel()
            return keep and not getattr(top, '_pending', True) and getattr(top, '_widgets', None)
        with mock.patch.object(ChartPanel, 'set_data', _hang_once(ChartPanel.set_data, after_start)):
            bad = self.measure(1)
        self.assertTrue([b for b in bad if 'Tk call' in b], bad)

    def test_hang_at_start(self):
        from gui.plots.statistic.panels import ChartPanel
        with mock.patch.object(ChartPanel, 'set_data', _hang_once(ChartPanel.set_data)):
            bad = self.measure(1)
        self.assertTrue([b for b in bad if 'start step' in b], bad)


class RouteAuditWindowHang(RouteAuditWindowTimes):
    """ the real route audit window at x1 with the largest factor allowed: a hang of 2 s is red """
    factor = tk_calib.MAX_FACTOR
    test_route_audit_window = None

    def test_hang(self):
        from gui.route_audit.window import RouteAuditWindow
        with mock.patch.object(RouteAuditWindow, '_show_routes', _hang_once(RouteAuditWindow._show_routes)):
            bad = self.measure(1)
        self.assertTrue([b for b in bad if 'start step' in b or 'Tk call' in b], bad)


class AprsMonitorWindowHang(AprsMonitorWindowTimes):
    """ TW-189: the real APRS monitor window at x1 with the largest factor allowed: a hang of 2 s is red """
    factor = tk_calib.MAX_FACTOR
    test_aprs_monitor_window = None

    def test_hang_at_start(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        with mock.patch.object(AISmonitor, 'tasker', _hang_once(AISmonitor.tasker)):
            bad = self.measure(1)
        self.assertTrue([b for b in bad if 'start step' in b], bad)

    def test_hang_new_packet(self):
        """ the hang in the first tasker round after a new packet (the window's work on the main loop) """
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        seen = {'packet': False}
        orig = AISmonitor.pack_to_mon

        def pack(mon, pack):
            seen['packet'] = True
            return orig(mon, pack)
        with mock.patch.object(AISmonitor, 'pack_to_mon', pack), \
                mock.patch.object(AISmonitor, 'tasker', _hang_once(AISmonitor.tasker, lambda *_a: seen['packet'])):
            bad = self.measure(1)
        self.assertTrue([b for b in bad if 'Tk call' in b], bad)


if __name__ == '__main__':
    unittest.main()
