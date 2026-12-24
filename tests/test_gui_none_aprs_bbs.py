import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Core STARTREIHENFOLGE P4: GUI handlers must not crash when APRS or BBS init failed
(get_aprs_ais() / get_bbs() return None)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.guiMain_Utilities import GuiUtilities


def _ph(ais=None, bbs=None):
    return SimpleNamespace(get_aprs_ais=lambda: ais, get_bbs=lambda: bbs)


class TestNoAprs(unittest.TestCase):
    def _side(self, ais):
        return SimpleNamespace(_root_class=SimpleNamespace(get_PH_mainGUI=lambda: _ph(ais=ais)),
                               _trace_tree_data_old='old', _trace_tree_data=['keep'])

    def test_tracer_send_without_aprs(self):
        SideTabbedFrame._tracer_send(self._side(None))          # no AttributeError

    def test_tracer_send_with_aprs(self):
        ais = mock.Mock()
        SideTabbedFrame._tracer_send(self._side(ais))
        ais.tracer_sendit.assert_called_once_with()

    def test_trace_table_without_aprs_keeps_old_rows(self):
        side = self._side(None)
        SideTabbedFrame._format_trace_tree_data(side)
        self.assertEqual((side._trace_tree_data_old, side._trace_tree_data), ('old', ['keep']))


class TestNoBbs(unittest.TestCase):
    def test_manual_forward_without_bbs(self):
        GuiUtilities._do_pms_autoFWD(SimpleNamespace(_popt_handler=_ph(bbs=None)))

    def test_manual_forward_with_bbs(self):
        bbs = mock.Mock()
        with mock.patch('gui.bbs_gui.guiBBS_fwd_start.FwdStartDialog') as dialog:   # R34: dialog first
            GuiUtilities._do_pms_autoFWD(SimpleNamespace(_popt_handler=_ph(bbs=bbs), _main_win='main',
                                                         _root_cl='gui'))
        dialog.assert_called_once_with('main', 'gui')       # S2 order 6: the dialog finds the UiClient there
        bbs.start_man_autoFwd.assert_not_called()


if __name__ == '__main__':
    unittest.main()
