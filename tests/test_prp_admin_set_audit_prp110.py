import cli  # noqa: F401  (import order: avoids circular imports)
""" SECURITY>PRP-110 SOLL (user line: one audit line per change on every way): a SET over the PRP admin wrote only
the PRP admin log, no audit line. Now the same line as cfg.set of the remote GUI (cfg_port._audit_area): service
cfg, area_set, the area, its changed keys and the path, by 'prp:<sysop call>' - never a value; for bbs_main the
sharing switches besides, with old and new (on/off) and way prp.set. Each way with a counter-check: without the
PRP way's audit call no line. """
import copy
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
    def _audited(self, key, value, off=False):
        """ (answer, audit lines) of one SET over PRP; off: the counter-check - without the PRP way's audit call
        nothing else writes a line (so the line of the test is the PRP way's own) """
        self.mod._prp_admin_root.remote_key = 'MD1SYS'
        sec = _Sec()
        with patch('core.security.get_security', return_value=sec), \
                patch.object(type(self.mod), '_audit_set', lambda *_a: None) if off else _nothing():
            ret = self._set(key, value)
        return ret, sec.lines

    def test_dump_on_over_prp_gives_one_line_without_a_value(self):
        self.assertEqual(self._audited('log_cfg.dump_on', False, off=True)[1], [])      # counter-check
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
        self.assertEqual(self._audited('digi_cfg', {'MD1YYY': {'digi_enabled': True}}, off=True)[1], [])
        ret, lines = self._audited('digi_cfg', {'MD1XXX': {'digi_enabled': True}})
        self.assertEqual(ret['status'], 'ok')
        shown = [(f['area'], f['by'], 'paths' in f) for _s, _a, f in lines]
        self.assertEqual(shown, [('digi_cfg', 'prp:MD1SYS', False)])


class PRPSetAuditWays(PRPSetAudit):
    """ the other ways of _handle_set_checked: the port path (own write, port guard) and bbs_main (the sharing
    switches besides, one line each with old and new, way prp.set - bbs_share_audit) """

    def test_a_port_path(self):
        self.assertEqual(self._audited('port_cfgs.0.parm_T2', 1600, off=True)[1], [])     # counter-check
        ret, lines = self._audited('port_cfgs.0.parm_T2', 1700)
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(len(lines), 1, lines)
        _service, action, fields = lines[0]
        self.assertEqual((action, fields['area'], fields['by']), ('area_set', 'port_cfgs', 'prp:MD1SYS'))
        self.assertEqual(fields['paths'], ['port_cfgs.0.parm_T2'])
        self.assertNotIn('1700', repr(fields), 'never a value')

    def test_a_bbs_sharing_switch_gives_old_and_new_with_the_prp_way(self):
        from bbs.bbs_share_audit import _value
        bbs = copy.deepcopy(self.cfg.get_BBS_cfg())
        was = _value(bbs, 'wp_server')
        flipped = dict(bbs, wp_server=not was)
        ret, lines = self._audited('bbs_main', flipped, off=True)
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(lines, [], 'counter-check: no line without the PRP way')
        back = dict(flipped, wp_server=was)
        ret, lines = self._audited('bbs_main', back)
        self.assertEqual(ret['status'], 'ok')
        share = [f for svc, act, f in lines if (svc, act) == ('bbs', 'sharing_set')]
        self.assertEqual([(f['key'], f['old'], f['new'], f['way']) for f in share],
                         [('wp_server', 'off' if was else 'on', 'on' if was else 'off', 'prp.set')])
        area = [f for svc, act, f in lines if (svc, act) == ('cfg', 'area_set')]
        self.assertEqual([(f['area'], f['by']) for f in area], [('bbs_main', 'prp:MD1SYS')])


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite()
    for cls in (PRPSetAudit, PRPSetAuditWays):
        suite.addTests(cls(n) for n in sorted(vars(cls)) if n.startswith('test_'))
    return suite


if __name__ == '__main__':
    unittest.main()
