import cli  # noqa: F401  (import order: avoids circular imports)
""" SECURITY>KOORDINATION-873 (audit without gaps, after SECURITY>PRP-110): a RESET of a runtime record over the PRP
admin (_RESETTABLE_KEYS, e.g. aprs_node_tab) emptied data with only the answer. Now one audit line like the SET:
service cfg, action reset, the key, way prp.reset, by 'prp:<sysop call>' - never a value; a refused or failed
reset gives none. Each with a counter-check: without the reset's audit call no line. """
import unittest
from unittest.mock import patch

import test_prp_admin_cfg_apply as base
from prp.prp_admin.prp_admin_modules import prpAdminMod_config


class _Sec:
    def __init__(self):
        self.lines = []

    def audit(self, service, action, **fields):
        self.lines.append((service, action, fields))


class PRPResetAudit(base.PRPAdminCfgApplyTest):
    """ the module and core stand-ins of test_prp_admin_cfg_apply; only the tests below run here (load_tests) """

    def _reset(self, key, off=False):
        self.mod._prp_admin_root.remote_key = 'MD1SYS'
        sec = _Sec()
        with patch('core.security.get_security', return_value=sec):
            if off:
                with patch.object(type(self.mod), '_audit_reset', lambda *_a: None):
                    ret = self._req(op='reset', key=key)
            else:
                ret = self._req(op='reset', key=key)
        return ret, sec.lines

    def test_a_record_reset_gives_one_line_without_a_value(self):
        ret, lines = self._reset('conn_history', off=True)
        self.assertEqual((ret['status'], lines), ('ok', []), 'counter-check: no line without the reset audit')
        ret, lines = self._reset('conn_history')
        self.assertEqual(ret['status'], 'ok')
        self.assertEqual(lines, [('cfg', 'reset', {'by': 'prp:MD1SYS', 'key': 'conn_history', 'way': 'prp.reset'})])

    def test_the_aprs_node_tab(self):
        with patch.object(prpAdminMod_config.aprs_runtime, 'reset_node_tabs', return_value=7):
            ret, lines = self._reset('aprs_node_tab', off=True)
            self.assertEqual((ret['status'], lines), ('ok', []))
            ret, lines = self._reset('aprs_node_tab')
        self.assertEqual((ret['status'], ret['dropped']), ('ok', 7))
        self.assertEqual([(a, f['key'], f['way']) for _s, a, f in lines], [('reset', 'aprs_node_tab', 'prp.reset')])
        self.assertNotIn('7', repr(lines), 'not even the count')

    def test_a_refused_or_failed_reset_gives_none(self):
        ret, lines = self._reset('beacon_tasks')                 # not a runtime record
        self.assertEqual((ret['status'], lines), ('error', []))
        ret, lines = self._reset('')
        self.assertEqual((ret['status'], lines), ('error', []))
        with patch.object(prpAdminMod_config.aprs_runtime, 'reset_node_tabs', side_effect=OSError('disk')):
            ret, lines = self._reset('aprs_node_tab')
        self.assertEqual((ret['status'], lines), ('error', []))

    def test_a_lost_line_never_fails_the_reset(self):
        self.mod._prp_admin_root.remote_key = 'MD1SYS'
        with patch('core.security.get_security', side_effect=RuntimeError('no security')):
            ret = self._req(op='reset', key='conn_history')
        self.assertEqual(ret['status'], 'ok')


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(PRPResetAudit(n) for n in sorted(vars(PRPResetAudit)) if n.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
