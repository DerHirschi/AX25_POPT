import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R71 #4 (list check before the release): F5 asks for the password every time, end to end.

N173 F5 = B: giving another account the admin role and setting the password of another admin account are
allowed from the net, always with step-up (whatever gui.step_up says). net_admin.STEP_UP_ALWAYS is empty on
purpose: F5 depends on the arguments, and net_admin._account_step_up asks rights_manager.f5_action. These tests
run the real net_admin and the real rights_manager against a fake user DB - no mock of f5_action, so a change on
either side that loses F5 shows here. Calls invented (MD<n>xxx); nothing is written to data/.
"""
import types
import unittest
from unittest import mock

from core.ui_port import net_admin
from UserDB import UserDBmain
from UserDB import rights_manager as rm

from test_rights_net_admin_r68 import LEVELS, PW, _client, _FakeDB

OWN = 'MD1AAA'


def _entry(name):
    return types.SimpleNamespace(name=name, local_only=True)


class TestF5AlwaysAsks(unittest.TestCase):

    def setUp(self):
        self.db = _FakeDB({OWN: _client(OWN, 'admin', pw=True), 'MD2BBB': _client('MD2BBB', 'admin', pw=True),
                           'MD3CCC': _client('MD3CCC', 'operator', pw=True)})
        cfg = mock.Mock(global_rights={'default_level': 'basic', 'block_list': []}, right_level_tab=LEVELS)
        for target, attr, value in ((rm, '_cfg', mock.Mock(return_value=cfg)),
                                    (UserDBmain, 'USER_DB', self.db)):
            p = mock.patch.object(target, attr, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', return_value=mock.Mock())
        p.start()
        self.addCleanup(p.stop)
        self.rec = types.SimpleNamespace(account=OWN + '-3', peer='192.0.2.10')

    def need(self, name, **args):
        return net_admin.step_up_need(_entry(name), args, self.rec)

    def refused(self, name, **args):
        return net_admin.refusal(_entry(name), 'net', 'admin', args, self.rec)

    def test_admin_to_another_account(self):
        for call, password in (('MD3CCC', ''), ('MD9NEW', PW)):
            with self.subTest(call=call):
                args = {'call': call, 'role': 'admin', 'password': password}
                self.assertEqual(self.refused('userdb.sysweb_access_set', **args), '', 'F5 is allowed remotely')
                self.assertEqual(self.need('userdb.sysweb_access_set', **args), 'always')

    def test_password_of_another_admin(self):
        for role in ('admin', 'viewer'):
            with self.subTest(role=role):
                args = {'call': 'MD2BBB', 'role': role, 'password': PW}
                self.assertEqual(self.refused('userdb.sysweb_access_set', **args), '')
                self.assertEqual(self.need('userdb.sysweb_access_set', **args), 'always')

    def test_always_whatever_the_switch(self):
        """'always' is decided before gui.step_up is looked at: the switch never comes into it"""
        args = {'call': 'MD3CCC', 'role': 'admin', 'password': ''}
        for on in (False, True):
            with self.subTest(step_up=on), mock.patch.object(net_admin, 'STEP_UP', frozenset() if not on
                                                             else net_admin.STEP_UP):
                self.assertEqual(self.need('userdb.sysweb_access_set', **args), 'always')

    def test_notice_each_time(self):
        kind, text = net_admin.plan_notice(_entry('userdb.sysweb_access_set'),
                                           {'call': 'MD3CCC', 'role': 'admin', 'password': ''}, self.rec)
        self.assertEqual(kind, 'remote_admin_grant')
        self.assertIn('MD3CCC', text)
        kind, _text = net_admin.plan_notice(_entry('userdb.sysweb_access_set'),
                                            {'call': 'MD2BBB', 'role': 'admin', 'password': PW}, self.rec)
        self.assertEqual(kind, 'remote_admin_pw')
        self.assertNotIn(PW, _text)

    def test_counter_checks_not_f5(self):
        """an operator's new password asks only with the switch; a non-admin role without a password not at all"""
        self.assertEqual(self.need('userdb.sysweb_access_set', call='MD3CCC', role='operator', password=PW),
                         'switch')
        self.assertEqual(self.need('userdb.sysweb_access_set', call='MD3CCC', role='viewer', password=''),
                         'switch')     # in STEP_UP by name (a role): asks with the switch, never 'always'
        self.assertIsNone(net_admin.plan_notice(_entry('userdb.sysweb_access_set'),
                                                {'call': 'MD3CCC', 'role': 'viewer', 'password': ''}, self.rec))

    def test_own_account_stays_core_only(self):
        self.assertEqual(self.refused('userdb.sysweb_access_set', call=OWN, role='admin', password=PW),
                         net_admin.CORE_ONLY_TEXT)

    def test_helper_failing_asks(self):
        """fail-closed: f5_action raising (bad arguments) gives 'always', never a silent run"""
        self.assertEqual(self.need('userdb.sysweb_access_set', role='admin'), 'always')

    # KOORDINATION R71 (after SECURITY>KOORDINATION-458): the other passwords of another admin's call
    PW_CMDS = (('userdb.prp_password_set', {'password': PW}), ('userdb.sys_password_set', {'password': PW}),
               ('userdb.mail_pw_set', {'password': PW}), ('userdb.mail_pw_clear', {}),
               ('userdb.telnet_access_set', {'mode': 'password', 'password': PW}),
               ('userdb.telnet_password_clear', {}),
               # SECURITY>KOORDINATION-462: the GUI password cleared, the mail server password, entry_set pw fields
               ('userdb.sysweb_password_clear', {}), ('bbs.mailsrv_set_pw', {'password': PW}),
               ('userdb.entry_set', {'fields': {'sys_pw': PW}}), ('userdb.entry_set', {'fields': {'bbs_pw': ''}}))

    def test_other_passwords_of_another_admin_always(self):
        for name, extra in self.PW_CMDS:
            with self.subTest(name=name):
                args = dict(extra, call='MD2BBB-4')
                self.assertEqual(self.refused(name, **args), '', 'allowed remotely')
                self.assertEqual(self.need(name, **args), 'always')
                kind, text = net_admin.plan_notice(_entry(name), args, self.rec)
                self.assertEqual(kind, 'remote_admin_pw')
                self.assertNotIn(PW, text)

    def test_other_passwords_of_a_non_admin_or_own_only_the_switch(self):
        for name, extra in self.PW_CMDS:
            for call in ('MD3CCC', 'MD9NEW', OWN, OWN + '-7'):
                with self.subTest(name=name, call=call):
                    args = dict(extra, call=call)
                    self.assertNotEqual(self.need(name, **args), 'always')    # the switch (or nothing) as before
                    self.assertIsNone(net_admin.plan_notice(_entry(name), args, self.rec))

    def test_entry_set_without_a_password_field_is_no_f5(self):
        args = {'call': 'MD2BBB', 'fields': {'Name': 'x'}}
        self.assertEqual(rm.f5_action('userdb.entry_set', args, OWN, self.db), '')
        self.assertNotEqual(self.need('userdb.entry_set', **args), 'always')

    def test_every_password_command_is_known(self):
        """ ratchet: a facade command whose name says password (pw, password) is F5 or named here with a reason """
        import re
        from core.ui_port import areas
        from core.ui_port.commands import COMMANDS
        areas.load()
        not_f5 = {'gui.own_password_set': 'the own password, with the old one (D)'}
        names = {n for n in COMMANDS if re.search(r'(^|[._])(pw|password)([._]|$)', n)}
        self.assertEqual(sorted(n for n in names if n not in rm.F5_CMDS and n not in not_f5), [])

    def test_telnet_mode_alone_is_no_password(self):
        args = {'call': 'MD2BBB', 'mode': 'off', 'password': ''}
        self.assertEqual(self.need('userdb.telnet_access_set', **args), 'switch')
        self.assertEqual(rm.f5_action('userdb.telnet_access_set', args, OWN, self.db), '')

    def test_unrelated_names_never_read_args(self):
        self.assertEqual(rm.f5_action('security.cfg_set', {}, OWN, self.db), '')
        self.assertEqual(self.need('core.quit'), 'switch')

    def test_set_is_empty_on_purpose(self):
        self.assertEqual(net_admin.STEP_UP_ALWAYS, frozenset(),
                         'F5 is decided by f5_action; a name here asks every time - update this test and SKIZZE §5')


if __name__ == '__main__':
    unittest.main()
