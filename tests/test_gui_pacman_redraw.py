"""Pacman review P2 (R58, KOORDINATION>GUI-186): a burst of live path events of the shown channel was a full
spring layout + draw_networkx per event in the Tk thread (measured on ws: 20 events with a 30 node table blocked
0.72-0.97 s, 20 layouts). update_plot_f_ch only marks the channel now: one redraw after REDRAW_MS, and the layout
runs again only when the drawn graph changed (afterwards: 1-2 ms for the 20 events, 1 layout)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

EDGES = {'edges': [['MD1OWN', 'MD2AAA', 2, 'digi', 1.0, 5.0, 1, True],
                   ['MD1OWN', 'MD3BBB', 2, 'digi', 1.0, 6.0, 1, True],
                   ['MD2AAA', 'MD4CCC', 2, 'dest', 1.0, 7.0, 1, True]]}


class TestRedraw(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.plots import guiLiveConnPath as lcp
        self.lcp = lcp
        self.row = None
        nb = ttk.Notebook(self.root)
        nb.pack()
        # PRIO 101 a: the edges from the core (here the snapshot read, no query_async), the path of the channel
        own = SimpleNamespace(get_stat_CFG_keys=lambda: ['MD1OWN'])
        for p in (mock.patch.object(lcp, 'mirror_of', return_value=own),
                  mock.patch.object(lcp, 'core_query_async', return_value=0),
                  mock.patch.object(lcp, 'snapshot_version', return_value=1),
                  mock.patch.object(lcp, 'snapshot', return_value=EDGES),
                  mock.patch.object(lcp, 'channel_snap', side_effect=lambda _o, _c: self.row)):
            p.start()
            self.addCleanup(p.stop)
        self.tab = lcp.LiveConnPath(SimpleNamespace(channel_index=1), nb)
        nb.add(self.tab, text='x')
        p = mock.patch.object(self.tab, '_visible', return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def on_path(self, *calls):
        self.row = {'my_call': 'MD1OWN', 'port_id': 2, 'path': [{'call': c} for c in calls]}

    def layouts(self):
        real = self.lcp.nx.spring_layout
        calls = []
        p = mock.patch.object(self.lcp.nx, 'spring_layout',
                              side_effect=lambda *a, **k: calls.append(1) or real(*a, **k))
        p.start()
        self.addCleanup(p.stop)
        return calls

    def test_burst_draws_once(self):
        calls = self.layouts()
        for n in range(20):
            self.tab.add_LivePath_plot_task((f'MD{n}XYZ', 1, 2, ['MD2AAA']))
        self.assertEqual(calls, [])                                     # nothing in the event itself
        self.assertIsNotNone(self.tab._redraw_job)
        self.tab._redraw()
        self.assertEqual(len(calls), 1)

    def test_one_timer_for_the_burst(self):
        with mock.patch.object(self.tab, 'after', return_value='after#1') as after:
            for _ in range(5):
                self.tab.update_plot_f_ch(1)
        after.assert_called_once_with(self.lcp.REDRAW_MS, self.tab._redraw)

    def test_same_graph_no_new_layout(self):
        calls = self.layouts()
        self.tab.update_plot_f_ch(1)
        self.tab._redraw()
        self.tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))           # nothing new learnt ...
        self.tab._redraw()
        n = len(calls)
        self.tab.update_plot_f_ch(1)                                    # ... nothing new: channel switch back
        self.tab._redraw()
        self.assertEqual(len(calls), n)
        self.tab._refresh_btn()                                         # new seed: drawn again
        self.assertEqual(len(calls), n + 1)

    def test_last_hop_change_is_drawn(self):
        calls = self.layouts()
        self.tab.update_plot_f_ch(1)
        self.tab._redraw()
        self.on_path('MD2AAA')
        self.tab.add_LivePath_plot_task(('MD2AAA', 1, 2, []))
        self.tab._redraw()
        self.row = None
        self.tab.resetHome_LivePath_plot_task(1)                        # the connection ended: no red path
        self.tab._redraw()
        self.assertEqual(len(calls), 3)

    def test_destroy_cancels_the_timer(self):
        self.tab.update_plot_f_ch(1)
        job = self.tab._redraw_job
        self.assertIsNotNone(job)
        with mock.patch.object(self.tab, 'after_cancel', wraps=self.tab.after_cancel) as cancel:
            self.tab.destroy()
        cancel.assert_called_once_with(job)
        self.assertIsNone(self.tab._redraw_job)

    def test_destroyed_tab_ignores_late_events(self):
        self.tab.destroy()
        self.tab.update_plot_f_ch(1)                                    # no TclError from after()
        self.assertIsNone(self.tab._redraw_job)


if __name__ == '__main__':
    unittest.main()
