"""Statistics window, area "events" (PRIO 71 A4) under xvfb: the APRS-IS connection history of the provider
'aprs' shows up in the timeline (texts filled in, warn by default, info only with the switch)."""
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25aprs.aprs_stat_provider import APRSStatProvider
from core.statistics.hub import StatisticsHub
from stats_facade_fake import stats_facade

NOW = time.time()
HISTORY = [(NOW - 3600, 'ais_up'), (NOW - 1800, 'ais_lost'), (NOW - 1700, 'ais_connect_fail'),
           (NOW - 900, 'ais_watchdog'), (NOW - 600, 'ais_up')]


class TestAprsEventsInTimeline(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        patcher = mock.patch.object(StatisticsHub, 'notice_counts', staticmethod(lambda: (0, 0)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hub = StatisticsHub(None, factories=())
        db = SimpleNamespace(aprsWX_get_data_f_call=lambda *a, **kw: [])     # provider is available with a DB
        self.hub.register(APRSStatProvider(get_db=lambda: db, get_ais_events=lambda: list(HISTORY)))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_PH_mainGUI=lambda: core,
                                        get_ui_client=lambda: stats_facade(core))
        from gui.plots.statistic.model import AUDIT
        from gui.plots.statistic.window import StatWindow
        self.win = StatWindow(self.root_win)
        self.assertTrue(self.win.model.select(AUDIT))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and self.win._audit_data is not None))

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

    def rows(self):
        tree = self.win._audit_list.tree.tree
        return [tuple(str(v) for v in tree.item(iid, 'values')) for iid in tree.get_children()]

    def test_warn_events_with_texts(self):
        s = self.win._getTabStr
        texts = [r[3] for r in self.rows()]
        self.assertEqual(texts, [s('stat_e_aprs_ais_watchdog'), s('stat_e_aprs_ais_connect_fail'),
                                 s('stat_e_aprs_ais_lost')])
        self.assertNotIn('{', ''.join(texts))

    def test_info_switch_shows_connected(self):
        self.win._sev_vars['info'].set(True)
        self.win._audit_sev_toggled()
        self.root.update()
        self.assertEqual(len(self.rows()), 5)
        self.assertIn(self.win._getTabStr('stat_e_aprs_ais_up'), [r[3] for r in self.rows()])


if __name__ == '__main__':
    unittest.main()
