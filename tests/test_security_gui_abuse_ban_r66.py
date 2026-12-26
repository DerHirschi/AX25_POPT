import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
http_abuse on the remote GUI listener bans (KOORDINATION>SECURITY R66, answer to SECURITY>KOORDINATION-373).

- factory values: http_abuse@gui ban, 10 in 60 s; web_bbs/web_sys keep warn (user N47 F1)
- engine: 10 proxy heads / slow requests from one address -> ban with the ban time of the rule; 9 -> nothing;
  the same on web_sys -> warn only (counter-check); loopback is never banned
- migration step 6: a stored per_service of an older file (no 'gui') gets the gui values of login_fail and
  http_abuse once; values the sysop set stay; a file without per_service is left alone
"""
import shutil
import tempfile
import unittest

from cfg import cfg_migrate as M
from core.security.config import getNew_security_cfg, normalize_security_cfg
from core.security.rules import RULE_DEFS, build_rules
from tests.test_security_core import Clock, make_engine

IP_A = '203.0.113.31'           # RFC 5737
IP_B = '198.51.100.32'


class TestDefaults(unittest.TestCase):
    def test_gui_bans_web_areas_warn(self):
        rules = build_rules(getNew_security_cfg()['rules'])
        gui = rules['http_abuse'].at('gui')
        self.assertEqual((gui.mode, gui.count, gui.window), ('ban', 10, 60.0))
        self.assertEqual(rules['http_abuse'].at('web_sys').mode, 'warn')
        self.assertEqual(rules['http_abuse'].at('web_bbs').mode, 'warn')
        self.assertEqual(rules['http_abuse'].mode, 'warn')

    def test_migration_values_match_the_rules(self):     # the frozen values of step 6 are the factory values
        for rule_id, values in M.GUI_RULE_VALUES_6.items():
            self.assertEqual(RULE_DEFS[rule_id]['per_service']['gui'], values, rule_id)


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)

    def tearDown(self):
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def bad(self, service, ip, num, event='http_bad', detail='proxy_header'):
        for _ in range(num):
            self.eng.report(service, ip, event, detail=detail)
            self.clock.add(1)
        self.eng.pump()

    def test_ten_proxy_heads_ban(self):
        self.bad('gui', IP_A, 9)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.bad('gui', IP_A, 1)
        ban = self.eng.bans.get(IP_A)
        self.assertEqual((ban['rule'], ban['service']), ('http_abuse', 'gui'))
        minutes = getNew_security_cfg()['ban_base_min']        # the ban time of the existing rule
        self.assertAlmostEqual(ban['until'] - self.clock.now, minutes * 60, delta=2)

    def test_slow_client_counts(self):
        self.bad('gui', IP_A, 5)
        self.bad('gui', IP_A, 5, event='slow_client', detail='')
        self.assertTrue(self.eng.bans.is_banned(IP_A))

    def test_web_sys_only_warns(self):            # counter-check: N47 F1 unchanged
        self.bad('web_sys', IP_B, 12)
        self.assertFalse(self.eng.bans.is_banned(IP_B))
        self.assertIn(('http_abuse', 'web_sys', 'warn'),
                      [(a['rule'], a['service'], a['mode']) for a in self.eng._alerts])

    def test_loopback_never_banned(self):
        eng = make_engine(self.clock, self.dir, protect_private=True)
        try:
            for _ in range(20):
                eng.report('gui', '127.0.0.1', 'http_bad', detail='proxy_header')
                self.clock.add(1)
            eng.pump()
            self.assertFalse(eng.bans.is_banned('127.0.0.1'))
        finally:
            eng.f2b.set_enabled(False)


def _old_file(per_login=None, per_abuse=None):
    sec = getNew_security_cfg()
    sec['rules']['login_fail']['per_service'] = per_login if per_login is not None else {
        'web_sys': {'count': 3, 'window': 3600, 'mode': 'ban'}}
    sec['rules']['http_abuse']['per_service'] = per_abuse if per_abuse is not None else {
        'web_sys': {'count': 10, 'window': 60}}
    return {M.SCHEMA_KEY: 5, M.STEPS_KEY: [1, 2, 3, 4, 5], 'security': sec}


class TestMigration(unittest.TestCase):
    def test_old_file_gets_gui_values(self):
        cfg = _old_file()
        M.migrate_main_cfg(cfg, backup=False)
        rules = build_rules(normalize_security_cfg(cfg['security'])['rules'])
        self.assertEqual(rules['http_abuse'].at('gui').mode, 'ban')
        login = rules['login_fail'].at('gui')
        self.assertEqual((login.mode, login.count, login.window), ('ban', 3, 3600.0))
        self.assertEqual(rules['http_abuse'].at('web_sys').mode, 'warn')     # the rest untouched
        self.assertIn(6, cfg[M.STEPS_KEY])

    def test_without_step_gui_falls_to_the_rule(self):      # counter-check: what step 6 repairs
        cfg = _old_file()
        rules = build_rules(normalize_security_cfg(cfg['security'])['rules'])
        self.assertIs(rules['http_abuse'].at('gui'), rules['http_abuse'])
        self.assertEqual(rules['http_abuse'].at('gui').mode, 'warn')

    def test_sysop_values_stay(self):
        own = {'gui': {'count': 50, 'window': 60, 'mode': 'warn'}}
        cfg = _old_file(per_abuse=dict(own))
        M.migrate_main_cfg(cfg, backup=False)
        self.assertEqual(cfg['security']['rules']['http_abuse']['per_service'], own)

    def test_runs_once(self):
        cfg = _old_file()
        M.migrate_main_cfg(cfg, backup=False)
        del cfg['security']['rules']['http_abuse']['per_service']['gui']      # the sysop deletes it later
        cfg[M.SCHEMA_KEY] = 5                                                  # downgrade keeps the list
        M.migrate_main_cfg(cfg, backup=False)
        self.assertNotIn('gui', cfg['security']['rules']['http_abuse']['per_service'])

    def test_odd_files_never_raise(self):
        for sec in (None, 'x', {}, {'rules': 'x'}, {'rules': {'http_abuse': 'x'}},
                    {'rules': {'http_abuse': {'per_service': 'x'}}}):
            cfg = {M.SCHEMA_KEY: 5, M.STEPS_KEY: [1, 2, 3, 4, 5], 'security': sec}
            M.migrate_main_cfg(cfg, backup=False)
            self.assertEqual(cfg['security'], sec)
        cfg = {M.SCHEMA_KEY: 5, M.STEPS_KEY: [1, 2, 3, 4, 5]}
        M.migrate_main_cfg(cfg, backup=False)
        self.assertNotIn('security', cfg)


if __name__ == '__main__':
    unittest.main()
