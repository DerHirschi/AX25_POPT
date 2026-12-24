"""Statistics window with the REAL routing provider (core/routing/stat_provider.py, DEV-NetRom) under xvfb:
acceptance test for spec statistics_provider.txt section 7 (review KOORDINATION>STATISTIK-24 / NETROM-56).
Skipped while the provider is not in the tree (it comes from feature/netrom). Data: a temporary data/routing
folder with R3 hour records and events, invented calls (B-0041)."""
import importlib.util
import json
import os
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from datetime import datetime
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade

HAVE_PROVIDER = importlib.util.find_spec('core.routing.stat_provider') is not None
BASE = datetime(2026, 12, 18, 10, 0).timestamp()        # two local hours: 10:00 and 11:00


def _hour(t, rtt=None, rtt_h=None, link_min=None, links=None, his_q=None):
    return dict(t=t, end=t + 3600, hour=time.strftime('%Y-%m-%d %H', time.localtime(t)), partial=False,
                nodes=10, counts={}, links=links or {}, link_min=link_min or {}, rtt=rtt or {},
                rtt_h=rtt_h or {}, his_q=his_q or {})


class _Engine:
    def __init__(self, history, peers):
        self.history = history
        self._peers = peers

    def want_snapshot(self, *parts):
        pass

    def latest_snapshot(self):
        return {'peers': self._peers}


@unittest.skipUnless(HAVE_PROVIDER, 'core/routing/stat_provider.py not in this tree (DEV-NetRom)')
class TestRoutingProviderInWindow(unittest.TestCase):
    def setUp(self):
        from core.routing.history import RoutingHistory, month_key
        from core.routing.stat_provider import RoutingStatProvider
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.dir = tempfile.mkdtemp()
        hours = [
            _hour(BASE, rtt={'MD1AAA': [60, 2, 40, 20]}, rtt_h={'MD1AAA': [0, 1, 0, 1, 0, 0, 0, 0]},
                  link_min={'MD1AAA': [60, 60], 'MD2BBB': [30, 60]}, links={'MD1AAA': {'rtt': 1}},
                  his_q={'MD1AAA': [5, 9]}),
            _hour(BASE + 3600, rtt={'MD1AAA': [100, 1, 100, 100], 'MD2BBB': [30, 3, 10, 5]},
                  rtt_h={'MD1AAA': [0, 0, 0, 0, 1, 0, 0, 0], 'MD2BBB': [3, 0, 0, 0, 0, 0, 0, 0]},
                  link_min={'MD1AAA': [60, 60], 'MD2BBB': [60, 60]}),
        ]
        with open(os.path.join(self.dir, f'hours_{month_key(BASE)}.jsonl'), 'w', encoding='utf-8') as file:
            file.write(''.join(json.dumps(r) + '\n' for r in hours))
        events = [dict(t=BASE + 100, k='link', x='MD2BBB port 1 down', l='MD2BBB'),
                  dict(t=BASE + 300, k='rtt', x='MD1AAA: L3RTT timeout -> link reset', l='MD1AAA')]
        with open(os.path.join(self.dir, f'events_{month_key(BASE)}.jsonl'), 'w', encoding='utf-8') as file:
            file.write(''.join(json.dumps(e) + '\n' for e in events))
        peers = [dict(call='MD1AAA', alias='AAA', port_id=0, type_name='INP', link_state='up', last_rtt=25,
                      quality=200, my_quality=12, his_quality=8, internal=False),
                 dict(call='MD2BBB', alias='', port_id=1, type_name='TNN', link_state='down', last_rtt=0,
                      quality=0, my_quality=0, his_quality=0, internal=False),
                 dict(call='MD3LOC', alias='', port_id=-1, type_name='L', link_state='up', internal=True)]
        engine = _Engine(RoutingHistory(self.dir), peers)
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(RoutingStatProvider(get_engine=lambda: engine, clock=lambda: BASE + 7200))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)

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

    def open(self, panel_type):
        """open the first view of 'routing' with a panel of this type; returns (view id, widgets)"""
        views = self.win.model.describe('routing')['views']
        view = next(v for v in views if any(p['type'] == panel_type for p in v['panels']))
        self.assertTrue(self.win.model.select('routing', view['id']))
        self.win.model.set_range(BASE, BASE + 7200)
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._entity_list), view['id'])
        self.assertTrue(self.pump(lambda: self.win._pending == 0), view['id'])
        return view, self.win._widgets

    def test_links_in_selection_bar_worst_first(self):
        self.open('timeseries')
        self.assertEqual([e.id for e in self.win._entity_list], ['MD1AAA', 'MD2BBB'])   # internal L link left out

    def test_rtt_one_line_per_link_band_and_marks(self):
        view, widgets = self.open('timeseries')
        idx, panel = next((i, p) for i, p in enumerate(view['panels'])
                          if p['type'] == 'timeseries' and 'rtt_mean' in p['refs'])
        self.assertTrue(panel['options'].get('by_entity'), panel)
        self.assertTrue(panel['options'].get('events'), panel)
        chart = widgets[idx]
        ax = chart.fig.axes[0]
        labels = [ln.get_label() for ln in ax.get_lines() if not ln.get_label().startswith('_')]
        self.assertTrue({'AAA', 'MD1AAA'} & set(labels) or any('MD1AAA' in lb for lb in labels), labels)
        self.assertGreaterEqual(len(ax.collections), 1)                    # vmin/vmax band (2 links)
        self.assertEqual(sorted(e for _pos, _k, e in chart.marks), ['MD1AAA', 'MD2BBB'])
        texts = [t.get_text() for t in ax.texts]
        self.assertNotIn(self.win._getTabStr('stat_win_no_data'), texts)

    def test_profile_of_one_link(self):
        view, widgets = self.open('heatmap')
        idx = next(i for i, p in enumerate(view['panels']) if p['type'] == 'heatmap')
        self.assertTrue(view['panels'][idx]['options'].get('single_entity'))
        chart = widgets[idx]
        self.assertIn('MD1AAA', chart.fig.axes[0].get_title())
        self.assertTrue([v for row in chart.matrix for v in row if v is not None])

    def test_histogram_entities_as_rows_classes_as_columns(self):
        view, widgets = self.open('histogram')
        idx = next(i for i, p in enumerate(view['panels']) if p['type'] == 'histogram')
        ax = widgets[idx].fig.axes[0]
        ticks = [t.get_text() for t in ax.get_xticklabels()]
        self.assertEqual(len(ticks), 8, ticks)                              # 8 R3 classes as columns
        self.assertTrue(ax.patches)


if __name__ == '__main__':
    unittest.main()
