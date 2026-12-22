"""Route audit window (PRIO 73 R1) under xvfb with the real 'ax25_routes' provider on a stand-in MH list:
navigation, tiles, route table, chain of the chosen route, CSV without calls. Invented calls only."""
import os
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics.hub import StatisticsHub
from tests.test_route_audit import FakeMH, provider


class TestRouteAuditWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core)
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def open_area(self):
        self.win._nav.selection_set('ax25_routes')
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._rows))

    def table(self):
        tree = self.win._table.tree
        return [tuple(str(v) for v in tree.item(i, 'values')) for i in tree.get_children()]

    def test_overview_tiles(self):
        self.assertEqual(self.win._nav.get_children(''), ('overview', 'ax25_routes'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._tiles.tiles))
        self.assertEqual(self.win._tiles.tiles[('ax25_routes', 'routes')], '4')

    def test_table_chain_and_detail(self):
        self.open_area()
        rows = self.table()
        self.assertEqual(len(rows), 4)
        idx = next(i for i, r in enumerate(self.win._rows) if r[2] == ['MD8DIG', 'MD9DIG'])
        self.assertIn(('MD1AAA', 'MD8DIG > MD9DIG', '1 KISS1'), [r[:3] for r in rows])
        self.win._table.tree.selection_set(str(idx))
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._chain.winfo_children()))
        labels = [w.cget('text') for w in self.win._chain.winfo_children()]
        self.assertEqual([t for t in labels if t.strip() != '─'],
                         [self.win._getTabStr('ra_me'), 'MD8DIG', 'MD9DIG', 'MD1AAA'])
        self.assertEqual(len(self.win._detail.tree.get_children()), 3)

    def test_filter_and_export_without_calls(self):
        self.open_area()
        self.win._search_var.set('MD7')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 1))
        self.win._search_var.set('')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 4))
        path = os.path.join(tempfile.mkdtemp(), 'routes.csv')
        with mock.patch('gui.route_audit.window.filedialog.asksaveasfilename', return_value=path):
            self.win._export()
        self.assertTrue(self.pump(lambda: os.path.exists(path) and os.path.getsize(path) > 0, timeout=5))
        time.sleep(0.2)
        with open(path, encoding='utf-8') as file:
            text = file.read()
        self.assertEqual(len(text.splitlines()), 5)
        self.assertNotIn('MD1AAA', text)
        self.assertIn('Station 1', text)

    def test_close_removes_traces(self):
        # B-0369: a trace left behind holds the closed window in a Tcl cycle
        variables = (self.win._port_var, self.win._search_var)
        self.assertTrue(all(v.trace_info() for v in variables))
        self.win.destroy_win()
        self.assertEqual([v.trace_info() for v in variables], [[], []])
        self.win.destroy_win = lambda: None          # tearDown closes again


if __name__ == '__main__':
    unittest.main()
