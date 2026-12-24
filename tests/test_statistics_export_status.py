"""CSV export of the events area: the outcome shows in the status line of the statistics window
(CLEANUP>STATISTIK-12: a failed write was only logged in the export thread)."""
import os
import tempfile
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade


class TestExportStatus(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                   get_PH_mainGUI=lambda: core,
                                   get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(root_win)
        self.win._audit_chosen = []
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()
            self.tmp.cleanup()

    def export_to(self, path):
        with patch('gui.plots.statistic.window.filedialog.asksaveasfilename', return_value=path):
            self.win._audit_export()
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            self.root.update()
            text = str(self.win._status.cget('text'))
            if 'CSV' in text:
                return text
            time.sleep(0.05)
        return str(self.win._status.cget('text'))

    def test_saved(self):
        path = os.path.join(self.tmp.name, 'events.csv')
        text = self.export_to(path)
        self.assertTrue(os.path.exists(path))
        self.assertIn('events.csv', text)

    def test_failed_write_shows(self):
        path = os.path.join(self.tmp.name, 'missing', 'events.csv')        # folder does not exist
        with self.assertLogs('PoPT', 'ERROR'):
            text = self.export_to(path)
        self.assertIn(self.win._getTabStr('stat_export_failed').split('{')[0].strip(), text)
        self.assertFalse(os.path.exists(path))


if __name__ == '__main__':
    unittest.main()
