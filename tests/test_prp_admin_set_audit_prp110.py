import cli  # noqa: F401  (import order: avoids circular imports)
""" SECURITY>PRP-110 SOLL (user line: one audit line per change on every way): a SET over the PRP admin wrote only
the PRP admin log, no audit line. Now the same line as cfg.set of the remote GUI (cfg_port._audit_area): service
cfg, area_set, the area, its changed keys and the path, by 'prp:<sysop call>' - never a value. """
import unittest
from unittest.mock import patch

import test_prp_admin_cfg_apply as base


class _Sec:
    def __init__(self):
        self.lines = []

    def audit(self, service, action, **fields):
        self.lines.append((service, action, fields))


class PRPSetAudit(base.PRPAdminCfgApplyTest):
    """ the module and core stand-ins of test_prp_admin_cfg_apply; only the tests below run here (load_tests) """
    def _audited(self, key, value):
        self.mod._prp_admin_root.remote_key = 'MD1SYS'
        sec = _Sec()
        with patch('core.security.get_security', return_value=sec):
            ret = self._set(key, value)
        return ret, sec.lines

    def test_dump_on_over_prp_gives_one_line_without_a_value(self):
        ret, lines = self._audited('log_cfg.dump_on', True)
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(len(lines), 1, lines)
        service, action, fields = lines[0]
        self.assertEqual((service, action), ('cfg', 'area_set'))
        self.assertEqual(fields['by'], 'prp:MD1SYS')
        self.assertEqual(fields['area'], 'log_cfg')
        self.assertEqual(fields['keys'], ['dump_on'])
        self.assertEqual(fields['paths'], ['log_cfg.dump_on'])
        self.assertNotIn('True', repr(fields), 'never a value')

    def test_the_same_value_again_gives_no_line(self):
        self._audited('log_cfg.dump_on', True)
        ret, lines = self._audited('log_cfg.dump_on', True)
        self.assertEqual((ret['status'], lines), ('ok', []))

    def test_a_refused_set_gives_no_line(self):
        ret, lines = self._audited('security_cfg', {})
        self.assertNotEqual(ret.get('status'), 'ok')
        self.assertEqual(lines, [])

    def test_a_whole_section(self):
        ret, lines = self._audited('digi_cfg', {'MD1XXX': {'digi_enabled': True}})
        self.assertEqual(ret['status'], 'ok')
        shown = [(f['area'], f['by'], 'paths' in f) for _s, _a, f in lines]
        self.assertEqual(shown, [('digi_cfg', 'prp:MD1SYS', False)])


def load_tests(loader, _tests, _pattern):
    names = [n for n in vars(PRPSetAudit) if n.startswith('test_')]
    return unittest.TestSuite(PRPSetAudit(n) for n in sorted(names))


if __name__ == '__main__':
    unittest.main()
