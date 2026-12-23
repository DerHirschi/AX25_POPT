"""
58d bulletin groups (BBS>CONFIG-10): factory values fwd_bl_groups_ok = [] (global) and fwd_bl_group = '' (per forward
partner); an import keeps both local - a foreign file neither confirms a group nor puts a partner into one, also
not a partner that is new here. Example calls MD<n>xxx.
"""
import cli  # noqa: F401  (test convention: import order like PoPT)
import unittest

from cfg import cfg_transfer as T
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg


class BulletinGroupDefaults(unittest.TestCase):

    def test_factory_values(self):
        self.assertEqual(getNew_BBS_cfg()['fwd_bl_groups_ok'], [])
        self.assertEqual(getNew_BBS_FWD_cfg()['fwd_bl_group'], '')
        self.assertIsNot(getNew_BBS_cfg()['fwd_bl_groups_ok'], getNew_BBS_cfg()['fwd_bl_groups_ok'])

    def test_import_keeps_both_local(self):
        old = {'user': 'MD1BBS', 'fwd_bl_groups_ok': ['DXGRP'],
               'fwd_bbs_cfg': {'MD2BBS': {'fwd_bl_group': 'DXGRP', 'fwd_mode': 'AUTO'}}}
        new = {'user': 'MD9BBS', 'fwd_bl_groups_ok': ['DXGRP', 'OTHER'],
               'fwd_bbs_cfg': {'MD2BBS': {'fwd_bl_group': 'OTHER', 'fwd_mode': 'FBB'},
                               'MD3BBS': {'fwd_bl_group': 'OTHER', 'fwd_mode': 'AUTO'}}}
        kept = []
        T._keep_local_paths('bbs_main', old, new, T.IMPORT_LOCAL_PATHS['bbs_main'], kept)
        self.assertEqual(new['fwd_bl_groups_ok'], ['DXGRP'])
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS'], {'fwd_bl_group': 'DXGRP', 'fwd_mode': 'FBB'})
        # a partner new here: no group from the file (the factory value '' comes with the defaults)
        self.assertNotIn('fwd_bl_group', new['fwd_bbs_cfg']['MD3BBS'])
        self.assertEqual(new['user'], 'MD9BBS')
        self.assertEqual(sorted(kept), ['bbs_main.fwd_bbs_cfg.MD2BBS.fwd_bl_group',
                                        'bbs_main.fwd_bbs_cfg.MD3BBS.fwd_bl_group',
                                        'bbs_main.fwd_bl_groups_ok'])

    def test_new_partner_gets_factory_value(self):
        merged = T._with_defaults(getNew_BBS_FWD_cfg(), {'fwd_mode': 'AUTO'})
        self.assertEqual(merged['fwd_bl_group'], '')


if __name__ == '__main__':
    unittest.main()
