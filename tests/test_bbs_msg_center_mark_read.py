"""Lücken-Audit R42 U9, backend part: BBS.set_all_pms_pn_msg_notNew marks the PNs of each local sysop call. The
window part went with the old message center (gui/bbs_gui/bbs_MSGcenter_gui, deleted in R56, KOORDINATION>BBS-118;
the message center is gui/msgcenter since PRIO 86). Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS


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
