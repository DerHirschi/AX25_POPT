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


if __name__ == '__main__':
    unittest.main()
