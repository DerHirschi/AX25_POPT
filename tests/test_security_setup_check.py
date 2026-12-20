"""
Security Center C3: setup check (core/security/setup_check.py) - hints become notices in the area 'setup',
a hint that went away is closed as done, other areas register own checks. IPs from RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest

from core.security import setup_check
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from tests.test_security_core import Clock, make_engine


class CheckCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.admin = SecurityAdmin(self.eng)
        self.api = SecurityAPI(self.eng, self.admin)
        self.admin.protect_add('192.0.2.0/24', 'lan', save=False)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def setup_notices(self, state='open'):
        return {n['key']: n for n in self.eng.notices.list() if n['area'] == 'setup' and n['state'] == state}


class TestChecks(CheckCase):
    def test_open_service_without_whitelist(self):
        self.eng.register_service('tnc_emu', proto='tcp', port_id=2, local=('0.0.0.0', 10093))
        self.eng.register_service('pipe', proto='tcp', port_id=3, local=('127.0.0.1', 10094))
        hints = setup_check.check_open_services(self.eng, self.clock())
        self.assertEqual([h['obj'] for h in hints], ['tnc_emu:2'])
        self.admin.set_whitelist('tnc_emu', True, ['192.0.2.0/24'], save=False)
        self.assertEqual(setup_check.check_open_services(self.eng, self.clock()), [])

    def test_wide_proxy_off_and_empty_protect(self):
        cfg = self.admin.get_cfg()
        cfg['trusted_proxies'] = {'web_sys': [{'net': '198.51.100.0/22', 'note': ''}]}
        self.assertEqual(self.admin.set_cfg(cfg, save=False), [])
        self.assertEqual(len(setup_check.check_proxies(self.eng, self.clock())), 1)
        self.assertEqual(setup_check.check_enabled(self.eng, self.clock()), [])
        self.admin.update(save=False, enabled=False)
        self.assertEqual(setup_check.check_enabled(self.eng, self.clock())[0]['severity'], 'alarm')
        self.assertEqual(setup_check.check_protect_empty(self.eng, self.clock()), [])

    def test_old_permanent_ban(self):
        self.eng.ban('203.0.113.70', 0, reason='old')
        self.assertEqual(setup_check.check_old_permanent(self.eng, self.clock()), [])
        self.clock.add(181 * 86400)
        self.assertEqual(setup_check.check_old_permanent(self.eng, self.clock())[0]['args']['n'], 1)

    def test_host_key_mode(self):
        path = os.path.join(self.dir, 'host_mask.key')
        with open(path, 'w') as f:
            f.write('x')
        os.chmod(path, 0o600)
        self.assertEqual(setup_check.check_host_key(self.eng, 0, path), [])
        os.chmod(path, 0o644)
        self.assertEqual(setup_check.check_host_key(self.eng, 0, path)[0]['severity'], 'alarm')
        self.assertEqual(setup_check.check_host_key(self.eng, 0, path + '.missing'), [])

    def test_warn_rule_fired(self):
        self.admin.set_rule('cmd_probe', mode='warn', save=False)
        for _ in range(25):
            self.eng.report('cli', '203.0.113.71', 'cmd_unknown', 2)
        self.eng.pump()
        hints = setup_check.check_warn_rules_with_alerts(self.eng, self.clock())
        self.assertEqual([h['obj'] for h in hints], ['cmd_probe'])


class TestRun(CheckCase):
    def test_hints_become_notices_and_close_by_themselves(self):
        self.eng.register_service('tnc_emu', proto='tcp', port_id=2, local=('0.0.0.0', 10093))
        self.assertGreaterEqual(self.admin.run_checks(), 1)
        self.assertIn('setup|open_service|tnc_emu:2', self.setup_notices())
        self.admin.run_checks()                                            # again: counted, not doubled
        self.assertEqual(self.setup_notices()['setup|open_service|tnc_emu:2']['count'], 2)
        self.admin.set_whitelist('tnc_emu', True, ['192.0.2.0/24'], save=False)
        self.admin.run_checks()
        self.assertNotIn('setup|open_service|tnc_emu:2', self.setup_notices())
        self.assertIn('setup|open_service|tnc_emu:2', self.setup_notices('done'))

    def test_registered_check_and_errors(self):
        self.api.register_check('web', lambda: [setup_check.hint('web_plain', 'web_sys', 'System web without TLS',
                                                                 severity='alarm')])

        def broken():
            raise RuntimeError('boom')

        self.api.register_check('broken', broken)
        errors = self.eng.errors
        self.admin.run_checks()
        self.assertIn('setup|web_plain|web_sys', self.setup_notices())
        self.assertEqual(self.eng.errors, errors + 1)
        self.assertIsNone(NullSecurity().register_check('x', lambda: []))

    def test_fix_off_and_unknown(self):
        self.admin.update(save=False, enabled=False)
        self.admin.run_checks()
        self.assertIn('setup|off|', self.setup_notices())
        self.assertTrue(self.admin.fix_hint('off', who='GUI'))
        self.assertTrue(self.eng.cfg['enabled'])
        self.assertIn('setup|off|', self.setup_notices('done'))
        self.assertFalse(self.admin.fix_hint('protect_empty', who='GUI'))      # no one-click fix

    def test_texts_exist_for_every_check(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY
        from gui.security import model
        for check in ('off', 'warn_rule', 'open_service', 'wide_proxy', 'protect_empty', 'old_permanent', 'f2b',
                      'host_key'):
            self.assertEqual(len(STR_TABLE_SECURITY[f'sec_hint_{check}']), 11, check)
        for kind in model.FIXABLE_HINTS:
            self.assertIn(kind, setup_check.FIXABLE)
            self.assertIn(f'sec_fix_confirm_{kind}', STR_TABLE_SECURITY)
        hint = setup_check.check_open_services
        self.eng.register_service('pipe', proto='tcp', port_id=4, local=('::', 10095))
        text = model.notice_text(dict(hint(self.eng, 0)[0], text_key='sec_hint_open_service'),
                                 s=lambda k: STR_TABLE_SECURITY[k][1])
        self.assertEqual(text, 'pipe (port 4) listens on all addresses (TCP 10095) without whitelist.')

    def test_runs_hourly_in_tick(self):
        calls = []
        self.api.register_check('count', lambda: calls.append(1) or [])
        self.eng.tick()
        self.assertEqual(calls, [])                                       # not at once after start
        self.clock.add(61)
        self.eng.tick()
        self.eng.tick()
        self.assertEqual(len(calls), 1)
        self.clock.add(3601)
        self.eng.tick()
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()
