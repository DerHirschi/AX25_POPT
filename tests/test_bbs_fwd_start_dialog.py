"""R34: menu PMS/BBS 'Start forward now ...' (action bbs_auto_fwd) with partner choice. Preselected: all
partners = the former 'Start AutoFWD'. Invented calls only (MD1BBS, MD2BBS, MD3BBS)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from cfg.string_tab import STR_TABLE
from gui.bbs_gui import guiBBS_fwd_start as fs
from gui.guiMain import menubar_model


def make_bbs(calls=('MD3BBS', 'MD2BBS')):
    bbs = mock.Mock()
    bbs.get_fwd_partner_calls.return_value = sorted(calls)
    return bbs


class TestStartLogic(unittest.TestCase):
    def test_all_partners_is_the_old_behaviour(self):
        bbs = make_bbs()
        self.assertEqual(fs.start_selected(bbs, True, ['MD2BBS']), 'all')
        bbs.start_man_autoFwd.assert_called_once_with()
        bbs.start_autoFwd.assert_not_called()

    def test_single_partners(self):
        bbs = make_bbs()
        self.assertEqual(fs.start_selected(bbs, False, ['MD2BBS', 'MD3BBS']), ['MD2BBS', 'MD3BBS'])
        self.assertEqual(bbs.start_autoFwd.call_args_list, [mock.call('MD2BBS'), mock.call('MD3BBS')])
        bbs.start_man_autoFwd.assert_not_called()

    def test_nothing_picked_means_all(self):
        bbs = make_bbs()
        self.assertEqual(fs.start_selected(bbs, False, []), 'all')
        bbs.start_man_autoFwd.assert_called_once_with()

    def test_partner_list_of_the_bbs(self):
        bbs = BBS.__new__(BBS)
        bbs._fwd_cfg = {'MD3BBS': {'port_id': 0}, 'MD2BBS': {'port_id': 1}, 'MD9OLD': {}}
        self.assertEqual(bbs.get_fwd_partner_calls(), ['MD2BBS', 'MD3BBS'])
        self.assertEqual(BBS.__new__(BBS).get_fwd_partner_calls(), [])
        broken = mock.Mock()
        broken.get_fwd_partner_calls.side_effect = RuntimeError('x')
        self.assertEqual(fs.partner_calls(broken), [])


class TestMenu(unittest.TestCase):
    def test_same_action_new_label(self):
        labels = {action: label for _head, label, action, _acc in menubar_model.entries()}
        self.assertEqual(labels['bbs_auto_fwd'], 'bbs_fwd_now')
        self.assertNotIn('start_auto_fwd', labels.values())
        self.assertEqual(STR_TABLE['bbs_fwd_now'][:2], ('Forward jetzt starten …', 'Start forward now …'))


class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def dialog(self, bbs):
        dlg = fs.FwdStartDialog(self.root, bbs)
        self.root.update_idletasks()
        return dlg

    def test_only_start_is_the_old_behaviour(self):
        bbs = make_bbs()
        dlg = self.dialog(bbs)
        self.assertTrue(dlg._all.get(), 'all partners preselected')
        self.assertEqual(list(dlg._list.get(0, tk.END)), ['MD2BBS', 'MD3BBS'])
        dlg._start()
        bbs.start_man_autoFwd.assert_called_once_with()
        bbs.start_autoFwd.assert_not_called()

    def test_pick_one_partner(self):
        bbs = make_bbs()
        dlg = self.dialog(bbs)
        dlg._list.selection_set(1)
        dlg._picked()
        self.assertFalse(dlg._all.get(), 'picking a partner clears "all"')
        dlg._start()
        bbs.start_autoFwd.assert_called_once_with('MD3BBS')
        bbs.start_man_autoFwd.assert_not_called()

    def test_all_again_clears_the_pick(self):
        dlg = self.dialog(make_bbs())
        dlg._list.selection_set(0)
        dlg._picked()
        dlg._all.set(True)
        dlg._all_changed()
        self.assertEqual(dlg.picked_calls(), [])

    def test_cancel_starts_nothing(self):
        bbs = make_bbs()
        dlg = self.dialog(bbs)
        dlg.destroy()
        bbs.start_man_autoFwd.assert_not_called()
        bbs.start_autoFwd.assert_not_called()

    def test_no_partners(self):
        bbs = make_bbs(calls=())
        dlg = self.dialog(bbs)
        self.assertIsNone(dlg._list)
        dlg._start()
        bbs.start_man_autoFwd.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
