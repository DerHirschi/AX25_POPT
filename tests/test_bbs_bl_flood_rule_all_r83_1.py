"""
R83-1 C2 (TESTBBS-72 question, 01.01.): PoPT queued a bulletin @TSTFW that came from MD3BCM also for the second
partner MD3BBS (noConnect, no distributor set), and the queue flag went from F to '$' without a session.
Both are the rule (bbs_forward.md): while NO partner has distributor/topic rules a bulletin goes to every partner
that takes bulletins and is not on its path (route reason rule_all); as soon as one partner has a rule, a
partner without one gets none. '$' in pms_fwd_q = taken into the active forward queue (bbs_set_fwd_q_fwdActive),
no session needed. This test pins the routing half. Harness of test_bbs_noroute_once_r67, calls invented.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main, bbs_fnc
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg

MSG = dict(mid=21, bid_mid='1H1MD3BCM006', subject='Info', sender='MD5USR', sender_bbs='MD3BCM',
           receiver='ALL', recipient_bbs='TSTFW', message_type='B', msg=b'text\r', header=b'', path='[]', flag='$')


def partner(call, **cfg):
    return call, dict(getNew_BBS_FWD_cfg(), dest_call=call, **cfg)


class TestRuleAll(unittest.TestCase):

    def setUp(self):
        for p in (mock.patch.object(bbs_main, 'BBS_LOG'), mock.patch.object(bbs_fnc, 'BBS_LOG')):
            p.start()
            self.addCleanup(p.stop)

    def box(self, *partners, path=('MD3BCM',)):
        box = bbs_main.BBS.__new__(bbs_main.BBS)
        box._logTag = 't: '
        box._own_bbs_address = 'MD2BBS.#AB.DEU.EU'
        box._pms_cfg = dict(getNew_BBS_cfg(), user='MD2BBS')
        box._fwd_cfg = dict(partners)
        box._path_and_heard = mock.Mock(return_value=list(path))
        box._bl_group_apply = lambda ret, *_a, **_k: ret
        return box

    def test_no_rules_anywhere_every_partner_but_the_path(self):
        box = self.box(partner('MD3BCM'), partner('MD3BBS', noConnect=True))
        self.assertEqual(box._get_fwd_bbs_bl(dict(MSG)), ['MD3BBS'])       # MD3BCM: on the path

    def test_a_rule_at_one_partner_none_for_the_other(self):
        box = self.box(partner('MD3BCM', bl_dist_out=['TSTFW']), partner('MD3BBS', noConnect=True),
                       path=('MD4BBB',))
        self.assertEqual(box._get_fwd_bbs_bl(dict(MSG)), ['MD3BCM'])

    def test_bulletins_off_for_the_partner(self):
        box = self.box(partner('MD3BCM'), partner('MD3BBS', noConnect=True, bl_fwd=False))
        self.assertEqual(box._get_fwd_bbs_bl(dict(MSG)), [])


if __name__ == '__main__':
    unittest.main()
