"""R50 (GUI part of BBS-83): "start forward" shows why a forward did not start. The BBS answers per partner
(ok, string key, fwd_start / fwd_start_all); the dialog and the forward queue window show one line per reason,
no message box per partner. Invented calls only (MD<n>BBS)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui import guiBBS_fwd_start as fs
from gui.guiMain import ui_access
from bbs_facade_world import FacadeWorld
from tests.display_ok import display_ok

RESULTS = {'MD2BBS': (True, BBS.FWD_START_OK), 'MD4BBS': (True, BBS.FWD_START_OK),
           'MD3BBS': (False, BBS.FWD_START_RUNNING), 'MD5BBS': (False, BBS.FWD_START_CONNECTED)}


def s_de(key):
    return get_strTab(key, 0)


class TestText(unittest.TestCase):
    def test_one_line_per_reason_started_first(self):
        lines = fs.result_text(RESULTS, s_de).split('\n')
        self.assertEqual(lines[0], f"{s_de('bbs_fwd_start_ok')}: MD2BBS, MD4BBS")
        self.assertEqual(sorted(lines[1:]), sorted([f"{s_de('bbs_fwd_start_running')}: MD3BBS",
                                                    f"{s_de('bbs_fwd_start_connected')}: MD5BBS"]))

    def test_single_partner_and_none(self):
        self.assertEqual(fs.result_text({'MD3BBS': (False, BBS.FWD_START_NO_CONNECT)}, s_de),
                         f"{s_de('bbs_fwd_start_no_connect')}: MD3BBS")
        self.assertEqual(fs.result_text({}, s_de), s_de('bbs_fwd_now_none'))

    def test_every_reason_has_a_text_in_every_language(self):
        keys = [v for k, v in vars(BBS).items() if k.startswith('FWD_START_')]
        self.assertEqual(len(keys), 6)
        for key in keys:
            for lang in range(11):
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (key, lang))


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
        self.bbs.fwd_start_all.return_value = dict(RESULTS)
        self.bbs.fwd_start.side_effect = lambda call: RESULTS[call]
        self.bbs.get_fwdPort_vars.return_value = {}
        self.bbs.get_bbsQ_vars.return_value = {}
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0),
                      mock.patch('tests.bbs_fwdq_window.FwdQWindow.tasker', lambda _self: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_dialog_shows_the_answer_and_stays(self):
        world = FacadeWorld(self, self.bbs)         # Fern-GUI S2 order 6: through the facade
        dlg = fs.FwdStartDialog(self.root, world.owner())
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        dlg._list.selection_set(1)
        dlg._picked()
        dlg._start()
        world.pump()
        dlg._wait()
        self.assertTrue(dlg.winfo_exists(), 'the dialog stays open so the answer can be read')
        self.assertEqual(dlg.result_label.cget('text'), f"{s_de('bbs_fwd_start_running')}: MD3BBS")
        self.assertEqual(dlg._close_btn.cget('text'), s_de('close'))

    def queue_win(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        self.bbs.get_fwd_partner_calls.return_value = sorted(RESULTS)
        self.world = FacadeWorld(self, self.bbs)        # S2 order 6: the queue window through the facade
        # PRIO 98 (R71): no collector - the stand-in goes the old way (a MagicMock collector would look like one that
        # polls but never deliver; the async way: tests/test_gui_bbs_fwd_start_async_r71.py)
        root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=self.world.client, ui_collector=None)
        for attr in ui_access.ROOT_ATTRS:               # nor one under a root attribute MagicMock would make up
            setattr(root_win, attr, None)
        win = BBS_fwd_Q(root_win)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        return win

    def test_queue_window_start_buttons_show_the_answer(self):
        win = self.queue_win()
        def answer():
            self.world.pump()
            win._start_watch.poll()

        win._selected_bbs = []
        win._do_fwd()                                   # nothing selected: all partners
        answer()
        self.assertEqual(sorted(c.args[0] for c in self.bbs.fwd_start.call_args_list), sorted(RESULTS))
        self.assertIn(f"{s_de('bbs_fwd_start_connected')}: MD5BBS", win.fwd_info.cget('text'))
        self.assertEqual(win.fwd_info.cget('text').count('   ·   '), 2)      # one status line, three reasons
        win._selected_bbs = ['MD3BBS']
        win._do_fwd()
        answer()
        self.assertEqual(win.fwd_info.cget('text'), f"{s_de('bbs_fwd_start_running')}: MD3BBS")
        with mock.patch.object(type(win), '_get_bbs_tab', lambda _self: 'MD2BBS'):
            win._do_fwd_to()
        answer()
        self.assertEqual(win.fwd_info.cget('text'), f"{s_de('bbs_fwd_start_ok')}: MD2BBS")
        self.bbs.start_autoFwd.assert_not_called()          # the old calls threw the answer away
        self.bbs.start_man_autoFwd.assert_not_called()


if __name__ == '__main__':
    unittest.main()
