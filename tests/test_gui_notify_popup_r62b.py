"""R62b (Fern-GUI S2): the notification popup asks the core with the command notify.popup_take (admin) - on the
real way of the main window: its client and collector, the core's round, the answer drained in the Tk thread. The
tasker gets the main window object (it carries the client), the popup opens on its Tk root main_win; a bare Tk root
finds no client, nothing is sent. Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import os
import tkinter as tk
import unittest
from types import SimpleNamespace

import core.notify.notify_ui_port  # noqa: F401  (registers notify.*)
from core.notify import popup
from gui import guiNotifyPopup as gp
from gui.guiMain.ui_events_tk import TkUiCollector
from tests.test_gui_main_s2_side_alarm import World
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestPopupOverTheCore(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        popup.reset()
        self.addCleanup(popup.reset)
        gp._win = None
        gp._busy.update(job=0, ticks=0)
        self.world = World(self)
        self.col = TkUiCollector(SimpleNamespace(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.gui = SimpleNamespace(ui_client=self.world.client, ui_collector=self.col, main_win=self.root)

    def round(self):
        self.world.pump()
        self.col.drain()
        self.root.update()

    def test_a_message_reaches_the_window(self):
        popup.put('MD1XYZ: link lost')
        gp.tasker(self.gui)
        self.round()
        self.assertIsNotNone(gp._win)
        self.assertTrue(gp._win.winfo_exists())
        self.assertEqual(str(gp._win.master), str(self.root))
        self.assertEqual(popup.take(), [])                  # taken by the core's command
        self.assertEqual(gp._busy['job'], 0)                # the answer ended the wait: the next tick asks again

    def test_nothing_waiting_no_window(self):
        gp.tasker(self.gui)
        self.round()
        self.assertIsNone(gp._win)

    def test_a_bare_tk_root_finds_no_client(self):
        """ the tasker of the diff got main_win: no client there, nothing sent, no popup ever """
        popup.put('MD1XYZ: link lost')
        with self.assertLogs('PoPT', level='WARNING'):
            gp.tasker(self.root)
        self.round()
        self.assertIsNone(gp._win)

    def test_the_main_tasker_hands_over_the_main_window(self):
        from gui.guiMain import guiMain_Tasker
        src = inspect.getsource(guiMain_Tasker)
        self.assertIn('self.add_tasker_q(guiNotifyPopup.tasker, self._gui_root)', src)
        self.assertNotIn('guiNotifyPopup.tasker, self._gui_root.main_win', src)


if __name__ == '__main__':
    unittest.main()
