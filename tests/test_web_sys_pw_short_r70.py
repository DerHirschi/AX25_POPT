"""R70 (KOORDINATION>WEB-28, SECURITY>KOORDINATION-433): a System-Web login of an admin with a password shorter
than 12 characters (set before the rule) stands; DEV-Rechte's notice (rights_manager.note_short_admin_password)
asks to change it, the login answer says pw_short and the page shows a line. Never the password in a log or the
answer; a failing helper never stops the login. Operator and viewer: no hint.
Counter check: without the call of the helper or without pw_short the tests fail. Calls MD<n>xxx, loopback only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from UserDB import rights_manager
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_auth import SysAccounts
from tests import test_web_sys as tws

SHORT = 'MD1-short-9'           # 11 characters, under GUI_ADMIN_PW_MIN_LEN
LONG = 'MD1-long-pw-1234'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Env(tws.TestSysApi):
    def setUp(self):
        super().setUp()
        self.db = tws.FakeDB(
            MD1SHT=SimpleNamespace(gui_role='admin', gui_pw_hash=hash_web_password(SHORT), blocked=False),
            MD1LNG=SimpleNamespace(gui_role='admin', gui_pw_hash=hash_web_password(LONG), blocked=False),
            MD2OPR=SimpleNamespace(gui_role='operator', gui_pw_hash=hash_web_password(SHORT), blocked=False))
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), tws.StubFacade())
        self.notes = []
        p = mock.patch.object(rights_manager, 'note_short_admin_password',
                              lambda call, role, pw: self.notes.append((call, role, len(pw))) or True)
        p.start()
        self.addCleanup(p.stop)


# the inherited tests of TestSysApi are not run again here
for _name in [n for n in dir(tws.TestSysApi) if n.startswith('test_')]:
    setattr(Env, _name, None)


class TestShortPassword(Env):
    def test_short_admin_password_hint(self):
        self.assertLess(len(SHORT), rights_manager.GUI_ADMIN_PW_MIN_LEN)
        status, data, _cookie = self.login('MD1SHT', SHORT)
        self.assertEqual(status, 200)
        self.assertIs(data['pw_short'], True)
        self.assertEqual(self.notes, [('MD1SHT', 'admin', len(SHORT))])
        self.assertNotIn(SHORT, repr(data))

    def test_long_password_no_hint(self):
        status, data, _cookie = self.login('MD1LNG', LONG)
        self.assertEqual(status, 200)
        self.assertIs(data['pw_short'], False)

    def test_operator_no_hint(self):
        status, data, _cookie = self.login('MD2OPR', SHORT)
        self.assertEqual((status, data['pw_short']), (200, False))

    def test_wrong_password_no_helper(self):
        self.assertEqual(self.login('MD1SHT', 'Wrong-pw-1')[0], 401)
        self.assertEqual(self.notes, [])

    def test_failing_helper_keeps_the_login(self):
        with mock.patch.object(rights_manager, 'note_short_admin_password', side_effect=RuntimeError('x')):
            status, data, _cookie = self.login('MD1SHT', SHORT)
        self.assertEqual((status, data['pw_short']), (200, False))


class TestPage(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, 'web', 'static', 'sys', name), encoding='utf-8') as f:
            return f.read()

    def test_line_and_script(self):
        html, js = self.read('index.html'), self.read('sys.js')
        self.assertIn('id="pw-short"', html)
        self.assertIn('kürzer als 12 Zeichen', html)
        self.assertIn("$('pw-short').hidden = r.data.pw_short !== true", js)
        self.assertIn("$('pw-short').hidden = true", js)        # hidden again at the next login form


if __name__ == '__main__':
    unittest.main()
