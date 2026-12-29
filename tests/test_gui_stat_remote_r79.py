import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-2-112 (user 29.12.: the statistics window over the remote GUI was slow): measured with a link of 100 ms per
round trip, 15 providers - opening the window waited for 16 synchronous queries in the Tk thread (stats.providers
and one stats.describe per provider, the first read of QueryCache), 1.7 s. Now the first reads go over query_async
(prime): the window opens at once, the navigation shows 'loading ...' per provider and its views follow, the
selection kept. Counter-check: a client without query_async reads as before. Audit 122 B6: without query_async
poll() asks at most one waiting stats.cached per round. LoadDiag: the load and drawing times in the log.
Calls MD<n>xxx."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade
from test_statistics_link_views import FakeLinkProvider

RTT = 0.1
N_PROVIDERS = 15
TK_STEP_MAX_S = 0.3     # one Tk step on an idle machine; grows with the load (step_max(), KOORDINATION>GUI-2-120)


def step_max() -> float:
    """ the bound of one Tk step: drawing a view is CPU time, it grows with a loaded host (0.43 s once under a
    parallel suite on ws); waiting on the network is checked apart from it (Net.sync stays empty, Net.waited 0) """
    from telnet_probe import load_factor
    return TK_STEP_MAX_S * load_factor()


class Net:
    """ a remote client behind a slow link: query() waits RTT, query_async answers RTT later in poll() """
    origin = 'net'

    def __init__(self, inner, with_async=True):
        self.inner, self.sync, self.asyncs, self.pending = inner, [], [], []
        self.waited = 0.0       # seconds the Tk thread waited on the link (query)
        if not with_async:
            self.query_async = None

    def query(self, name, /, **args):
        time.sleep(RTT)
        self.waited += RTT
        self.sync.append(name)
        return self.inner.query(name, **args)

    def query_async(self, name, args=None, done=None, owner=None, **_kw):
        self.asyncs.append(name)
        self.pending.append((time.monotonic() + RTT, name, dict(args or {}), done))
        return len(self.asyncs)

    def poll(self):
        now = time.monotonic()
        due = [p for p in self.pending if p[0] <= now]
        self.pending = [p for p in self.pending if p[0] > now]
        for _t, name, args, done in due:
            try:
                done(True, '', self.inner.query(name, **args))
            except Exception as ex:     # noqa: BLE001
                done(False, str(ex), None)

    def cancel(self, _ticket):
        pass

    def call(self, name, /, **args):
        return self.inner.call(name, **args)


def providers(n):
    return [type(f'P{i}', (FakeLinkProvider,), {'id': f'prov{i:02d}', 'title_key': 'stat_area_routing',
                                               'order': 40 + i})() for i in range(n)]


