"""R66 gap B20 (doc/protokolle/bbs_forward.md 2.2): 'B' is offered only when bin_mode is on globally AND for the
partner. The SID without a partner (bbs_id_flag: greeting of a non-partner, FWDNEG before the login) had 'B' with
the global switch alone. The SID per partner (bbs_fwd_w0rli.sid_features) stays as it is."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_fwd_w0rli as w0rli
from bbs.bbs_main import BBS


def features(sid: bytes) -> str:
    return sid.decode().rsplit('-', 1)[1].rstrip('$]')


class TestSidWithoutPartner(unittest.TestCase):
    def box(self, bin_mode):
        box = BBS.__new__(BBS)
        box._pms_cfg = {'bin_mode': bin_mode}
        box.features_flag = ['F', 'M', 'H']
        box._reinit_stationID_pmsFlag()
        return box

    def test_no_b_with_global_bin_mode_alone(self):
        for bin_mode in (True, False):
            with self.subTest(bin_mode=bin_mode):
                sid = self.box(bin_mode).bbs_id_flag
                self.assertIsInstance(sid, bytes)
                self.assertEqual(features(sid), 'FMH')

    def test_init_builds_it_the_same_way(self):
        """ __init__ takes the SID from _reinit_stationID_pmsFlag (one place, no 'B'); stopped there """
        with mock.patch.object(BBS, '_reinit_stationID_pmsFlag', side_effect=RuntimeError('reached')) as reinit:
            with self.assertRaisesRegex(RuntimeError, 'reached'):
                BBS.__init__(BBS.__new__(BBS), mock.MagicMock())
        reinit.assert_called_once_with()

    def test_per_partner_sid_unchanged(self):
        base = ['F', 'M', 'H']
        self.assertEqual(w0rli.sid_features(base, {'bin_mode': True}, {'bin_mode': True}), ['B', 'F', 'M', 'H'])
        self.assertEqual(w0rli.sid_features(base, {'bin_mode': True}, {}), ['F', 'M', 'H'])
        self.assertEqual(w0rli.sid_features(base, {'bin_mode': False}, {'bin_mode': True}), ['F', 'M', 'H'])


if __name__ == '__main__':
    unittest.main()
