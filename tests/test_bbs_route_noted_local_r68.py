""" spec 3.16 (R68, KOORDINATION): bbs_main.pn_route_change_noted - the PN route pairs the BBS told the sysop about -
    is state of this station: not in a config export, never taken from an import, never written by the remote
    admin (PRP), and a settings copy (GUI, web, wizard, facade: BBS.apply_cfg -> bbs_cfg_check.prepare) neither
    sets nor clears it. Invented calls only. """
import cli  # noqa: F401  (import order)
import json
import unittest

from bbs import bbs_cfg_check
from cfg import cfg_schema
from cfg.schema import RUNTIME_SUBKEYS

KEY = 'pn_route_change_noted'
DAY = 'pn_route_change_day'
PAIRS = ['MD2HUB>MD3BBS', 'MD2HUB>MD6BBS']


class TestLocalOnly(unittest.TestCase):
    def test_runtime_sub_key(self):
        for key in (KEY, DAY):
            self.assertIn(key, RUNTIME_SUBKEYS['bbs_main'])
            self.assertTrue(cfg_schema.is_runtime_path(f'bbs_main.{key}'))

    def test_not_in_the_export(self):
        from cfg import cfg_transfer
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        bbs = dict(cfg.get_BBS_cfg())
        bbs[KEY] = list(PAIRS)
        bbs[DAY] = ['2026-12-26', 3]
        cfg.set_BBS_cfg(bbs)
        for secrets in (False, True):
            text = cfg_transfer.dumps_export(cfg_transfer.build_export(cfg, None, with_secrets=secrets))
            text = text if isinstance(text, str) else text.decode('utf-8', 'replace')
            self.assertNotIn(KEY, text)
            self.assertNotIn(DAY, text)
            self.assertNotIn('MD2HUB>MD3BBS', text)

    def test_prp_admin_locked(self):
        from prp.prp_admin import prpAdmin_fields as f
        self.assertNotEqual(f.lock_reason(f'bbs_main.{KEY}'), '')
        self.assertNotEqual(f.lock_reason(f'bbs_main.{DAY}'), '')
        from prp.prp_admin.cfg_apply import keep_runtime_subkeys
        kept = keep_runtime_subkeys('bbs_main', {KEY: ['MD9EVL>MD3BBS'], 'user': 'MD1BBS'}, {KEY: list(PAIRS)})
        self.assertEqual(kept[KEY], PAIRS)
        gone = keep_runtime_subkeys('bbs_main', {KEY: ['MD9EVL>MD3BBS']}, {})
        self.assertNotIn(KEY, gone)

    def test_settings_copy_keeps_the_live_value(self):
        new = bbs_cfg_check.merge_runtime({'user': 'MD1BBS', KEY: ['MD9EVL>MD3BBS']}, {KEY: list(PAIRS)})
        self.assertEqual(new[KEY], PAIRS)
        new = bbs_cfg_check.merge_runtime({'user': 'MD1BBS', KEY: ['MD9EVL>MD3BBS']}, {'user': 'MD1BBS'})
        self.assertNotIn(KEY, new)
        new = bbs_cfg_check.merge_runtime({'user': 'MD1BBS'}, {KEY: list(PAIRS)})
        self.assertEqual(new[KEY], PAIRS)                         # an old window copy does not clear it
        self.assertEqual(json.dumps(PAIRS), json.dumps(new[KEY]))
        new = bbs_cfg_check.merge_runtime({DAY: ['2026-12-26', 0]}, {DAY: ['2026-12-26', 5]})
        self.assertEqual(new[DAY], ['2026-12-26', 5])           # a settings copy does not reset the daily cap


if __name__ == '__main__':
    unittest.main()
