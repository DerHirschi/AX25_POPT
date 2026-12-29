import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 145 F3: the facade of the FTP code secrets - admin, local_only; a placeholder until DEV-UserDB has the field.
R80 (P176, SECURITY>KOORDINATION-781): a remote admin may use them - state without a secret, delete with step-up,
make only with a granted reveal (refused before anything is made), the secret once to that admin.
Counter check: with secret_result on make removed, or the state answering the secret, TestRemote fails."""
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
    def test_admin_local_only_open_for_a_remote_admin(self):
        for name in NAMES:
            table = queries.QUERIES if name.endswith('_state') else commands.COMMANDS
            entry = table[name]
            self.assertEqual(entry.role, 'admin', name)
            self.assertTrue(entry.local_only, name)
            self.assertNotIn(name, net_admin.CORE_ONLY, name)
        self.assertIs(commands.COMMANDS['userdb.ftp_code_make'].secret_result, True)
        self.assertFalse(queries.QUERIES['userdb.ftp_code_state'].secret_result, 'no secret in the state')

    def test_step_up(self):
        make, delete = (commands.COMMANDS[n] for n in ('userdb.ftp_code_make', 'userdb.ftp_code_delete'))
        self.assertIn(net_admin.step_up_need(make, {'call': 'MD1ABC'}, None), ('always', 'switch'))
        self.assertEqual(net_admin.step_up_need(delete, {'call': 'MD1ABC'}, None), 'switch')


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



try:
    from tests.test_ui_port_secret_read_r69 import Gate
except ImportError:
    from test_ui_port_secret_read_r69 import Gate


class TestRemote(Gate):
    """ the real names over a NetSession (admin MD1ADM): what reaches the remote admin, the audit and the log """

    def setUp(self):
        super().setUp()
        from ax25.ax25_ft.ftp import ftp_auth
        self.db = FakeDb()
        self.core.get_userDB = lambda: self.db
        self.secret = ftp_auth.secret_text(bytes(range(1, 21)))

    def leaked(self, text) -> bool:
        """ the secret or a part of it (otpauth line, a quarter of the Base32) in text """
        text = str(text)
        return 'otpauth' in text or any(self.secret[i:i + 8] in text for i in range(0, len(self.secret) - 7))

    def step_up_need(self):
        return net_admin.step_up_need(commands.COMMANDS['userdb.ftp_code_make'], {'call': 'MD1ABC'}, None)

    def test_state_over_the_net_has_no_secret(self):
        from test_ui_port_s2_facade import tasker_round
        self.db.ftp_code_make('MD1ABC')
        tasker_round(self.core)
        got = self.net.query('userdb.ftp_code_state', call='MD1ABC')
        self.assertEqual(got, {'call': 'MD1ABC', 'set': True, 'ready': True})
        self.assertFalse(self.leaked(got))
        self.assertEqual(self.audits(), [], 'no reveal: nothing read')

    def test_delete_over_the_net(self):
        self.db.ftp_code_make('MD1ABC')
        with self.assertLogs('', 'INFO') as logs:
            done = self.done_of(self.net, lambda: self.net.call('userdb.ftp_code_delete', call='MD1ABC'))
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.db.secrets, {})
        out = '\n'.join(logs.output)
        self.assertIn('net:MD1ADM (admin) userdb.ftp_code_delete: MD1ABC', out)
        self.assertNotIn('local sysop', out)
        nets = [c for c in self.sec.audit.call_args_list if c.args[:2] == ('gui', 'net_command')]
        self.assertTrue(any(c.kwargs.get('command') == 'userdb.ftp_code_delete' and c.kwargs.get('call') == 'MD1ADM'
                            for c in nets), nets)

    def test_delete_needs_the_step_up_while_the_switch_is_on(self):
        self.db.ftp_code_make('MD1ABC')
        self.switch(True)
        with self.assertRaises(commands.CommandRefused) as ctx:
            self.net.call('userdb.ftp_code_delete', call='MD1ABC')
        self.assertIn('StepUpRequired', str(ctx.exception))
        self.assertIn('MD1ABC', self.db.secrets, 'nothing deleted')

    def test_make_without_reveal_refused_before_anything_is_made(self):
        with self.assertRaises(commands.CommandRefused) as ctx:
            self.net.call('userdb.ftp_code_make', call='MD1ABC')
        self.assertIn(commands.SECRET_REFUSED, str(ctx.exception), 'the text of the gate, not "local only"')
        self.assertEqual(self.db.secrets, {}, 'no code that nobody sees')

    def test_make_with_reveal_once_to_that_admin(self):
        if self.step_up_need() == 'always':
            self.rec().mark_step_up()
        with self.assertLogs('', 'DEBUG') as logs:
            done = self.done_of(self.net, lambda: self.net.call_reveal('userdb.ftp_code_make', call='MD1ABC'))
        self.assertEqual((done['ok'], done.get('secret')), (True, True), done)
        self.assertEqual(done['result'], {'call': 'MD1ABC', 'secret': self.secret})
        self.assertIn('MD1ABC', self.db.secrets)
        self.assertFalse(self.leaked('\n'.join(logs.output)), 'never in a log')
        self.assertFalse(self.leaked(self.sec.audit.call_args_list), 'never in an audit line')
        self.assertFalse(self.leaked(self.sec.notice.call_args_list), 'never in a notice')
        (read,) = self.audits()
        self.assertEqual((read.kwargs['entry'], read.kwargs['target']), ('userdb.ftp_code_make', 'call=MD1ABC'))

    def test_make_always_asks_the_step_up(self):
        if self.step_up_need() != 'always':
            self.skipTest("DEV-Core put userdb.ftp_code_make in STEP_UP only ('switch')")
        with self.assertRaises(commands.CommandRefused) as ctx:
            self.net.call_reveal('userdb.ftp_code_make', call='MD1ABC')
        self.assertIn('StepUpRequired', str(ctx.exception))
        self.assertEqual(self.db.secrets, {})

    def test_make_with_the_switch_on_needs_the_step_up_first(self):
        self.switch(True)
        with self.assertRaises(commands.CommandRefused):
            self.net.call_reveal('userdb.ftp_code_make', call='MD1ABC')
        self.assertEqual((self.db.secrets, self.audits()), ({}, []))

    def test_local_gui_unchanged(self):
        with self.assertLogs('', 'INFO') as logs:
            done = self.done_of(self.loc, lambda: self.loc.call('userdb.ftp_code_make', call='MD1ABC'))
        self.assertEqual(done['result']['secret'], self.secret)
        self.assertIn('local sysop (admin) userdb.ftp_code_make: MD1ABC', '\n'.join(logs.output))
        self.assertEqual(self.audits(), [], 'local: no gate, no audit')


if __name__ == '__main__':
    unittest.main()
