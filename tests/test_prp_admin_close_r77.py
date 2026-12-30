"""
R77 (KOORDINATION>PRP-79): after the PRP admin window was closed, the manager's 250 ms tasker kept calling it
(TclError 'bad window path name', ~94/min in the TestBBS log). Every way the window ends must take it out of
the ToplevelManager: Tk destroy, destroy_win, a tab whose on_close fails. Needs a display (xvfb-run).
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from tests.display_ok import display_ok

try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    raise unittest.SkipTest('tkinter fehlt')


@unittest.skipUnless(display_ok(), 'kein Display (xvfb-run benutzen)')
class AdminWindowLeavesManager(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'Tk nicht verfügbar: {ex}')
        self.root.withdraw()
        import prp.prp_ui_port  # noqa: F401  (registers the prp.* names)
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core, tasker_round
        from core.ui_port.queries import SNAPSHOTS
        snap = SNAPSHOTS['prp.station_states']
        refresh, snap.refresh_s = snap.refresh_s, 0.0
        self.addCleanup(setattr, snap, 'refresh_s', refresh)
        self.core = fake_core()
        self.core.get_all_connections = dict
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        tasker_round(self.core)
        self.manager = SimpleNamespace(prp_admin_win=None)
        self.gui_root = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        ui_client=LocalClient(self.core, role='admin'), channel_index=0,
                                        get_remote_monitor_pack_buffer=lambda: {})

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass        # already gone

    def _win(self):
        from gui.prp.admin.admin_window import PRPAdminWindow
        win = PRPAdminWindow(self.gui_root)
        self.root.update()
        self.assertIs(self.manager.prp_admin_win, win)
        win.tasker()                    # runs while open
        return win

    def test_tk_destroy_leaves_the_manager(self):
        win = self._win()
        win.destroy()                   # not destroy_win: before R77 the window stayed registered
        self.root.update()
        self.assertIsNone(self.manager.prp_admin_win)

    def test_destroy_win_leaves_the_manager(self):
        win = self._win()
        win.destroy_win()
        self.root.update()
        self.assertIsNone(self.manager.prp_admin_win)
        self.assertFalse(win.winfo_exists())

    def test_window_closes_even_if_a_tab_fails_to_close(self):
        win = self._win()
        win._tabs[0][0].on_close = mock.Mock(side_effect=RuntimeError('tab broken'))
        later = mock.Mock()
        win._tabs[-1][0].on_close = later
        with self.assertLogs('PoPT', level='ERROR') as logs:
            win.destroy_win()
        self.root.update()
        self.assertIn('tab broken', '\n'.join(logs.output))
        later.assert_called_once_with()     # the other tabs still get their close
        self.assertIsNone(self.manager.prp_admin_win)
        self.assertFalse(win.winfo_exists())

    def test_a_child_widget_destroyed_keeps_the_window_registered(self):
        win = self._win()
        tk.Label(win, text='x').destroy()
        self.root.update()
        self.assertIs(self.manager.prp_admin_win, win)

    def test_old_window_does_not_unregister_a_newer_one(self):
        win = self._win()
        newer = object()
        self.manager.prp_admin_win = newer
        win.destroy()
        self.root.update()
        self.assertIs(self.manager.prp_admin_win, newer)


if __name__ == '__main__':
    unittest.main()
