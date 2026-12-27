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
from bbs_facade_world import FacadeWorld


def make_bbs(calls=('MD3BBS', 'MD2BBS'), no_connect=()):
    bbs = mock.Mock()
    bbs.get_fwd_partner_calls.return_value = sorted(calls)
    bbs.get_fwdCfg.side_effect = lambda call: {'noConnect': call in no_connect}
    # R50 (BBS-83): the BBS answers per partner (ok, reason key)
    bbs.fwd_start_all.return_value = {c: (True, BBS.FWD_START_OK) for c in calls}
    bbs.fwd_start.side_effect = lambda call: (True, BBS.FWD_START_OK)
    return bbs


class TestStartLogic(unittest.TestCase):
    def test_all_partners_is_the_old_behaviour(self):
        bbs = make_bbs()
        self.assertEqual(set(fs.start_selected(bbs, True, ['MD2BBS'])), {'MD2BBS', 'MD3BBS'})
        bbs.fwd_start_all.assert_called_once_with()
        bbs.fwd_start.assert_not_called()

    def test_single_partners(self):
        bbs = make_bbs()
        self.assertEqual(sorted(fs.start_selected(bbs, False, ['MD2BBS', 'MD3BBS'])), ['MD2BBS', 'MD3BBS'])
        self.assertEqual(bbs.fwd_start.call_args_list, [mock.call('MD2BBS'), mock.call('MD3BBS')])
        bbs.fwd_start_all.assert_not_called()

    def test_nothing_picked_means_all(self):
        bbs = make_bbs()
        fs.start_selected(bbs, False, [])
        bbs.fwd_start_all.assert_called_once_with()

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


class TestStartJobs(unittest.TestCase):
    """ Fern-GUI S2 order 6: one bbs.fwd_start per partner, the answers from job_done (Tk-free) """

    def setUp(self):
        self.ids = iter(range(1, 100))
        self.sent = []

        def call(owner, name, **args):          # R71: core_call_try, (job, why)
            self.sent.append((name, args))
            return (0, 'no connection to the core') if args.get('call') == 'MD9BBS' else (next(self.ids), '')
        patch = mock.patch.object(fs.ui_access, 'core_call_try', call)
        patch.start()
        self.addCleanup(patch.stop)

    def test_pick_calls(self):
        rows = [{'call': 'MD2BBS', 'connect': True}, {'call': 'MD4BBS', 'connect': False}]
        self.assertEqual(fs.pick_calls(rows, True, ['MD4BBS']), ['MD2BBS'])
        self.assertEqual(fs.pick_calls(rows, False, []), ['MD2BBS'])
        self.assertEqual(fs.pick_calls(rows, False, ['MD4BBS']), ['MD4BBS'])

    def test_answers(self):
        now = [0.0]
        jobs = fs.StartJobs('owner', ['MD2BBS', 'MD3BBS', 'MD9BBS', 'MD5BBS'], clock=lambda: now[0])
        self.assertEqual(self.sent, [('bbs.fwd_start', {'call': c}) for c in ('MD2BBS', 'MD3BBS', 'MD9BBS', 'MD5BBS')])
        self.assertEqual(jobs.results, {'MD9BBS': (False, fs.FAILED)})          # refused: no job
        jobs.on_event('job_done', {'id': 1, 'ok': True, 'error': ''})
        jobs.on_event('job_done', {'id': 2, 'ok': False, 'error': BBS.FWD_START_RUNNING})
        jobs.on_event('job_done', {'id': 77, 'ok': True})                       # someone else's job
        jobs.on_event('snapshot_changed', {'id': 3})
        self.assertFalse(jobs.done())
        now[0] = fs.ANSWER_WAIT_S + 1                                           # MD5BBS never answers
        self.assertTrue(jobs.done())
        self.assertEqual(jobs.results, {'MD2BBS': (True, BBS.FWD_START_OK), 'MD3BBS': (False, BBS.FWD_START_RUNNING),
                                        'MD9BBS': (False, fs.FAILED), 'MD5BBS': (False, fs.FAILED)})


class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def dialog(self, bbs):
        """ Fern-GUI S2 order 6: the dialog reaches the BBS only through the facade (bbs.fwd_partners,
            bbs.fwd_start) """
        self.world = FacadeWorld(self, bbs)
        dlg = fs.FwdStartDialog(self.root, self.world.owner())
        self.root.update_idletasks()
        return dlg

    def start(self, dlg):
        dlg._start()
        self.world.pump()
        dlg._wait()

    def test_only_start_is_the_old_behaviour(self):
        """ 'all partners' = BBS.fwd_start_all: every partner with outgoing connect """
        bbs = make_bbs(calls=('MD3BBS', 'MD2BBS', 'MD4BBS'), no_connect=('MD4BBS',))
        dlg = self.dialog(bbs)
        self.assertTrue(dlg._all.get(), 'all partners preselected')
        self.assertEqual(list(dlg._list.get(0, tk.END)), ['MD2BBS', 'MD3BBS', 'MD4BBS'])
        self.start(dlg)
        self.assertEqual(sorted(c.args[0] for c in bbs.fwd_start.call_args_list), ['MD2BBS', 'MD3BBS'])
        bbs.fwd_start_all.assert_not_called()
        self.assertIsNone(dlg._jobs, 'all answers in')

    def test_pick_one_partner(self):
        bbs = make_bbs()
        dlg = self.dialog(bbs)
        dlg._list.selection_set(1)
        dlg._picked()
        self.assertFalse(dlg._all.get(), 'picking a partner clears "all"')
        self.start(dlg)
        bbs.fwd_start.assert_called_once_with('MD3BBS')
        bbs.fwd_start_all.assert_not_called()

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
        bbs.fwd_start_all.assert_not_called()
        bbs.fwd_start.assert_not_called()

    def test_no_partners(self):
        bbs = make_bbs(calls=())
        dlg = self.dialog(bbs)
        self.assertIsNone(dlg._list)
        self.start(dlg)
        bbs.fwd_start.assert_not_called()
        self.assertEqual(dlg.result_label.cget('text'), dlg._s('bbs_fwd_now_none'))


if __name__ == '__main__':
    unittest.main()
