import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 145 F3 (RECHTE>FILETRANSFER-2): the facade of the FTP code secrets - admin, local only, core only; the
secret once, never to the network; a placeholder until DEV-UserDB has the field."""
import unittest
from types import SimpleNamespace

from core.ui_port import commands, net_admin, queries
from core.ui_port.jobs import JobFailed

try:
    from tests.test_ui_port_s2_facade import fake_core
    from tests.ui_port_area_check import AreaContract
except ImportError:
    from test_ui_port_s2_facade import fake_core
    from ui_port_area_check import AreaContract

import ax25.ax25_ft.ftp.ftp_ui_port  # noqa: F401,E402  (registers the names)

NAMES = ('userdb.ftp_code_make', 'userdb.ftp_code_delete', 'userdb.ftp_code_state')


class FakeDb:
    def __init__(self):
        self.secrets = {}

    def ftp_code_make(self, base):
        self.secrets[base] = bytes(range(1, 21))
        return self.secrets[base]

    def ftp_code_delete(self, base):
        self.secrets.pop(base, None)

    def ftp_code_secret_of(self, base):
        return self.secrets.get(base)


class TestContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_ft.ftp.ftp_ui_port'
    AREA = 'userdb'
    SAMPLE_ARGS = {'call': 'MD1ABC'}

    def make_core(self):
        core = fake_core()
        core.get_userDB = lambda: FakeDb()
        return core


class TestRules(unittest.TestCase):
    def test_admin_local_core_only(self):
        for name in NAMES:
            table = queries.QUERIES if name.endswith('_state') else commands.COMMANDS
            entry = table[name]
            self.assertEqual(entry.role, 'admin', name)
            self.assertTrue(entry.local_only, name)
            self.assertIn(name, net_admin.CORE_ONLY, name)
        self.assertTrue(commands.COMMANDS['userdb.ftp_code_make'].secret_result)


class TestRun(unittest.TestCase):
    def setUp(self):
        self.db = FakeDb()
        self.core = SimpleNamespace(get_userDB=lambda: self.db)

    def run_(self, name, **args):
        table = queries.QUERIES if name.endswith('_state') else commands.COMMANDS
        return table[name].fnc(self.core, **args)

    def test_make_state_delete(self):
        self.assertEqual(self.run_('userdb.ftp_code_state', call='md1abc-7'),
                         {'call': 'MD1ABC', 'set': False, 'ready': True})
        with self.assertLogs('', 'INFO') as logs:
            got = self.run_('userdb.ftp_code_make', call='MD1ABC-7')
        from ax25.ax25_ft.ftp import ftp_auth
        self.assertEqual(got, {'call': 'MD1ABC', 'secret': ftp_auth.secret_text(bytes(range(1, 21)))})
        self.assertNotIn(got['secret'], '\n'.join(logs.output), 'the secret is never logged')
        state = self.run_('userdb.ftp_code_state', call='MD1ABC')
        self.assertEqual(state, {'call': 'MD1ABC', 'set': True, 'ready': True})
        self.assertNotIn('secret', state)
        self.run_('userdb.ftp_code_delete', call='MD1ABC')
        self.assertFalse(self.run_('userdb.ftp_code_state', call='MD1ABC')['set'])

    def test_placeholder_without_the_field(self):
        self.core = SimpleNamespace(get_userDB=lambda: object())
        for name in ('userdb.ftp_code_make', 'userdb.ftp_code_delete'):
            with self.assertRaises(JobFailed) as cm:
                self.run_(name, call='MD1ABC')
            self.assertIn('ftp_code_not_ready', str(cm.exception))
        self.assertEqual(self.run_('userdb.ftp_code_state', call='MD1ABC')['ready'], False)

    def test_bad_call(self):
        with self.assertRaises(ValueError):
            self.run_('userdb.ftp_code_make', call='../x')
        self.assertEqual(self.db.secrets, {})


if __name__ == '__main__':
    unittest.main()
