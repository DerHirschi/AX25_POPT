"""Lücken-Audit R42 U9: 'Mark all as read' in the message center was commented out and _set_all_to_oldMSG was
'TODO pass'. Now the menu entry works on the shown type tab (PMS/BBS) and its shown tab (PN/Bulletin); the PMS
tab marks only the PNs it shows (to the local sysop calls). Methods are called on stand-ins: no window.
Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS
from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_center import MSG_Center
from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_BBS import MSG_Center_BBS
from gui.bbs_gui.bbs_MSGcenter_gui.guiBBS_MSG_c_PMS import MSG_Center_PMS


class Notebook:
    def __init__(self, index):
        self._index = index

    def select(self):
        return 'tab'

    def index(self, _tab):
        return self._index


def frame(cls, tab_index):
    bbs = mock.Mock()
    obj = SimpleNamespace(_tabControl=Notebook(tab_index), _bbs_obj=bbs, on_bbsTab_select=mock.Mock())
    obj._mark_read_fncs = lambda: cls._mark_read_fncs(obj)
    obj._set_all_to_oldMSG = lambda: cls._set_all_to_oldMSG(obj)
    return obj, bbs


class Frames(unittest.TestCase):

    def test_bbs_pn_tab_marks_all_pn(self):
        obj, bbs = frame(MSG_Center_BBS, 0)
        MSG_Center_BBS.set_all_read(obj)
        bbs.set_all_pn_msg_notNew.assert_called_once_with()
        obj.on_bbsTab_select.assert_called_once()

    def test_bbs_bl_tab(self):
        obj, bbs = frame(MSG_Center_BBS, 1)
        MSG_Center_BBS.set_all_read(obj)
        bbs.set_all_bl_msg_notNew.assert_called_once_with()
        bbs.set_all_pn_msg_notNew.assert_not_called()

    def test_pms_pn_tab_only_own_pn(self):
        obj, bbs = frame(MSG_Center_PMS, 0)
        MSG_Center_PMS.set_all_read(obj)
        bbs.set_all_pms_pn_msg_notNew.assert_called_once_with()
        bbs.set_all_pn_msg_notNew.assert_not_called()

    def test_other_tab_nothing(self):
        obj, bbs = frame(MSG_Center_BBS, 2)
        MSG_Center_BBS.set_all_read(obj)
        self.assertEqual(bbs.method_calls, [])
        obj.on_bbsTab_select.assert_not_called()


class Center(unittest.TestCase):

    def test_shown_type_tab_gets_it(self):
        pms, bbs = mock.Mock(), mock.Mock()
        for index, target, other in ((0, pms, bbs), (1, bbs, pms)):
            pms.reset_mock()
            bbs.reset_mock()
            center = SimpleNamespace(_tabControl_type=Notebook(index), _PMS_tab_frame=pms, _BBS_tab_frame=bbs)
            MSG_Center._set_all_to_oldMSG(center)
            target.set_all_read.assert_called_once_with()
            other.set_all_read.assert_not_called()

    def test_menu_entry_not_commented_out(self):
        import inspect
        src = inspect.getsource(MSG_Center._init_Menu)
        line = [x for x in src.splitlines() if "'mark_all_read'" in x]
        self.assertTrue(line and not line[0].lstrip().startswith('#'), line)


class Backend(unittest.TestCase):

    def test_pms_marks_each_sysop_call(self):
        box = BBS.__new__(BBS)
        box._db = mock.Mock()
        with mock.patch.object(bbs_main.POPT_CFG, 'get_stat_CFGs_by_typ', return_value=['MD2ABC', 'MD3ABC']):
            box.set_all_pms_pn_msg_notNew()
        self.assertEqual([c.args for c in box._db.bbs_set_all_pn_msg_notNew_for_call.call_args_list],
                         [('MD2ABC',), ('MD3ABC',)])
        box._db.bbs_set_all_pn_msg_notNew.assert_not_called()


if __name__ == '__main__':
    unittest.main()
