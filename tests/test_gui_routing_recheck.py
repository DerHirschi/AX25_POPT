import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing check tab: recheck gap field (core key recheck_min, DEV-NetRom aed52a32) and the effective value."""
import unittest

from cfg.string_tab_routing import STR_TABLE_ROUTING
from core.routing.config import CHECK_LIMITS
from gui.routing import check_model as cm

TEXTS = {'rt_check_recheck_eff': 'eff {} min', 'rt_check_recheck_auto': '(auto)'}


class TestRecheck(unittest.TestCase):
    def test_strings(self):
        for key in ('rt_check_lim_recheck_min', 'rt_check_tip_recheck_min', 'rt_check_recheck_eff',
                    'rt_check_recheck_auto'):
            self.assertEqual(len(STR_TABLE_ROUTING[key]), 11, key)
            self.assertTrue(all(STR_TABLE_ROUTING[key]), key)
        self.assertTrue(all('{}' in t for t in STR_TABLE_ROUTING['rt_check_recheck_eff']))

    def test_field_only_with_the_core_key(self):
        self.assertEqual('recheck_min' in cm.LIMITS, 'recheck_min' in CHECK_LIMITS)
        if 'recheck_min' in cm.LIMITS:
            self.assertEqual(cm.LIMITS.index('recheck_min'), cm.LIMITS.index('fail_window') + 1)

    def test_effective_text(self):
        s = TEXTS.get
        self.assertEqual(cm.recheck_text({}, s), '')                                      # older core
        self.assertEqual(cm.recheck_text({'recheck_gap': 600, 'cfg': {'recheck_min': 0}}, s), 'eff 10 min (auto)')
        self.assertEqual(cm.recheck_text({'recheck_gap': 1800, 'cfg': {'recheck_min': 30}}, s), 'eff 30 min')
        self.assertEqual(cm.recheck_text({'recheck_gap': 'x'}, s), '')


if __name__ == '__main__':
    unittest.main()
