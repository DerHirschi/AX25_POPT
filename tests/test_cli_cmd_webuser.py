"""WEBUSER (sysop, BBS web accounts, PLAN_WEB W2 / B-0230) with a fake of web.register."""
import unittest
from unittest.mock import patch

from cli.cli_commands import cli_cmd_webuser as wu
from cli_fake import make_cli


class FakeAccounts:
    def __init__(self, rows):
        self.rows = rows

    def list_accounts(self):
        return list(self.rows)


class FakeReg:
    def __init__(self):
        self.accounts = FakeAccounts([
            {'call': 'MD1ABC', 'state': 'limited', 'pw_set': '2026-12-20', 'blocked': False},
            {'call': 'MD2XYZ', 'state': 'full', 'pw_set': '2026-12-01', 'blocked': True}])
        self.calls = []

    def list_open(self):
        return [{'call': 'MD3OPN', 'minutes': 7, 'ip': '192.0.2.10'}]

    def sysop_set_state(self, call, state, by='sysop'):
        self.calls.append(('state', call, state, by))
        return call != 'MD9NOA'

    def sysop_reset(self, call, by='sysop'):
        self.calls.append(('reset', call, by))
        return call != 'MD9NOA'


class TestWebUser(unittest.TestCase):
    def _run(self, words, sys_login=True, reg='fake'):
        c, _ = make_cli('NODE', sysop=sys_login)
        self.reg = FakeReg() if reg == 'fake' else reg
        c._parameter = [w.encode() for w in words]
        with patch.object(wu, 'web_registrations', return_value=self.reg):
            return c, c._webuser_cmds.cmd_webuser()

    def test_sys_login_required(self):
        c, out = self._run([], sys_login=False)
        self.assertIn('Sysop login (SYS) required', out)
        self.assertNotIn('WEBUSER', c.get_allowed_cmds())
        c, _ = self._run([])
        self.assertIn('WEBUSER', c.get_allowed_cmds())

    def test_routing_sysop_or_level_is_not_enough(self):
        c, _ = make_cli('NODE', sysop=False)
        c.rights_manager.is_cli_right.return_value = True                 # routing_sysop / 'all'
        c.rights_manager.get_allowed_cli_commands.return_value = list(c._command_set)
        self.assertNotIn('WEBUSER', c.get_allowed_cmds())

    def test_list_accounts_and_open(self):
        _, out = self._run([])
        self.assertIn('MD1ABC', out)
        self.assertIn('limited (read only)', out)
        self.assertIn('MD2XYZ', out)
        _, out = self._run(['o'])
        self.assertIn('MD3OPN', out)
        self.assertIn('192.0.2.10', out)
        for line in out.split('\r'):
            self.assertLessEqual(len(line), 79)

    def test_set_state_and_reset(self):
        c, out = self._run(['md1abc', 'full'])
        self.assertIn('MD1ABC: web account full', out)
        self.assertEqual(self.reg.calls[0][:3], ('state', 'MD1ABC', 'full'))
        self.assertTrue(self.reg.calls[0][3].startswith('CLI'))
        _, out = self._run(['MD1ABC', 'L'])
        self.assertEqual(self.reg.calls[0][2], 'limited')
        _, out = self._run(['MD1ABC', 'RESET'])
        self.assertIn('registers again by radio', out)
        _, out = self._run(['MD9NOA', 'OFF'])
        self.assertIn('no confirmed web account', out)
        _, out = self._run(['MD9NOA', 'RESET'])
        self.assertIn('no web account', out)

    def test_bad_syntax_and_no_web(self):
        for words in (['MD1ABC'], ['MD1ABC', 'DELETE'], ['a', 'b', 'c']):
            _, out = self._run(words)
            self.assertIn('WEBUSER [O |', out)
            self.assertEqual(self.reg.calls, [])
        _, out = self._run([], reg=None)
        self.assertEqual(out, wu.NOT_ACTIVE)

    def test_error_in_web_gives_short_text(self):
        reg = FakeReg()
        reg.list_open = lambda: 1 / 0
        _, out = self._run(['O'], reg=reg)
        self.assertIn('error, see log', out)

    def test_without_web_package(self):
        with patch.dict('sys.modules', {'web': None}):
            self.assertIsNone(wu.web_registrations())


if __name__ == '__main__':
    unittest.main()
