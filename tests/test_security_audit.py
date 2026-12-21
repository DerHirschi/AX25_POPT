"""
A5: audit channel sec.audit(service, action, call, ip, **detail) - own archive audit_YYYY-MM.jsonl, no rules,
no bans, written also while the security system is switched off; secrets never reach the archive.
IPs from RFC 5737 only, calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest

from core.security.api import NullSecurity, SecurityAPI
from core.security.admin import SecurityAdmin
from core.security.store import SecurityStore
from tests.test_security_core import Clock, make_engine

IP = '192.0.2.61'


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.api = SecurityAPI(self.eng, SecurityAdmin(self.eng))

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_logs_audit_r20_throttle_and_secret_words(self):
        # LOGS>SECURITY-1 S2/S7: many audits of one action give one log line; code/session/sid/auth stay out
        with self.assertLogs('PoPT', level='INFO') as logs:
            for _ in range(20):
                self.api.audit('web_sys', 'login_fail_logs_s2', call='MD1ABC', ip=IP, web_code='1', session='s',
                               sid='x', auth_hdr='y', page='admin')
        self.assertEqual(sum('login_fail_logs_s2' in line for line in logs.output), 1)
        detail = self.eng._audit[-1].get('detail') or {}
        self.assertEqual(detail, {'page': 'admin'})
        self.assertEqual(len(self.eng._audit), 20)                     # every record is kept, only the log is quiet

    def test_record_archive_and_snapshot(self):
        self.eng.store.start()
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.api.audit('web_sys', 'cfg_set', call='MD1ABCDEFGHIJKL', ip=IP, path='security.rules',
                           password='x', sys_pw='y', session_token='z', api_key='k', note='n' * 500, ok=True)
        self.eng.store.stop()
        recs = self.api.load_archive('audit', self.clock.now - 10, self.clock.now + 10)
        self.assertEqual(len(recs), 1)
        rec = recs[0]
        self.assertEqual((rec['service'], rec['action'], rec['call'], rec['ip']), ('web_sys', 'cfg_set',
                                                                                  'MD1ABCDEFGHI', IP))
        self.assertEqual(sorted(rec['detail']), ['note', 'ok', 'path'])         # secrets dropped
        self.assertEqual(len(rec['detail']['note']), 200)
        self.assertTrue(any(name.startswith('audit_') for name in os.listdir(self.dir)))
        line = '\n'.join(logs.output)
        self.assertIn('Security audit: web_sys cfg_set by MD1ABCDEFGHI from host-', line)
        self.assertNotIn(IP, line)                                              # hosts masked in the log
        self.eng.publish_snapshot()
        self.assertEqual(self.api.snapshot()['audit'][-1]['action'], 'cfg_set')

    def test_no_rules_no_bans_also_when_disabled(self):
        self.eng.apply_cfg(dict(self.eng.cfg, enabled=False))
        for _ in range(50):
            self.api.audit('web_sys', 'login_fail', ip=IP)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP))
        self.assertEqual(list(self.eng._alerts), [])
        self.assertEqual(len(self.eng._audit), 50)

    def test_never_raises(self):
        class Bad:
            def __str__(self):
                raise RuntimeError('boom')
        with self.assertLogs('PoPT', level='ERROR'):
            self.api.audit('web_sys', Bad())
        NullSecurity().audit('web_sys', 'x', ip=IP)

    def test_archive_names_only(self):
        store = SecurityStore(self.dir)
        self.assertEqual(store.load_range('../x', 0, 1e12), [])
        self.assertEqual(list(store.iter_newest('../x', 0, 1e12)), [])



class TestC1AdminAudit(unittest.TestCase):
    """ C1: every change by a person goes to the audit - where from, who, what. """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.eng = make_engine(Clock(), self.dir)
        self.admin = SecurityAdmin(self.eng)
        self.api = SecurityAPI(self.eng, self.admin)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def last(self):
        return self.eng._audit[-1]

    def test_who_parts(self):
        from core.security.admin import who_parts
        self.assertEqual(who_parts('GUI'), ('gui', ''))
        self.assertEqual(who_parts('CLI MD8TES'), ('cli', 'MD8TES'))
        self.assertEqual(who_parts(''), ('api', ''))

    def test_rule_change_with_paths(self):
        self.assertEqual(self.admin.set_rule('login_fail', mode='ban', service='telnet', who='CLI MD8TES',
                                             save=False), [])
        rec = self.last()
        self.assertEqual((rec['service'], rec['action'], rec['call']), ('cli', 'sec_rule', 'MD8TES'))
        self.assertEqual(rec['detail']['rule'], 'login_fail')
        self.assertIn('rules.login_fail.per_service.telnet', rec['detail']['c1'])

    def test_no_change_no_record_and_errors_no_record(self):
        before = len(self.eng._audit)
        self.admin.set_cfg(self.admin.get_cfg(), save=False, who='GUI')
        self.assertNotEqual(self.admin.set_rule('flood', mode='nonsense', who='GUI'), [])
        self.assertEqual(len(self.eng._audit), before)

    def test_many_changes_are_cut(self):
        from core.security.admin import AUDIT_CHANGES
        cfg = self.admin.get_cfg()
        for rule in cfg['rules'].values():
            rule['mode'] = 'off'
            rule['count'] = rule.get('count', 1) + 1
        self.admin.set_cfg(cfg, save=False, who='GUI')
        detail = self.last()['detail']
        self.assertEqual(detail['changed'], AUDIT_CHANGES + detail['more'])
        self.assertIn(f'c{AUDIT_CHANGES}', detail)
        self.assertNotIn(f'c{AUDIT_CHANGES + 1}', detail)

    def test_lists_bans_calls(self):
        self.admin.protect_add('198.51.100.0/24', 'lan', save=False, who='GUI')
        self.assertEqual(self.last()['action'], 'sec_protect')
        self.admin.set_whitelist('telnet', True, ['203.0.113.0/24'], save=False, who='GUI')
        self.assertEqual((self.last()['action'], self.last()['detail']['svc']), ('sec_whitelist', 'telnet'))
        ban, _err = self.api.ban(IP, 600, reason='scan', note='CLI MD8TES')
        self.assertTrue(ban)
        rec = self.last()
        self.assertEqual((rec['service'], rec['action'], rec['call'], rec['detail']['target']),
                         ('cli', 'sec_ban', 'MD8TES', IP))
        self.assertTrue(self.api.unban(IP, who='GUI'))
        self.assertEqual(self.last()['action'], 'sec_unban')
        self.api.block_call('MD2BAD', 2, 'all', None, 'flood', who='GUI')
        self.assertEqual((self.last()['action'], self.last()['detail']['target']), ('sec_call_block', 'MD2BAD'))
        self.api.unblock_call('MD2BAD', 'all', who='GUI')
        self.assertEqual(self.last()['action'], 'sec_call_unblock')
        n = len(self.eng._audit)
        self.assertFalse(self.api.unban(IP, who='GUI'))                  # nothing done: no record
        self.assertEqual(len(self.eng._audit), n)

    def test_model_rows_filter(self):
        from gui.security import model
        self.api.ban(IP, 600, reason='scan', who='GUI')
        self.admin.set_rule('flood', mode='off', who='CLI MD8TES', save=False)
        recs = list(self.eng._audit)
        rows = model.audit_rows(recs)
        self.assertEqual([r[1][2] for r in rows], ['sec_rule', 'sec_ban'])          # newest first
        self.assertEqual([r[1][2] for r in model.audit_rows(recs, origin='gui')], ['sec_ban'])
        self.assertEqual(len(model.audit_rows(recs, text='md8tes')), 1)
        self.assertEqual(model.audit_origins(recs), ['cli', 'gui'])

if __name__ == '__main__':
    unittest.main()
