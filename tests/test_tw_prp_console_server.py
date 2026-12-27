"""
Testwache PRIO 104 (KOORDINATION): blind tests of the ShellServer against prp.md appendix D - the order of the
checks of D.5 (with two failing at once the first one answers), check 3 root also at runtime (an open shell ends
when PoPT runs as root without admin_shell_root_ok; with it, the notice prp_shell_root), D.9 fail-closed: without
a written audit line the line never reaches the shell ('audit unavailable'), and an open without its audit leaves
no shell. Harness of DEV-PRP's test_prp_shell_k3 (fake admin, fake security). Linux only (a real /bin/sh).
"""
import cli  # noqa: F401
import os
import tempfile
import time
import unittest
from unittest import mock

from prp.prp_shell import server as srv
from tests import test_prp_shell_k3 as k3

FIRST = 'shell off'
ORDER = (('switch', 'shell off'), ('platform', 'no console on this platform'),
         ('root', 'PoPT runs as root, see settings'))


@unittest.skipUnless(k3.LINUX, 'a real /bin/sh')
class Order(k3._Base):
    def break_check(self, what):
        if what == 'switch':
            self.cfg['admin_shell'] = False
        elif what == 'platform':
            self.plat.return_value = False
        elif what == 'root':
            self.root.return_value = True
            self.cfg['admin_shell_root_ok'] = False
        elif what == 'call':
            self.cfg['admin_shell_calls'] = ['MD9OTH']

    def reset(self):
        self.cfg.update(admin_shell=True, admin_shell_calls=[k3.ADMIN], admin_shell_root_ok=False)
        self.plat.return_value, self.root.return_value = True, False
        self.admin.remote_logged_in, self.admin.has_admin_access = True, True

    def test_first_failing_check_answers(self):
        names = [n for n, _r in ORDER] + ['call']
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                with self.subTest(first=a, second=b):
                    self.reset()
                    self.break_check(a)
                    self.break_check(b)
                    want = dict(ORDER).get(a, 'call not released for the shell')
                    self.assertEqual(self.req('open')[0]['reason'], want)
                    self.assertIsNone(self.server.session)

    def test_login_before_reasons(self):
        """ checks 1-3 fail, check 4 too: only 'refused' """
        for a, _r in ORDER:
            with self.subTest(a=a):
                self.reset()
                self.break_check(a)
                self.admin.remote_logged_in = False
                self.assertEqual(self.req('open')[0], {'status': 'error', 'reason': 'refused'})

    def test_all_pass_opens(self):
        ans, _c = self.req('open')
        self.assertEqual(ans['status'], 'ok', ans)
        self.assertIsNotNone(self.server.session)


@unittest.skipUnless(k3.LINUX, 'a real /bin/sh')
class RootAtRuntime(k3._Base):
    def test_root_without_switch_ends_open_shell(self):
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.root.return_value = True
        ans, _c = self.req('line', d='echo x')
        self.assertIsNone(self.server.session, ans)
        self.assertEqual(ans, {'status': 'error', 'reason': 'PoPT runs as root, see settings'})
        self.assertIsNone(srv.active_server(), 'the one shell of the instance is free again')

    def test_root_with_switch_keeps_and_notices(self):
        self.cfg['admin_shell_root_ok'] = True
        self.root.return_value = True
        self.assertEqual(self.req('open')[0]['status'], 'ok')
        self.assertIn('prp_shell_root', self.sec.kinds())
        ans, _c = self.req('line', d='echo x')
        self.assertIsNotNone(self.server.session, ans)
        self.cfg['admin_shell_root_ok'] = False                 # switch taken back: the shell ends
        ans, _c = self.req('poll')
        self.assertIsNone(self.server.session)


@unittest.skipUnless(k3.LINUX, 'a real /bin/sh')
class AuditUnavailable(k3._Base):
    def marker(self):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__('shutil').rmtree(d, True))
        return os.path.join(d, 'ran')

    def wait_out(self):
        for _ in range(30):
            self.req('poll')
            time.sleep(0.1)

    def test_line_not_passed_without_audit(self):
        for broken in ('fail_audit', 'healthy'):
            with self.subTest(broken=broken):
                self.server.close()
                self.sec.fail_audit, self.sec.healthy = False, True
                self.assertEqual(self.req('open')[0]['status'], 'ok')
                if broken == 'fail_audit':
                    self.sec.fail_audit = True
                else:
                    self.sec.healthy = False
                path = self.marker()
                ans, _c = self.req('line', d=f'touch {path}')
                self.assertEqual(ans.get('reason'), 'audit unavailable', ans)
                time.sleep(0.5)
                self.assertFalse(os.path.exists(path), 'the line reached the shell')
                self.assertTrue(any(k == 'prp_shell_audit' for k in self.sec.kinds()))
        self.sec.fail_audit, self.sec.healthy = False, True
        path = self.marker()
        self.assertEqual(self.req('line', d=f'touch {path}')[0].get('status'), 'ok')    # counter-check
        for _ in range(30):
            if os.path.exists(path):
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(path), 'with a healthy audit the line runs')

    def test_open_without_audit_no_shell(self):
        self.sec.healthy = False
        ans, _c = self.req('open')
        self.assertEqual(ans.get('reason'), 'audit unavailable', ans)
        self.assertIsNone(self.server.session)
        self.assertIsNone(srv.active_server())


if __name__ == '__main__':
    unittest.main()
