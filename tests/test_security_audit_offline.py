""" audit_offline (KOORDINATION>SECURITY-60, for core/console_access --set-password/--set-level): one audit line
in the engine's own archive file without a running engine; same format, owner only, never secrets, never raises,
lines of two writers never mixed. Counter checks: the engine's record looks the same. Invented calls (MD<n>xxx). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch

from core.security import audit_file
from core.security.audit_file import audit_offline, make_audit_entry
from core.security.store import month_key
from tests.test_security_core import Clock, make_engine

T0 = 1798000000.0       # a fixed time (2026-12)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_audit_off_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, 'security')

    def lines(self, t=T0):
        with open(os.path.join(self.path, f'audit_{month_key(t)}.jsonl'), encoding='utf-8') as file:
            return [json.loads(line) for line in file.read().splitlines()]


class TestOffline(Base):
    def test_one_line_in_the_engine_file(self):
        with self.assertLogs('PoPT', 'INFO'):
            ok = audit_offline('web_sys', 'gui_pw_set', call='MD1ABC', role='admin', path=self.path,
                               clock=lambda: T0)
        self.assertTrue(ok)
        self.assertEqual(self.lines(), [{'t': T0, 'service': 'web_sys', 'action': 'gui_pw_set', 'call': 'MD1ABC',
                                         'ip': '', 'detail': {'by': 'console', 'role': 'admin'}}])

    def test_same_format_as_the_engine(self):
        clock = Clock(T0)
        eng = make_engine(clock, self.path)
        eng.audit('web_sys', 'gui_pw_set', call='MD1ABC', by='console', role='admin')
        audit_offline('web_sys', 'gui_pw_set', call='MD1ABC', role='admin', path=self.path, clock=lambda: T0)
        self.assertEqual(list(eng._audit)[-1], self.lines()[0])

    def test_secrets_dropped(self):
        audit_offline('web_sys', 'gui_pw_set', call='MD1ABC', password='k3x9qwz7', pw_hash='x', token='y',
                      role='admin', path=self.path, clock=lambda: T0)
        raw = open(os.path.join(self.path, f'audit_{month_key(T0)}.jsonl'), encoding='utf-8').read()
        self.assertNotIn('k3x9qwz7', raw)
        self.assertEqual(self.lines()[0]['detail'], {'by': 'console', 'role': 'admin'})

    @unittest.skipIf(os.name != 'posix', 'file modes')
    def test_owner_only(self):
        audit_offline('rights', 'level_set', call='MD1ABC', path=self.path, clock=lambda: T0)
        fname = os.path.join(self.path, f'audit_{month_key(T0)}.jsonl')
        self.assertEqual(stat.S_IMODE(os.stat(fname).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o700)

    @unittest.skipIf(not hasattr(os, 'symlink') or os.name != 'posix', 'symlinks')
    def test_no_symlink_followed(self):
        os.makedirs(self.path)
        target = os.path.join(self.dir, 'elsewhere.txt')
        open(target, 'w').close()
        os.symlink(target, os.path.join(self.path, f'audit_{month_key(T0)}.jsonl'))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(audit_offline('rights', 'level_set', call='MD1ABC', path=self.path,
                                           clock=lambda: T0))
        self.assertEqual(os.path.getsize(target), 0)

    def test_appends_to_existing_lines(self):
        os.makedirs(self.path)
        with open(os.path.join(self.path, f'audit_{month_key(T0)}.jsonl'), 'w', encoding='utf-8') as file:
            file.write(json.dumps({'t': T0 - 1, 'service': 'gui', 'action': 'x', 'call': '', 'ip': ''}) + '\n')
        audit_offline('rights', 'level_set', call='MD1ABC', path=self.path, clock=lambda: T0)
        self.assertEqual([e['action'] for e in self.lines()], ['x', 'level_set'])

    def test_never_raises(self):
        with patch.object(audit_file, 'make_private_dir', side_effect=PermissionError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(audit_offline('rights', 'level_set', call='MD1ABC', path=self.path))

    def test_two_writers_never_mix_lines(self):
        def run(tag):
            for idx in range(100):
                audit_offline('rights', 'level_set', call='MD1ABC', note=tag * 150, n=idx, path=self.path,
                              clock=lambda: T0)
        with patch.object(audit_file.logger, 'info'):
            threads = [threading.Thread(target=run, args=(tag,)) for tag in 'AB']
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        lines = self.lines()
        self.assertEqual(len(lines), 200)
        for ent in lines:
            self.assertIn(ent['detail']['note'], ('A' * 150, 'B' * 150))

    def test_counter_check_engine_audit_unchanged(self):
        eng = make_engine(Clock(T0), self.path)
        eng.audit('web', 'login', call='MD1ABC', ip='192.0.2.5', secret='s', x=1)
        self.assertEqual(list(eng._audit)[-1], make_audit_entry('web', 'login', 'MD1ABC', '192.0.2.5', t=T0,
                                                                 secret='s', x=1))
        self.assertEqual(list(eng._audit)[-1]['detail'], {'x': 1})


if __name__ == '__main__':
    unittest.main()
