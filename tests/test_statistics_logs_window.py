"""Statistics window with the log provider (PRIO 71 A2) under xvfb: the 'logs' area draws, the events area
lists the cleaned log lines and says from when the log data are complete. Invented texts only."""
import logging
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.statistics.hub import StatisticsHub
from core.statistics.log_provider import LogProvider
from core.statistics.log_ring import LogRing
from stats_facade_fake import stats_facade

NOW = time.time()


def _record(name, level, msg, ts):
    rec = logging.LogRecord(name, level, __file__, 1, msg, (), None)
    rec.created = ts
    return rec


class TestLogsInWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.ring = LogRing(mask_host=lambda host: 'host-abc123')
        self.ring.started = NOW - 1800
        self.ring.handle(_record('PoPT', logging.WARNING, 'AXIP from 192.0.2.3 pw=Geheim123', NOW - 600))
        self.ring.handle(_record('BBS', logging.ERROR, 'forward to MD1AAA failed', NOW - 60))
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(LogProvider(lambda: self.ring))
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

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_logs_area_draws(self):
        self.assertTrue(self.win._nav.exists('logs'))
        self.assertTrue(self.win.model.select('logs', 'logs'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        tiles = self.win._widgets[0].tiles
        self.assertEqual((tiles[('logs', 'warn')], tiles[('logs', 'alarm')]), ('1', '1'))
        tree = self.win._widgets[2].tree.tree
        self.assertEqual(len(tree.get_children()), 2)                  # BBS, PoPT (WEB-76: no total)

    def test_events_area_lists_cleaned_lines(self):
        from gui.plots.statistic.model import AUDIT
        self.assertTrue(self.win.model.select(AUDIT))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._audit_data is not None))
        tree = self.win._audit_list.tree.tree
        texts = [str(tree.item(i, 'values')[3]) for i in tree.get_children()]
        self.assertEqual(len(texts), 2)
        self.assertTrue(texts[0].startswith('BBS ERROR: forward to MD1AAA failed'))
        self.assertNotIn('Geheim123', ' '.join(texts))
        self.assertNotIn('192.0.2.3', ' '.join(texts))
        self.assertIn('host-abc123', texts[1])
        self.assertTrue(self.win._since_lbl.cget('text'))              # logs only since start


if __name__ == '__main__':
    unittest.main()
