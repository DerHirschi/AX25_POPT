"""Route check: the gap between rechecks of a suspect way can be set directly (recheck_min);
0 keeps the automatic value fail_window / fail_count, never below min_gap."""
import unittest

from core.routing.cli_view import show_check
from core.routing.config import normalize_check_cfg
from core.routing.constants import NETROM
from tests.test_routing_sim import make_engine


class TestRecheckGap(unittest.TestCase):
    def check(self, **cfg):
        eng = make_engine('MD1NOD', 'NOD', [('TEST01', NETROM)])
        eng.check.cfg = normalize_check_cfg(cfg)
        return eng.check

    def test_default_is_automatic(self):
        check = self.check()
        self.assertEqual(check.cfg['recheck_min'], 0)
        self.assertEqual(check.recheck_gap(), 30 * 60 / 3)              # fail_window 30, fail_count 3

    def test_set_directly(self):
        self.assertEqual(self.check(recheck_min=5).recheck_gap(), 300.0)

    def test_never_below_min_gap(self):
        self.assertEqual(self.check(recheck_min=1, min_gap=600).recheck_gap(), 600.0)

    def test_limits(self):
        self.assertEqual(normalize_check_cfg(dict(recheck_min=9999))['recheck_min'], 240)
        self.assertEqual(normalize_check_cfg(dict(recheck_min=-3))['recheck_min'], 0)

    def test_shown_in_route_check_status(self):
        check = self.check(recheck_min=5)
        text = show_check(check.snapshot())
        self.assertIn('Recheck:     every 5 min while suspect (set:', text)
        self.assertIn('(automatic: 3 checks in 30 min', show_check(self.check().snapshot()))

    def test_admin_accepts_the_key(self):
        from core.routing.config import CHECK_LIMITS
        self.assertIn('recheck_min', CHECK_LIMITS)


if __name__ == '__main__':
    unittest.main()
