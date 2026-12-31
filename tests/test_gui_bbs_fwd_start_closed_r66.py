"""R66 (GUI-2>BBS-12 find 1): "start forward" with the core gone. The window's UiClient is closed (core gone, link
lost): client.subscribe raised RuntimeError('<client>: closed') out of the Tk callback of the forward queue
window and the dialog. Now nothing is sent, the status line / the dialog says "no connection to the core", and a
later start with the core back works. Through the facade (FacadeWorld, the real UiClient). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui import guiBBS_fwd_start as fs
from bbs_facade_world import FacadeWorld
from tests.display_ok import display_ok


def s_de(key):
    return get_strTab(key, 0)


class TestText(unittest.TestCase):
    def test_no_core_text_in_every_language(self):
        self.assertEqual(fs.result_text(None, s_de), s_de(fs.NO_CORE))
        for lang in range(len(LANG_IND)):
            text = get_strTab(fs.NO_CORE, lang)
            self.assertTrue(text and text != fs.NO_CORE, lang)
        self.assertNotEqual(s_de(fs.NO_CORE), s_de('bbs_fwd_now_none'))


class TestStartWatch(unittest.TestCase):
    def test_closed_client_sends_nothing_and_says_so(self):
        client = mock.MagicMock()
        client.subscribe.side_effect = RuntimeError('local1: closed')
        widget, owner, got = mock.MagicMock(), object(), []
        with mock.patch.object(fs.ui_access, 'client_of', return_value=client), \
                mock.patch.object(fs.ui_access, 'core_call_try') as call:       # R71: with the reason
            watch = fs.StartWatch(widget, owner)
            self.assertFalse(watch.start(['MD2BBS'], got.append))
            call.assert_not_called()
            self.assertEqual(got, [None])
            # the core is back: the next start subscribes and sends
            client.subscribe.side_effect = None
            call.return_value = (7, '')
            self.assertTrue(watch.start(['MD2BBS'], got.append))
        call.assert_called_once_with(owner, 'bbs.fwd_start', call='MD2BBS')

    def test_no_client_at_all(self):
        got = []
        with mock.patch.object(fs.ui_access, 'client_of', return_value=None):
            self.assertFalse(fs.StartWatch(mock.MagicMock(), object()).start(['MD2BBS'], got.append))
        self.assertEqual(got, [None])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.bbs = mock.MagicMock()
        self.bbs.get_fwd_partner_calls.return_value = ['MD2BBS', 'MD3BBS']
        self.bbs.get_fwdCfg.return_value = {}
        self.bbs.get_fwdPort_vars.return_value = {}
        self.bbs.get_bbsQ_vars.return_value = {}
        self.bbs.get_active_fwd_q_tab.return_value = []
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.world = FacadeWorld(self, self.bbs)

    def test_queue_window_start_with_the_core_gone(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=self.world.client)
        win = BBS_fwd_Q(root_win)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        self.world.client.close()                   # the core is gone
        win._selected_bbs = ['MD2BBS']
        win._do_fwd()                               # raised RuntimeError('...: closed')
        self.assertEqual(win.fwd_info.cget('text'), s_de(fs.NO_CORE))
        self.world.pump()
        self.bbs.fwd_start.assert_not_called()
        win._close()                                # and closes without a traceback

    def test_dialog_start_with_the_core_gone(self):
        dlg = fs.FwdStartDialog(self.root, self.world.owner())
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        self.world.client.close()
        dlg._start()                                # raised RuntimeError('...: closed')
        self.assertEqual(dlg.result_label.cget('text'), s_de(fs.NO_CORE))
        self.assertTrue(dlg.winfo_exists())
        dlg.destroy()


if __name__ == '__main__':
    unittest.main()
