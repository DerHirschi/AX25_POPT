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


if __name__ == '__main__':
    unittest.main()
