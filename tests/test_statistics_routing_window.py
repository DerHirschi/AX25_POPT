"""Statistics window (S5, spec statistics_provider.txt section 7) with the REAL routing provider
(core/routing/stat_provider.py) over a temporary data/routing folder: link selection in the
provider's order, one line per link with a min..max band, event marks, the daily profile of one
link and the round trip class histogram. Review NETROM-56, together with DEV-Statistik.
Skipped while the window has no entity selection (before DEV-Statistik S5)."""
import json
import os
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.routing.history import RoutingHistory, hour_start, month_key
from core.routing.stat_provider import CLASS_LABELS, RoutingStatProvider
from core.statistics.hub import StatisticsHub

LINKS = ['MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD', 'MD5EEE', 'MD6FFF', 'MD7GGG']     # invented (B-0041)
HOURS = 30


def _write_history(path: str, now: float):
    """HOURS hour records up to now: link i has a mean of (7 - i) * 100 ms (MD1AAA worst)."""
    first = hour_start(now) - (HOURS - 1) * 3600
    files = {}
    for h in range(HOURS):
        t = first + h * 3600
        rtt, rtt_h, link_min = {}, {}, {}
        for i, link in enumerate(LINKS):
            mean = (7 - i) * 10                                   # 10 ms
            rtt[link] = [3 * mean, 3, mean + 5, mean - 5]
            hist = [0] * 8
            hist[min(7, i)] = 3
            rtt_h[link] = hist
            link_min[link] = [60, 60]
        rec = dict(t=t, end=t + 3600, hour=time.strftime('%Y-%m-%d %H', time.localtime(t)), partial=False,
                   nodes=10, counts={}, links={}, link_min=link_min, rtt=rtt, rtt_h=rtt_h, his_q={})
        files.setdefault(f'hours_{month_key(t)}.jsonl', []).append(rec)
    mid = now - 6 * 3600
    files.setdefault(f'events_{month_key(mid)}.jsonl', []).extend([
        dict(t=mid, k='link', x='MD1AAA port 0 down', l='MD1AAA'),
        dict(t=mid + 60, k='rtt', x='MD7GGG: L3RTT timeout -> link reset', l='MD7GGG')])
    for name, items in files.items():
        with open(os.path.join(path, name), 'a', encoding='utf-8') as file:
            for item in items:
                file.write(json.dumps(item) + '\n')


class _Engine:
    def __init__(self, history):
        self.history = history

    def want_snapshot(self, *parts):
        pass

    def latest_snapshot(self):
        return {'peers': [dict(call=c, alias='', port_id=0, type_name='INP', link_state='up', last_rtt=20)
                          for c in LINKS]}


class TestRoutingProviderInWindow(unittest.TestCase):
    def setUp(self):
        from gui.plots.statistic import window as win_mod
        if not hasattr(win_mod.StatWindow, '_selected_entities'):
            self.skipTest('statistics window without entity selection (DEV-Statistik S5 not merged)')
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.dir = tempfile.mkdtemp()
        _write_history(self.dir, time.time())
        self.prov = RoutingStatProvider(get_engine=lambda: _Engine(RoutingHistory(self.dir)))
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(self.prov)
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core)
        self.win = win_mod.StatWindow(root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()
        if hasattr(self, 'dir'):
            shutil.rmtree(self.dir, ignore_errors=True)

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def open(self, view):
        self.assertTrue(self.win.model.select('routing', view))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        return self.win._widgets

    def test_worst_five_preselected_with_lines_and_marks(self):
        widgets = self.open('rtt')
        self.assertEqual([e.id for e in self.win._entity_list], LINKS)            # highest mean first
        self.assertEqual([e for e, v in self.win._ent_vars.items() if v.get()], LINKS[:5])
        ax = widgets[0].fig.axes[0]
        self.assertEqual([ln.get_label() for ln in ax.get_lines() if ln.get_label() in LINKS], LINKS[:5])
        self.assertEqual([(k, e) for _pos, k, e in widgets[0].marks], [('link_down', 'MD1AAA')])

    def test_band_with_two_links(self):
        self.open('rtt')
        for link, var in self.win._ent_vars.items():
            var.set(link in ('MD1AAA', 'MD2BBB'))
        self.win._entities_toggled()
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(len(self.win._widgets[0].fig.axes[0].collections), 2)    # vmin..vmax per line

    def test_profile_single_link(self):
        widgets = self.open('profile')
        self.assertIn('MD1AAA', widgets[0].fig.axes[0].get_title())
        cells = [v for row in widgets[0].matrix for v in row if v is not None]
        self.assertTrue(cells)
        self.assertLessEqual(max(cells), 700.0 + 1e-6)                            # MD1AAA alone, a mean

    def test_histogram_classes(self):
        widgets = self.open('distribution')
        ax = widgets[0].fig.axes[0]
        self.assertEqual([t.get_text() for t in ax.get_xticklabels()], list(CLASS_LABELS))
        self.assertEqual(len(ax.patches), 5 * len(CLASS_LABELS))


if __name__ == '__main__':
    unittest.main()