class _Base(unittest.TestCase):
    with_async = True

    def setUp(self):
        from gui.guiMain import ui_access as ua
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.hub = StatisticsHub(None, factories=())
        for prov in providers(N_PROVIDERS):
            self.hub.register(prov)
        self.addCleanup(self.hub.stop, 2.0)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.net = Net(stats_facade(core), self.with_async)
        self.rw = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                  get_PH_mainGUI=lambda: core, get_ui_client=lambda: self.net, ui_client=self.net)
        for patch in (mock.patch.object(ua, 'main_of', lambda owner: self.rw),
                      mock.patch.object(ua, '_collector_of', lambda owner: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def open(self):
        from gui.plots.statistic.window import StatWindow
        t0 = time.monotonic()
        win = StatWindow(self.rw)
        took = time.monotonic() - t0
        self.addCleanup(win.destroy_win)
        return win, took

    def pump(self, until, timeout=10.0) -> float:
        """ runs the Tk loop until until(); the longest single step (wall time; self.worst_cpu its CPU time) """
        worst = 0.0
        self.worst_cpu = 0.0
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.net.poll()
            t0, c0 = time.monotonic(), time.thread_time()
            self.root.update()
            took = time.monotonic() - t0
            if took > worst:
                worst, self.worst_cpu = took, time.thread_time() - c0
            if until():
                return worst
            time.sleep(0.01)
        self.fail('timeout')

    @staticmethod
    def views_in_nav(win) -> int:
        return sum(len(win._nav.get_children(a)) for a in win._nav.get_children('')
                   if not any(c.endswith(':__loading__') for c in win._nav.get_children(a)))


class TestOpenOverSlowLink(_Base):
    def test_open_never_waits_and_the_views_follow(self):
        win, took = self.open()
        self.assertLess(took, step_max())
        self.assertEqual(self.net.sync, [])                         # before: 16 (1.7 s) - the hard check
        worst = self.pump(lambda: self.views_in_nav(win) >= N_PROVIDERS * 4 and not win._nav_loading)
        self.assertLess(worst, step_max(), f'Tk step {worst:.2f} s (CPU {self.worst_cpu:.2f} s)')
        self.assertEqual(self.net.sync, [])
        self.assertIn('stats.describe', self.net.asyncs)

    def test_loading_row_then_views_selection_kept(self):
        win, _took = self.open()
        self.pump(lambda: len(win._nav.get_children('')) > 2)    # providers there, descriptions on the way
        loading = [a for a in win._nav.get_children('') if win._nav.get_children(a)
                   and win._nav.get_children(a)[0].endswith(':__loading__')]
        self.assertTrue(loading)
        win._nav.selection_set('audit')
        self.root.update()
        self.pump(lambda: not win._nav_loading)
        self.assertEqual(win._nav.selection(), ('audit',))
        self.assertEqual(win.model.area, 'audit')
        self.assertIn('prov03:rtt', win._nav.get_children('prov03'))

    def test_view_change_never_waits(self):
        win, _took = self.open()
        self.pump(lambda: not win._nav_loading)
        bound = step_max()
        for view in ('rtt', 'profile', 'dist'):
            t0 = time.monotonic()
            self.assertTrue(win.model.select('prov05', view))
            self.assertLess(time.monotonic() - t0, bound)
            worst = self.pump(lambda: win._pending == 0)
            self.assertLess(worst, bound, f'{view}: Tk step {worst:.2f} s (CPU {self.worst_cpu:.2f} s), bound '
                                          f'{bound:.2f} s')
        self.assertEqual(self.net.sync, [])             # never waited on the link: the hard part of the test
        self.assertEqual(self.net.waited, 0.0)


class TestWithoutQueryAsync(_Base):
    """ counter-check: a client without query_async reads as before (waits, the navigation full at once) """
    with_async = False

    def test_old_way(self):
        win, took = self.open()
        self.assertEqual(self.net.sync.count('stats.describe'), N_PROVIDERS)
        self.assertGreater(took, RTT * N_PROVIDERS * 0.9)
        self.assertFalse(win._nav_loading)
        self.assertIn('prov03:rtt', win._nav.get_children('prov03'))


class TestPollWithoutAsync(unittest.TestCase):
    """ audit 122 B6: the fall-back way asks waiting stats.cached of one poll only within SYNC_BUDGET_S, not one per
    open request. KOORDINATION R79 (Testwache P147 StatWindowTimes): one per poll made the first picture 270-540 ms
    slower locally - fast answers all go in one poll again, a slow line stays at one per poll """

    def hub(self, ask_s):
        from gui.plots.statistic import facade_hub as fh
        asked = []
        wall = SimpleNamespace(t=50.0)

        class Ui:
            def query(self, name, **args):
                asked.append(name)
                wall.t += ask_s                 # the time one waiting ask takes
                return {'value': None, 'pending': True}
        clock = SimpleNamespace(t=1000.0)
        patcher = mock.patch.object(fh, '_wall', lambda: wall.t)
        patcher.start()
        self.addCleanup(patcher.stop)
        hub = fh.FacadeHub(Ui(), clock=lambda: clock.t)
        for n in range(3):
            hub.cached('route_detail', f'p{n}', callback=lambda v: None, n=n)
        asked.clear()
        return hub, asked, clock

    def test_slow_line_one_wait_per_poll(self):
        hub, asked, clock = self.hub(0.1)
        clock.t += 1.0
        hub.poll()
        self.assertEqual(asked, ['stats.cached'])
        clock.t += 1.0
        hub.poll()
        self.assertEqual(len(asked), 2)

    def test_counter_check_fast_answers_in_one_poll(self):
        hub, asked, clock = self.hub(0.001)
        clock.t += 1.0
        hub.poll()
        self.assertEqual(asked, ['stats.cached'] * 3)       # before (one per poll): 1 - 200 ms more for a view


class TestLoadDiag(unittest.TestCase):
    def test_lines(self):
        from gui.plots.statistic import load_diag as ld
        clock = SimpleNamespace(t=10.0)
        log = mock.Mock()
        diag = ld.LoadDiag(clock=lambda: clock.t, log=log)
        diag.nav(3)
        log.info.assert_not_called()
        clock.t += 0.4
        diag.nav(0)
        self.assertIn('navigation complete 0.4 s', log.info.call_args[0][0])
        diag.started('prov00/rtt', 2)
        diag.result('prov00/rtt', 0.01)
        clock.t += 0.5
        diag.result('prov00/rtt', 0.02)
        line = log.info.call_args[0][0]
        self.assertIn('prov00/rtt: 2 results in 0.5 s, drawn in 30 ms (longest 20 ms)', line)
        log.log.assert_not_called()
        diag.started('prov00/rtt', 1)
        clock.t += ld.SLOW_LOAD_S
        diag.result('prov00/rtt', 0.0)
        self.assertIn('slow', log.log.call_args[0][1])
        self.assertEqual(log.info.call_count, 2)                 # INFO once per view

    def test_never_raises(self):
        from gui.plots.statistic import load_diag as ld
        diag = ld.LoadDiag(log=mock.Mock())
        diag.started(None, 'x')
        diag.result('nothing', 'x')


if __name__ == '__main__':
    unittest.main()
