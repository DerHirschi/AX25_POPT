import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 131 (KOORDINATION a): a failed query_async answer is never silent. The gate (gui/guiMain/async_gate) writes
one warning per query name and minute for every done(False, ...) to a live owner; the routing window says it in its
status line and in the network tab's count line, and clears it with the next snapshot shown.
Calls MD<n>xxx only.
"""
import os
import time
import unittest
from unittest import mock

from cfg.log_helpers import Throttle
from cfg.string_tab_routing import STR_TABLE_ROUTING
from gui.guiMain import async_gate
from log_assert import assert_no_logs
from tests.display_ok import display_ok


def entry(name, done):
    return async_gate._Entry(1, None, object(), 'k', name, {}, done)


class TestGateLogsFailure(unittest.TestCase):
    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle())     # a fresh throttle: no line held back
        p.start()
        self.addCleanup(p.stop)

    def test_failed_answer_logged_once_a_minute_per_name(self):
        got = []
        with self.assertLogs('PoPT', level='WARNING') as cm:
            async_gate.AsyncGate._call(entry('zz.p131_a', lambda *a: got.append(a)), False, 'timeout', None)
            async_gate.AsyncGate._call(entry('zz.p131_a', lambda *a: got.append(a)), False, 'timeout', None)
            async_gate.AsyncGate._call(entry('zz.p131_b', lambda *a: got.append(a)), False, 'x' * 500, None)
        lines = [line for line in cm.output if 'query_async' in line]
        self.assertEqual(len(lines), 2, lines)                          # zz.p131_a once, zz.p131_b once
        self.assertIn("'zz.p131_a' failed: timeout", lines[0])
        self.assertLess(len(lines[1]), async_gate.FAILED_TEXT_MAX + 120)
        self.assertEqual(len(got), 3)                                   # every done still called

    def test_ok_answer_writes_nothing(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            async_gate.AsyncGate._call(entry('zz.p131_c', lambda *a: None), True, '', {'x': 1})

    def test_gone_owner_writes_nothing(self):
        e = entry('zz.p131_d', lambda *a: None)
        e.owner = mock.Mock(winfo_exists=mock.Mock(return_value=0))
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(async_gate.AsyncGate._call(e, False, 'timeout', None), 0)


class Tab:
    parts, dirty = ('peers', 'nodes'), False

    def __init__(self):
        self.got, self.failed = [], []

    def update_snapshot(self, snap):
        self.got.append(snap)

    def query_failed(self, text):
        self.failed.append(text)


class TestWindowSaysFailure(unittest.TestCase):
    def window(self, tab):
        from gui.routing.routing_window import RoutingWindow
        win = RoutingWindow.__new__(RoutingWindow)
        win._quit = False
        win._getTabStr = lambda key: STR_TABLE_ROUTING[key][1]
        win.set_status = mock.Mock()
        win.visible_tab = lambda: tab
        win._tab_snap_time, win._pending_select = {}, {}
        win._snap_ticket = 1
        return win

    def test_failure_in_status_and_count_line_cleared_by_next_snapshot(self):
        tab = Tab()
        win = self.window(tab)
        win._snapshot_done(False, 'routing.snapshot: result too large (263148 bytes, at most 196608)', None)
        text = win.set_status.call_args[0][0]
        self.assertTrue(text.startswith('Query failed: routing.snapshot: result too large'), text)
        self.assertEqual(tab.failed, [text])
        win._snapshot_done(True, '', {'time': time.time(), 'parts': ['status', 'peers', 'nodes'], 'nodes': [], 'peers': []})
        self.assertEqual(len(tab.got), 1)
        self.assertEqual(win.set_status.call_args[0][0], '')            # cleared

    def test_snapshot_without_failure_leaves_status(self):
        tab = Tab()
        win = self.window(tab)
        win._snapshot_done(True, '', {'time': time.time(), 'parts': ['status', 'peers', 'nodes'], 'nodes': [], 'peers': []})
        win.set_status.assert_not_called()                              # e.g. rt_no_engine stays

    def test_text_in_all_languages(self):
        texts = STR_TABLE_ROUTING['rt_query_failed']
        self.assertEqual(len(texts), 11)
        for t in texts:
            self.assertIn('{reason}', t)
            self.assertEqual(t.format(reason='x').count('x'), 1)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestCountLine(unittest.TestCase):
    def test_count_line_short(self):
        import tkinter as tk
        from types import SimpleNamespace
        from gui.routing.tab_network import COUNT_FAILED_MAX, NetworkTab
        root = tk.Tk()
        self.addCleanup(root.destroy)
        with mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None):
            tab = NetworkTab(root, SimpleNamespace(own_station_calls=lambda: ['MD1ABC'], popt=None))
        tab.query_failed('Query failed: ' + 'y' * 200)
        shown = tab._count.cget('text')
        self.assertEqual(len(shown), COUNT_FAILED_MAX)
        self.assertTrue(shown.startswith('Query failed: y') and shown.endswith('…'))
        tab.query_failed('Query failed: timeout')
        self.assertEqual(tab._count.cget('text'), 'Query failed: timeout')


if __name__ == '__main__':
    unittest.main()
