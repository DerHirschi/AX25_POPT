"""
R83 (VERGABE 29.12. 23:27, lack audit group A): every new BBS key of bbs_cfg_compat.NEW_KEYS has a way to set it in
the GUI - a new key without one fails here. reach_probe / reach_window are set by taking the call window
suggestion over (bbs_forward.md 3.24, partner tab) and ended by a window set by hand: their way is that button.
"""
import os
import re
import unittest

from bbs.bbs_cfg_compat import NEW_KEYS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUI = os.path.join(ROOT, 'gui', 'bbs_gui')
# key -> the module that shows it (a move to another module updates this table)
WAYS = {
    'wp_out': 'netx_model.py', 'wp_out_interval': 'netx_model.py', 'wp_ask_auto': 'netx_model.py',
    'wp_ask_gap_h': 'netx_model.py', 'netx': 'netx_model.py', 'netx_routes': 'netx_model.py',
    'netx_links': 'netx_model.py', 'netx_udb': 'netx_model.py', 'netx_interval': 'netx_model.py',
    'pn_back_route': 'routing_model.py', 'bl_themes': 'guiBBS_General_Settings.py',
    'reach_probe': 'guiBBS_Partner_Settings.py', 'reach_window': 'guiBBS_Partner_Settings.py',
}
BOX_KEYS = 'box_keys_model.py'


def _sources() -> dict:
    out = {}
    for folder, _dirs, files in os.walk(GUI):
        for name in files:
            if name.endswith('.py'):
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    out[name] = f.read()
    return out


class EveryKeyHasAWay(unittest.TestCase):
    def test_every_new_key_is_shown(self):
        from gui.bbs_gui.bbs_settings import box_keys_model as bm
        src = _sources()
        for key in NEW_KEYS:
            with self.subTest(key=key):
                if key in bm.KEYS:
                    continue                                     # the dialog 'Exchange / reroute ...'
                module = WAYS.get(key)
                self.assertIsNotNone(module, f'{key}: no GUI way - add it (or to box_keys_model.KEYS)')
                self.assertRegex(src.get(module, ''), r"['\"]%s['\"]" % re.escape(key))

    def test_counter_a_key_without_way_fails(self):
        from gui.bbs_gui.bbs_settings import box_keys_model as bm
        self.assertNotIn('md9_no_key', bm.KEYS)
        self.assertIsNone(WAYS.get('md9_no_key'))
        self.assertNotRegex(''.join(_sources().values()), r"['\"]md9_no_key['\"]")

    def test_table_has_no_stale_keys(self):
        self.assertEqual(sorted(k for k in WAYS if k not in NEW_KEYS), [])
        self.assertTrue(os.path.isfile(os.path.join(GUI, 'bbs_settings', BOX_KEYS)))


if __name__ == '__main__':
    unittest.main()
