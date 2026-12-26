"""
Testwache R69 (KOORDINATION>TESTWACHE-86): gui.own_password_set only with the old password, the account always the
login's, behind the login brake; a viewer over the net reaches no other command (whole registry, areas.load()).
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import actions, commands
from core.ui_port.commands import JobFailed

USERS = {'MD5OWN': ('viewer', 'alt-pw-1')}


def check_login(call, pw, user_db=None):
    role, real = USERS.get(call, ('', None))
    return role if real is not None and pw == real else ''


class Fixture(unittest.TestCase):
    def setUp(self):
        self.sets, self.reports, self.changed = [], [], []
        self.wait = 0
        sec = SimpleNamespace(login_wait=lambda area, acc: self.wait,
                              report=lambda *a, **k: self.reports.append((a, k)))
        self.rec = SimpleNamespace(origin='net', account='MD5OWN', peer='192.0.2.7')
        reg = SimpleNamespace(get=lambda cid: self.rec)
        for target, new in (('core.security.get_security', lambda: sec),
                            ('core.ui_port.clients.registry', lambda core: reg),
                            ('core.ui_port.clients.password_changed', lambda acc, cid: self.changed.append(acc)),
                            ('UserDB.rights_manager.check_gui_login', check_login),
                            ('UserDB.rights_manager.set_gui_access',
                             lambda call, role, pw, user_db=None, by='': self.sets.append((call, role, pw, by)) or '')):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager._default_db', lambda: object())
        p.start()
        self.addCleanup(p.stop)

    def run_cmd(self, old, new):
        return actions._own_password_set(object(), 'c1', old, new)


class TestOwnPassword(Fixture):
    def test_right_old_password_changes_own_account(self):
        self.run_cmd('alt-pw-1', 'neu-pw-2')
        self.assertEqual(self.sets, [('MD5OWN', 'viewer', 'neu-pw-2', 'net:MD5OWN')])
        self.assertEqual(self.changed, ['MD5OWN'])

    def test_wrong_old_password_refused_and_reported(self):
        with self.assertRaises(JobFailed):
            self.run_cmd('falsch', 'neu-pw-2')
        self.assertEqual(self.sets, [])
        self.assertEqual([a[0][2] for a in self.reports], ['login_fail'])

    def test_empty_old_password_refused(self):
        with self.assertRaises(JobFailed):
            self.run_cmd('', 'neu-pw-2')
        self.assertEqual(self.sets, [])

    def test_login_brake_refuses_even_the_right_password(self):
        self.wait = 30
        with self.assertRaises(JobFailed):
            self.run_cmd('alt-pw-1', 'neu-pw-2')
        self.assertEqual(self.sets, [])

    def test_local_client_has_no_account(self):
        self.rec.origin = 'local'
        with self.assertRaises(JobFailed):
            self.run_cmd('alt-pw-1', 'neu-pw-2')
        self.assertEqual(self.sets, [])

    def test_same_password_refused(self):
        with self.assertRaises(JobFailed):
            self.run_cmd('alt-pw-1', 'alt-pw-1')
        self.assertEqual(self.sets, [])

    def test_no_account_argument(self):
        self.assertEqual(set(commands.COMMANDS['gui.own_password_set'].args), {'old_password', 'new_password'})


class TestViewerOnlyOwnPassword(unittest.TestCase):
    def test_viewer_net_commands(self):
        from core.ui_port import areas
        areas.load()
        open_to_viewer = sorted(n for n, c in commands.COMMANDS.items()
                                if not c.local_only and c.role == 'viewer')
        self.assertEqual(open_to_viewer, ['gui.own_password_set'])


if __name__ == '__main__':
    unittest.main()
