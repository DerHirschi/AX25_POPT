"""PRIO 58b: BBS status tab in the side frame (guiMain_TabbedSideFrame) - DEV-BBS BBSStatusView hooked in.

The side frame needs the whole main GUI; these tests call its BBS methods on a bare instance with stand-ins.
Since GUI-177 the tab reads only the snapshot bbs.state and sends bbs.action (no direct path any more): no answer
keeps the view, a BBS that is off gives the empty view, a right-click action is the command and the view follows
when the core ran it, a click opens the matching window. The tab order (after the routing tab) is checked in the
GUI smoke; the snapshot through the real area module in test_gui_s2_area_facade.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame


MOD = 'gui.guiMain.frames.guiMain_TabbedSideFrame'


def frame(_bbs=None):
    def no_core():
        raise AssertionError('direct core access')
    side = SideTabbedFrame.__new__(SideTabbedFrame)
    side._root_class = SimpleNamespace(get_PH_mainGUI=no_core)
    side._bbs_status = MagicMock()
    side._toplevelMng = MagicMock()
    return side


class TestSideBBSTab(unittest.TestCase):
    def test_tasker_reads_snapshot_only(self):
        side = frame()
        snap = {'on': True, 'state': 'idle'}
        with mock.patch(f'{MOD}.snapshot', return_value=snap) as read:
            self.assertFalse(side._update_bbs_status())
        read.assert_called_once_with(side._root_class, 'bbs.state')
        side._bbs_status.update_snapshot.assert_called_once_with(snap)

    def test_no_bbs(self):
        side = frame()
        with mock.patch(f'{MOD}.snapshot', return_value={'on': False}):
            side._update_bbs_status()
        side._bbs_status.update_snapshot.assert_called_once_with(None)

    def test_no_answer_keeps_the_view(self):
        side = frame()
        with mock.patch(f'{MOD}.snapshot', return_value=None):
            side._update_bbs_status()
        side._bbs_status.update_snapshot.assert_not_called()

    def test_action_goes_to_core_and_refreshes(self):
        from gui.bbs_gui.bbs_status_view import ACT_BLOCK
        side = frame()
        with mock.patch(f'{MOD}.core_call_then', return_value=7) as call, \
                mock.patch(f'{MOD}.snapshot', return_value={'on': True}):
            side._bbs_action(ACT_BLOCK, 'MD2BBS')
            self.assertEqual(call.call_args[0][:2], (side._root_class, 'bbs.action'))
            self.assertEqual(call.call_args[1], {'action': ACT_BLOCK, 'call': 'MD2BBS'})
            side._bbs_status.update_snapshot.assert_not_called()        # not before the core ran it
            call.call_args[0][2](True, '')                              # job_done
        side._bbs_status.update_snapshot.assert_called_once_with({'on': True})

    def test_click_opens_window(self):
        side = frame(MagicMock())
        side._open_bbs('partner', 'MD2BBS')
        side._toplevelMng.open_window.assert_called_once_with('pms_fwq_q')
        for area, folder in (('hold', 'hold'), ('new', 'pms_in')):      # PRIO 86: the center at that folder
            side._toplevelMng.reset_mock()
            side._open_bbs(area, '')
            side._toplevelMng.open_msg_center.assert_called_once_with(folder)
            side._toplevelMng.open_window.assert_not_called()


if __name__ == '__main__':
    unittest.main()
