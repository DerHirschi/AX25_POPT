import cli  # noqa: F401  (test convention: import order like PoPT)
"""
PRIO 73 R6 (STATISTIK>CONFIG-12): section route_audit_cfg - nine thresholds (schema, not remote, limits equal
core/route_audit/rules.LIMITS) and 'hidden' as runtime state (RUNTIME_SUBKEYS: not exported, kept on import, no
schema entry). An old config without the section gets the factory values. Example call MD1ABC.
"""
import unittest

from cfg import cfg_schema as S
from cfg import cfg_transfer as T
from cfg.route_audit_cfg import (DEFAULTS, LIMITS, REPORT_DEFAULTS, REPORT_LIMITS, getNew_route_audit_cfg,
                                 normalize_route_audit_cfg)
from cfg.schema import RUNTIME_SUBKEYS


def _rules():
    try:
        from core.route_audit import rules
    except ImportError:
        return None
    return rules


class RouteAuditCfg(unittest.TestCase):

    def test_same_as_core(self):
        rules = _rules()
        if rules is None:
            self.skipTest('core/route_audit not in this branch yet')
        self.assertEqual(DEFAULTS, rules.DEFAULTS)
        self.assertEqual(LIMITS, rules.LIMITS)
        self.assertEqual(rules.settings(getNew_route_audit_cfg()), DEFAULTS)

    def test_defaults_and_normalize(self):
        cfg = getNew_route_audit_cfg()
        self.assertEqual(cfg, dict(DEFAULTS, hidden={}, resolved={}, **REPORT_DEFAULTS))    # resolved: BBS-296
        self.assertIsNot(cfg['hidden'], getNew_route_audit_cfg()['hidden'])
        got = normalize_route_audit_cfg({'window_days': 9999, 'a2_bad_pct': -5, 'n1_changes': '7',
                                         'a2_min_tries': True, 'hidden': {'A1:MD1ABC': [1, 'ab']}, 'x': 1})
        self.assertEqual(got['window_days'], 365)
        self.assertEqual(got['a2_bad_pct'], 0)
        self.assertEqual(got['n1_changes'], 6)
        self.assertEqual(got['a2_min_tries'], 5)
        self.assertEqual(got['hidden'], {'A1:MD1ABC': [1, 'ab']})
        self.assertNotIn('x', got)
        self.assertEqual(normalize_route_audit_cfg(None), getNew_route_audit_cfg())

    def test_report_settings(self):
        """ PRIO 89: automatic sysop report off by default, interval clamped, wrong types: default """
        self.assertEqual(REPORT_DEFAULTS, {'report_auto': False, 'report_days': 30})
        got = normalize_route_audit_cfg({'report_auto': True, 'report_days': 9999})
        self.assertEqual((got['report_auto'], got['report_days']), (True, REPORT_LIMITS['report_days'][1]))
        got = normalize_route_audit_cfg({'report_auto': 1, 'report_days': True})
        self.assertEqual((got['report_auto'], got['report_days']), (False, 30))
        self.assertEqual(S.find('route_audit_cfg.report_auto')['type'], 'bool')
        self.assertEqual(S.find('route_audit_cfg.report_days')['range'], REPORT_LIMITS['report_days'])
        self.assertFalse(S.remote_writable('route_audit_cfg.report_auto'))
        self.assertTrue(S.validate('route_audit_cfg.report_days', 30)[0])
        self.assertFalse(S.validate('route_audit_cfg.report_days', 0)[0])

    def test_schema(self):
        for key, limit in LIMITS.items():
            entry = S.find('route_audit_cfg.' + key)
            self.assertEqual((entry['type'], entry['range']), ('int', limit), key)
            self.assertFalse(S.remote_writable('route_audit_cfg.' + key), key)
        self.assertIsNone(S.find('route_audit_cfg.hidden'))
        self.assertTrue(S.validate('route_audit_cfg.n3_dead_h', 48)[0])
        self.assertFalse(S.validate('route_audit_cfg.n3_dead_h', 0)[0])

    def test_hidden_is_runtime(self):
        self.assertIn('hidden', RUNTIME_SUBKEYS['route_audit_cfg'])
        self.assertTrue(S.is_runtime_path('route_audit_cfg.hidden'))
        self.assertIn('route_audit_cfg', dict(T.SECTIONS)['general'])


if __name__ == '__main__':
    unittest.main()
