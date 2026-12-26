"""SECURITY>KOORDINATION-405 S1 (R67): an own bulletin that no partner takes sent the sysop TWO NO-ROUTE PNs, one of
them unthrottled: _get_fwd_bbs_bl sent its own PN for every SB, next to the throttled one of _bl_no_route (once per
distributor and day). A user could flood the sysop with SB to an unknown distributor. Now only the throttled PN.
Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import shutil
import tempfile
import unittest
from unittest import mock

from bbs import bbs_main, bbs_fnc
from bbs import bbs_bl_no_route as nr
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from cfg.log_helpers import Throttle

MSG = dict(mid=21, bid_mid='', subject='Hallo', sender='MD5USR', sender_bbs='MD2BBS', receiver='ALL',
           recipient_bbs='WW', message_type='B', msg=b'text\r', header=b'', path='[]', flag='E')


class NoRouteOnce(unittest.TestCase):

    def setUp(self):
        for p in (mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG'),
                  mock.patch('cfg.log_helpers._THROTTLE', Throttle(60))):
            p.start()
            self.addCleanup(p.stop)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def box(self):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        box._pms_cfg = dict(getNew_BBS_cfg(), user='MD2BBS')
        # the partner takes DEU only: a bulletin @WW has no partner, and none is ruled out (no block, not on path)
        box._fwd_cfg = {'MD3BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD3BBS', bl_dist_out=['DEU'])}
        box._new_own_bid = lambda mid: f'{mid}_MD2BBS'
        box._db = mock.Mock()
        box._db.bbs_get_msg_fm_outTab_by_mid.side_effect = lambda mid: dict(MSG, mid=mid)
        box._check_cc_tab = mock.Mock()
        box._is_fwd_local = mock.Mock(return_value=False)
        box._check_redir_hbbs = lambda msg: msg
        box._path_and_heard = mock.Mock(return_value=[])
        box._bl_group_apply = lambda ret, *_a, **_k: ret
        box._build_new_fwd_Q = mock.Mock()
        box.send_sysop_msg = mock.Mock()
        box._bl_no_route_notes = nr.NoRouteNotes(self.tmp)
        return box

    def test_lookup_itself_sends_no_pn(self):
        box = self.box()
        self.assertEqual(box._get_fwd_bbs_bl(dict(MSG)), [])
        box.send_sysop_msg.assert_not_called()

    def test_one_pn_for_the_first_sb_none_for_the_second(self):
        box = self.box()
        self.assertFalse(box.add_local_msg_to_fwd_by_id(21))
        self.assertEqual(box.send_sysop_msg.call_count, 1)
        self.assertFalse(box.add_local_msg_to_fwd_by_id(22))           # same distributor, same day
        self.assertEqual(box.send_sysop_msg.call_count, 1)

    def test_cli_way_too(self):
        box = self.box()
        box.add_cli_msg_to_fwd_by_id(31)
        box.add_cli_msg_to_fwd_by_id(32)
        self.assertEqual(box.send_sysop_msg.call_count, 1)


if __name__ == '__main__':
    unittest.main()
