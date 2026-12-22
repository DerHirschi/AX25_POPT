"""
SID parser against the live WinBox SID [WB-3.02-AB1D1FHMR$] (DEV-Koordination 22.12., anonymised): every flag,
D1 (block CRC in OpenBCM/WinBox) never counts as B1, the common features with our SID (B1 is negotiated only if
both sides announce B1..B4) and the mode that follows.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs import bbs_fwd_w0rli as w0rli
from bbs.bbs_fnc import generate_sid
from bbs.bbs_fwd_connection import BBSConnection, sid_has_b1
from cli.cliStationIdent import get_station_id_obj

WINBOX = '[WB-3.02-AB1D1FHMR$]'


def common(dest_sid, my_sid):
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._feat_flag = []
    c._is_bin_mode = False
    c._dest_stat_id = get_station_id_obj(dest_sid)
    c._my_stat_id = get_station_id_obj(my_sid)
    with mock.patch('bbs.bbs_fwd_connection.BBS_LOG'):
        ok = c._check_feature_flags()
    return ok, c._feat_flag, c._is_bin_mode, c._is_b1_mode()


class TestWinBoxSid(unittest.TestCase):

    def test_parse_every_flag(self):
        sid = get_station_id_obj(WINBOX)
        self.assertFalse(sid.e)
        self.assertEqual((sid.typ, sid.software, sid.version), ('BBS', 'WB', '3.02'))
        self.assertEqual(sorted(sid.feat_flag), sorted(['$', 'A', 'B', '1', 'F', 'H', 'M', 'R']))
        self.assertTrue(sid_has_b1(sid))

    def test_d1_is_not_b1(self):
        for sid, b1 in (('[WB-3.02-AB1D1FHMR$]', True), ('[XB-1.0-ABD1FHM$]', False), ('[XB-1.0-AD1FHM$]', False),
                        ('[FBB-7.0.11-AB1FHMRX$]', True), ('[OpenBCM-1.08-6-g5b69-AB1D1FHMRW$]', True),
                        ('[XB-1.0-AB2FHM$]', True), ('[PoPT-2.127-BFMH$]', False), ('[XB-1.0-BFMH$]', False)):
            with self.subTest(sid=sid):
                self.assertEqual(sid_has_b1(get_station_id_obj(sid)), b1)

    def test_common_with_our_sid_today(self):
        ours = generate_sid(w0rli.sid_features(['F', 'M', 'H'], {'bin_mode': True}, {'bin_mode': True}))
        self.assertEqual(ours.rsplit('-', 1)[-1], 'BFMH$]')
        ok, feats, bin_mode, b1 = common(WINBOX, ours)
        self.assertTrue(ok)
        self.assertEqual(sorted(feats), sorted(['B', 'F', 'H', 'M', '$']))
        self.assertTrue(bin_mode)
        self.assertFalse(b1)                                    # we do not announce B1: plain compressed FBB
        self.assertEqual(w0rli.choose_mode(feats, {}), 'FBB')

    def test_d1_partner_never_b1(self):
        # a SID with '1' only from D1, and ours with B1: not B1
        ok, feats, bin_mode, b1 = common('[XB-1.0-ABD1FHM$]', '[PoPT-2.127-B1FMH$]')
        self.assertTrue(ok)
        self.assertNotIn('1', feats)
        self.assertTrue(bin_mode)
        self.assertFalse(b1)

    def test_b1_both_sides(self):
        ok, feats, bin_mode, b1 = common(WINBOX, '[PoPT-2.127-B1FMH$]')
        self.assertTrue(b1)
        self.assertIn('1', feats)

    def test_text_mode_only(self):
        ours = generate_sid(w0rli.sid_features(['F', 'M', 'H'], {'bin_mode': False}, {}))
        ok, feats, bin_mode, b1 = common(WINBOX, ours)
        self.assertEqual(sorted(feats), sorted(['F', 'H', 'M', '$']))
        self.assertFalse(bin_mode)
        self.assertFalse(b1)


if __name__ == '__main__':
    unittest.main()
