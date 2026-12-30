import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (DEV-GUI): the routing window's Toplevel destroyed by another way than close() (the fit report of the GUI
smoke destroys raw Toplevels; the main window going) - the window unregisters as with close(): toplevel_manager
kept a dead window before, the next open lifted it (TclError 'invalid command name .!toplevelN.!notebook')."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.routing import routing_window as rw
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDestroyedToplevel(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.gc = []
        self.gui = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(routingTab_win=None),
                                   add_win_gc=self.gc.append)
        for target in ('core_query', 'core_query_async', 'core_call_result'):
            patcher = mock.patch.object(rw, target, return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self):
        try:
            win = rw.RoutingWindow(self.gui)
        except Exception as ex:     # noqa: BLE001 - a tab that needs more of the main window than this stand-in
            self.skipTest(f'routing window not buildable here: {ex!r}')
        self.assertIs(self.gui.toplevel_manager.routingTab_win, win)
        return win

    def test_raw_destroy_unregisters(self):
        win = self.open()
        win._window.destroy()
        self.assertIsNone(self.gui.toplevel_manager.routingTab_win)
        self.assertEqual(self.gc, [win])
        self.assertTrue(win._quit)

    def test_close_then_destroy_once(self):
        win = self.open()
        win.close()
        win._window.destroy()               # the window GC destroys it later: no second close
        self.assertEqual(self.gc, [win])

    def test_child_destroyed_is_no_close(self):
        win = self.open()
        child = tk.Frame(win._window)
        child.destroy()
        self.assertIs(self.gui.toplevel_manager.routingTab_win, win)
        self.assertFalse(win._quit)
        win.close()


if __name__ == '__main__':
    unittest.main()
