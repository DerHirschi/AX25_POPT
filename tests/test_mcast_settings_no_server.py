import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > MCast without a running MCast server (KOORDINATION>CONFIG-78): the page says so instead of raising
PoPTModulError, which the settings navigation does not catch; nothing is saved. Counter-check: with a server the
page is the full editor and no hint is shown.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx."""
import os
import unittest
from tkinter import ttk
from unittest.mock import MagicMock

from log_assert import assert_no_logs
from settings_fake import settings_owner as core_owner
from tests.display_ok import display_ok


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def page(self, owner):
        from gui.settings.guiMCastSettings import MulticastSettings
        nb = ttk.Notebook(self.root)
        self.addCleanup(nb.destroy)
        return MulticastSettings(nb, owner)


class NoServerPageTest(_Tk):
    def test_no_server_shows_hint(self):
        import ax25.ax25_ports.mcast_ui_port  # noqa: F401  (registers mcast.*)
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        with assert_no_logs(self, 'PoPT'):
            page = self.page(core_owner(get_mcast_server=lambda: None))
            self.assertFalse(page.save_config())
            page.reinit_MCastGui()
            text = get_strTab('stat_mcast_inactive', POPT_CFG.get_guiCFG_language())
            self.assertEqual(page._hint.cget('text'), text)
            page.destroy_win()

    def test_no_core_shows_no_server(self):
        from fnc.str_fnc import get_strTab
        from cfg.popt_config import POPT_CFG
        owner = MagicMock(ui_client=None, ui_collector=None)
        with assert_no_logs(self, 'PoPT'):
            page = self.page(owner)
        self.assertTrue(page._no_server)
        self.assertEqual(page._hint.cget('text'),
                         get_strTab('stat_mcast_no_server', POPT_CFG.get_guiCFG_language()))
        self.assertFalse(page.save_config())

    def test_counter_check_with_server_no_hint(self):
        from test_gui_mcast_settings_fit import owner
        page = self.page(owner())
        self.assertFalse(page._no_server)
        self.assertFalse(hasattr(page, '_hint'))
        self.assertGreater(len(page.winfo_children()), 1)


if __name__ == '__main__':
    unittest.main()
