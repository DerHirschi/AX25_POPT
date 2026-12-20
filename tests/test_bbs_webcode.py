"""BOX command WEBCODE <code> (BBS-Web W2, DEV-Web B-0230): only web.register.confirm_code() with the
source call of the connection; refused over Telnet without a proven call. Invented calls only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_user_login as ul
from cli.cli_frontends.cliBOX import BoxCLI
from cli_fake import make_cli


class FakeUserDB:
    def __init__(self, entries):
        self.entries = entries

    def get_entry(self, call, add_new=True):
        return self.entries.get(call)


class TestWebcode(unittest.TestCase):
    def setUp(self):
        ul.reset()
        self.calls = []
        fake = types.ModuleType('web.register')

        def confirm_code(call, code, login_required=False, logged_in=False, channel='', lang='de'):
            self.calls.append(dict(call=call, code=code, login_required=login_required, logged_in=logged_in,
                                   channel=channel, lang=lang))
            return True, 'Web access confirmed.'
        fake.confirm_code = confirm_code
        p = mock.patch.dict(sys.modules, {'web.register': fake})
        p.start()
        self.addCleanup(p.stop)

    def box(self, call='MD3USR-2', entries=None, kind='KISS'):
        c, sent = make_cli('BOX', call=call)
        c._user_db = FakeUserDB(entries or {})
        c._connection.own_port.port_kind = kind
        c._connection.is_local_link = lambda: False
        c._connection.circuit = None
        return c

    def run_cmd(self, c, *params):
        c._parameter = [p.encode() for p in params]
        with self.assertLogs('PoPT', level='INFO'):
            return c._cmd_box_webcode()

    def test_radio_confirms_with_the_source_call(self):
        c = self.box()
        out = self.run_cmd(c, 'K7Q2', 'XZ')
        self.assertIn('Web access confirmed.', out)
        self.assertEqual(self.calls, [dict(call='MD3USR', code='K7Q2 XZ', login_required=False, logged_in=False,
                                           channel='port 0', lang='en')])

    def test_bbs_password_needs_the_login(self):
        c = self.box(entries={'MD3USR': SimpleNamespace(bbs_pw='k3x9qZt7mWb2', bbs_pw_type='MD5')})
        self.run_cmd(c, 'K7Q2')
        self.assertEqual((self.calls[-1]['login_required'], self.calls[-1]['logged_in']), (True, False))
        c._user_login_passed = True
        self.run_cmd(c, 'K7Q2')
        self.assertEqual((self.calls[-1]['login_required'], self.calls[-1]['logged_in']), (True, True))

    def test_telnet_without_proven_call_is_refused(self):
        c = self.box(kind='TELNET')
        out = self.run_cmd(c, 'K7Q2')
        self.assertIn('only over radio or Telnet with password', out)
        self.assertEqual(self.calls, [])

    def test_telnet_with_password_is_allowed(self):
        c = self.box(kind='TELNET')
        with mock.patch.object(BoxCLI, '_telnet_call_proven', return_value=True):
            self.run_cmd(c, 'K7Q2')
        self.assertEqual(self.calls[-1]['channel'], 'telnet')

    def test_without_web_module(self):
        with mock.patch.dict(sys.modules, {'web.register': None}):
            c = self.box()
            c._parameter = [b'K7Q2']
            out = c._cmd_box_webcode()
        self.assertIn('switched off', out)

    def test_code_never_in_the_command_log(self):
        cmd = [cmd for cmd in BoxCLI.CMDS_BOX if cmd.name == 'WEBCODE'][0]
        self.assertEqual(cmd.log_args, 'none')


if __name__ == '__main__':
    unittest.main()
