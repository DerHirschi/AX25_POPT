"""KOORDINATION>GUI-171: the Tk collector hands the event stats_ready(kind, provider) of DEV-Statistik to every open
window with a method stats_ready (first the WX window of DEV-APRS) - also a window opened by another window, never
one without the method, a window closed meanwhile is no error. Over the real UI event bus, published from another
thread and drained in the Tk thread. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.ui_port.events import UiEvents
from gui.guiMain import ui_events_tk as ue
from log_assert import assert_no_logs
from tests.display_ok import display_ok


class StatsWin(tk.Toplevel):
    def __init__(self, master, heard):
        super().__init__(master)
        self.heard = heard

    def stats_ready(self, kind, provider):
        self.heard.append((self, kind, provider))


class ClosedWin(tk.Toplevel):
    def stats_ready(self, kind, provider):
        raise tk.TclError('invalid command name ".!closedwin"')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestStatsReady(unittest.TestCase):
    def setUp(self):
        import test_bbs_settings_bs3 as _bs3
        self.root = _bs3._tk_root()
        self.addCleanup(self.root.destroy)
        self.events = UiEvents()
        self.col = ue.TkUiCollector(SimpleNamespace(main_win=self.root), self.events)
        self.addCleanup(self.col.close)

    def publish(self, **fields):
        t = threading.Thread(target=lambda: self.events.publish('stats_ready', **fields))
        t.start()
        t.join(5)
        self.col.drain()

    def test_every_window_with_the_method_hears_it(self):
        heard = []
        wx = StatsWin(self.root, heard)
        graph = StatsWin(wx, heard)                     # opened by the WX window
        tk.Toplevel(self.root)                          # no stats_ready: left alone
        ClosedWin(self.root)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.publish(kind='table', provider='aprs')
        self.assertEqual(sorted((w is wx, k, p) for w, k, p in heard),
                         [(False, 'table', 'aprs'), (True, 'table', 'aprs')])
        self.assertIn(graph, [w for w, _k, _p in heard])

    def test_without_windows_nothing_happens(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.publish(kind='series', provider='aprs')
        ue.TkUiCollector(SimpleNamespace(), UiEvents()).handle('stats_ready', {'kind': 'x', 'provider': 'y'})

    def test_widgets_inside_a_window_are_not_asked(self):
        heard = []
        win = tk.Toplevel(self.root)
        frame = tk.Frame(win)
        frame.stats_ready = lambda kind, provider: heard.append(kind)    # not a window: never called
        self.assertEqual(ue.open_toplevels(self.root), [win])
        self.publish(kind='table', provider='aprs')
        self.assertEqual(heard, [])


if __name__ == '__main__':
    unittest.main()
