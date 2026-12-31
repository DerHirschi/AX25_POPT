import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Core STARTREIHENFOLGE P4: GUI handlers must not crash when APRS or BBS init failed
(get_aprs_ais() / get_bbs() return None); since GUI-177 over the area names."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.guiMain_Utilities import GuiUtilities


class TestNoAprs(unittest.TestCase):
    """ GUI-177: the side frame reaches APRS only over DEV-APRS' area module - without APRS the core refuses """
    def _side(self):
        def no_core():
            raise AssertionError('direct core access')
        return SimpleNamespace(_root_class=SimpleNamespace(get_PH_mainGUI=no_core), _trace_tree_data=['keep'])

    def test_tracer_send_is_the_command(self):
        side = self._side()
        with mock.patch('gui.guiMain.frames.guiMain_TabbedSideFrame.core_call', return_value=0) as call:
            SideTabbedFrame._tracer_send(side)          # refused (no APRS): 0, nothing else happens
        call.assert_called_once_with(side._root_class, 'aprs.tracer_send')

    def test_trace_table_without_answer_keeps_old_rows(self):
        side = self._side()
        with mock.patch('gui.guiMain.frames.guiMain_TabbedSideFrame.snapshot', return_value=None):
            SideTabbedFrame._format_trace_tree_data(side)
        self.assertEqual(side._trace_tree_data, ['keep'])


class TestNoBbs(unittest.TestCase):
    """ GUI-177: whether the BBS is there from the snapshot bbs.state (DEV-BBS), no core object """
    def _utils(self, on):
        root = SimpleNamespace(get_PH_mainGUI=mock.Mock(side_effect=AssertionError('direct core access')))
        snap = mock.patch('gui.guiMain.guiMain_Utilities.snapshot', return_value=None if on is None else {'on': on})
        return SimpleNamespace(_root_cl=root, _main_win='main'), snap

    def test_manual_forward_without_bbs(self):
        for on in (None, False):                    # no answer, BBS off
            utils, snap = self._utils(on)
            with snap, mock.patch('gui.bbs_gui.guiBBS_fwd_start.FwdStartDialog') as dialog:
                GuiUtilities._do_pms_autoFWD(utils)
            dialog.assert_not_called()

    def test_manual_forward_with_bbs(self):
        utils, snap = self._utils(True)
        with snap as asked, mock.patch('gui.bbs_gui.guiBBS_fwd_start.FwdStartDialog') as dialog:   # R34: dialog
            GuiUtilities._do_pms_autoFWD(utils)
        dialog.assert_called_once_with('main', utils._root_cl)     # S2 order 6: the dialog finds the UiClient
        asked.assert_called_once_with(utils._root_cl, 'bbs.state')


class TestRemoteFirstFetch(unittest.TestCase):
    """ BBS-303 (P176 full_win): the remote GUI has no bbs.state before its first fetch is back - the menu action
        asked once, got None and never opened the dialog. Now it asks again while the fetch is out """
    def _run(self, answers, pending):
        utils = SimpleNamespace(_root_cl='root', _main_win=mock.Mock())
        utils._do_pms_autoFWD = lambda *a: GuiUtilities._do_pms_autoFWD(utils, *a)
        later = []
        utils._main_win.after.side_effect = lambda ms, fn: later.append((ms, fn))
        with mock.patch('gui.guiMain.guiMain_Utilities.snapshot', side_effect=answers), \
                mock.patch('gui.guiMain.guiMain_Utilities.snapshot_pending', side_effect=pending), \
                mock.patch('gui.bbs_gui.guiBBS_fwd_start.FwdStartDialog') as dialog:
            GuiUtilities._do_pms_autoFWD(utils)
            while later:
                _ms, fn = later.pop(0)
                fn()
        return dialog, utils

    def test_opens_once_the_fetch_is_back(self):
        dialog, utils = self._run([None, None, {'on': True}], [True, True])
        dialog.assert_called_once_with(utils._main_win, 'root')
        self.assertEqual(utils._main_win.after.call_count, 2)

    def test_counter_check_without_asking_again(self):
        """ the old way: nothing pending is the local case - one ask, None, no dialog """
        dialog, utils = self._run([None], [False])
        dialog.assert_not_called()
        utils._main_win.after.assert_not_called()

    def test_gives_up_after_the_tries(self):
        from gui.guiMain import guiMain_Utilities as mod
        dialog, utils = self._run([None] * (mod.AUTO_FWD_TRIES + 1), [True] * (mod.AUTO_FWD_TRIES + 1))
        dialog.assert_not_called()
        self.assertEqual(utils._main_win.after.call_count, mod.AUTO_FWD_TRIES)

    def test_bbs_off_after_the_fetch_no_dialog(self):
        dialog, _utils = self._run([None, {'on': False}], [True])
        dialog.assert_not_called()



class TestRemoteRoleNote(unittest.TestCase):
    """ BBS-303 (KOORDINATION 31.12.): a remote operator / viewer may not read bbs.state (admin) - instead of no dialog
        without a word the small role note window (DEV-GUI-2 RoleNoteWin) with the dialog's title; nothing locked """
    def _run(self, reads):
        utils = SimpleNamespace(_root_cl='root', _main_win=mock.Mock())
        with mock.patch('gui.guiMain.ui_access.login_offers', return_value=reads) as reads_m, \
                mock.patch('gui.guiMain.unread_note.RoleNoteWin') as note, \
                mock.patch('gui.guiMain.guiMain_Utilities.snapshot', return_value={'on': True}) as snap, \
                mock.patch('gui.guiMain.guiMain_Utilities.snapshot_pending', return_value=False), \
                mock.patch('gui.bbs_gui.guiBBS_fwd_start.FwdStartDialog') as dialog:
            GuiUtilities._do_pms_autoFWD(utils)
        reads_m.assert_called_once_with('bbs.state')
        return note, snap, dialog

    def test_operator_viewer_get_the_note(self):
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        note, snap, dialog = self._run(False)
        note.assert_called_once_with('root', get_strTab('bbs_fwd_now_title', POPT_CFG.get_guiCFG_language()))
        snap.assert_not_called()
        dialog.assert_not_called()

    def test_admin_and_local_as_before(self):
        for reads in (True, None):          # remote admin (bbs.state in its query list) / a local GUI
            with self.subTest(reads=reads):
                note, snap, dialog = self._run(reads)
                note.assert_not_called()
                snap.assert_called_once()
                dialog.assert_called_once()

    def test_the_note_text_names_the_dialog(self):
        from gui.guiMain.unread_note import role_text
        self.assertIn('Forward', role_text('Forward'))


if __name__ == '__main__':
    unittest.main()
