"""PRIO 58b: BBS status tab in the side frame (guiMain_TabbedSideFrame) - DEV-BBS BBSStatusView hooked in.

The side frame needs the whole main GUI; these tests call its BBS methods on a bare instance with stand-ins:
the tasker reads BBS.get_status_snapshot() (memory, cached) and nothing else, no BBS gives the empty view, a
right-click action goes to the BBS core function, a click opens the matching window. The tab order (after
the routing tab) is checked in the GUI smoke.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame


def frame(bbs):
    side = SideTabbedFrame.__new__(SideTabbedFrame)
    ph = SimpleNamespace(get_bbs=lambda: bbs)
    side._root_class = SimpleNamespace(get_PH_mainGUI=lambda: ph)
    side._bbs_status = MagicMock()
    side._toplevelMng = MagicMock()
    return side


class TestSideBBSTab(unittest.TestCase):
    """ the direct path (no bbs.state); the S2 path: test_gui_s2_area_facade """
    def setUp(self):
        # R54: an earlier test may have imported DEV-BBS' area module - has_query('bbs.state') would be true
        from core.ui_port.queries import QUERIES
        hide = mock.patch.dict(QUERIES, {n: q for n, q in QUERIES.items() if not n.startswith('bbs.')}, clear=True)
        hide.start()
        self.addCleanup(hide.stop)

    def test_tasker_reads_snapshot_only(self):
        bbs = MagicMock(spec=['get_status_snapshot', 'fwd_now', 'fwd_block', 'fwd_unblock'])
        bbs.get_status_snapshot.return_value = {'state': 'idle'}
        side = frame(bbs)
        self.assertFalse(side._update_bbs_status())
        side._bbs_status.update_snapshot.assert_called_once_with({'state': 'idle'})
        self.assertEqual([c[0] for c in bbs.method_calls], ['get_status_snapshot'])

    def test_no_bbs(self):
        side = frame(None)
        side._update_bbs_status()
        side._bbs_status.update_snapshot.assert_called_once_with(None)

    def test_action_goes_to_core_and_refreshes(self):
        from gui.bbs_gui.bbs_status_view import ACT_NOW, ACT_BLOCK
        bbs = MagicMock()
        bbs.fwd_block.return_value = True
        side = frame(bbs)
        side._bbs_action(ACT_BLOCK, 'MD2BBS')
        bbs.fwd_block.assert_called_once_with('MD2BBS')
        side._bbs_status.update_snapshot.assert_called_once()
        bbs.fwd_now.return_value = False
        side._bbs_action(ACT_NOW, 'MD3BBS')
        bbs.fwd_now.assert_called_once_with('MD3BBS')
        self.assertEqual(side._bbs_status.update_snapshot.call_count, 1)   # nothing done: no refresh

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
