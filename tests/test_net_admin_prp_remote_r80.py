"""
R80 (prp.md D.11, PRP_GPIO.md, SECURITY>PRP-97, KOORDINATION>CORE-214, PRP>CORE-12): the PRP console and remote
GPIO for a remote admin through the core while gui.remote_system is on. Tables, the step-up per op and the audit
(never a console line's text, the GPIO pin as a number).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import commands, net_admin

REMOTE = ('prp.shell_check', 'prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove',
          'prp.shell_brake_lift', 'prp.shell_client', 'prp.shell_client_send', 'prp.gpio_client',
          'prp.gpio_client_send')


def need(name, **args):
    return net_admin.step_up_need(SimpleNamespace(name=name), args)


class Tables(unittest.TestCase):
    def test_remote_system_not_core_only(self):
        for name in REMOTE:
            with self.subTest(name):
                self.assertNotIn(name, net_admin.CORE_ONLY)
                self.assertIn(name, net_admin.REMOTE_SYSTEM)

    def test_shell_state_free(self):
        self.assertNotIn('prp.shell_state', net_admin.CORE_ONLY)
        self.assertNotIn('prp.shell_state', net_admin.REMOTE_SYSTEM)
        self.assertIn('prp.shell_state', net_admin.SAFE_REMOTE)
        self.assertEqual(need('prp.shell_state'), '')


class StepUp(unittest.TestCase):
    """ the table of prp.md D.11 """

    def test_console(self):
        self.assertEqual(need('prp.shell_client_send', op='open', ch_id=1, uid='u', line=''), 'always')
        for op in ('line', 'intr', 'close', 'poll'):
            self.assertEqual(need('prp.shell_client_send', op=op, ch_id=1, uid='u', line='x'), 'switch', op)
        self.assertEqual(need('prp.shell_client', ch_id=1, uid='u'), '')
        self.assertEqual(need('prp.shell_check'), '')

    def test_settings_keys_brake(self):
        with mock.patch.object(net_admin, '_prp_shell_on', return_value=False):
            self.assertEqual(need('prp.shell_set', on=True), 'always')         # off -> on
        with mock.patch.object(net_admin, '_prp_shell_on', return_value=True):
            self.assertEqual(need('prp.shell_set', on=True), 'switch')         # apply with the console on (PRP-13)
        with mock.patch('prp.prp_shell.ui_port._cfg', side_effect=OSError('x')), self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(net_admin._prp_shell_on())                         # a read error is off
        self.assertEqual(need('prp.shell_set', on=False), 'switch')
        self.assertEqual(need('prp.shell_set', idle_min=5), 'switch')
        self.assertEqual(need('prp.shell_brake_lift'), 'switch')
        for name in ('prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove'):
            self.assertEqual(need(name, own='MD1ABC', peer='MD2ABC'), 'always', name)

    def test_gpio(self):
        for op in ('set', 'pulse'):
            self.assertEqual(need('prp.gpio_client_send', peer='MD2ABC', op=op, pin=17, value=1), 'switch', op)
        for op in ('open', 'close', 'tick', 'refresh', 'interval', 'discard'):
            self.assertEqual(need('prp.gpio_client_send', peer='MD2ABC', op=op), '', op)
        self.assertEqual(need('prp.gpio_client', peer='MD2ABC'), '')


class Audit(unittest.TestCase):
    """ PRP>CORE-12 """

    def test_console_line_never_in_the_audit(self):
        got = commands._audit_args('prp.shell_client_send', {'ch_id': 1, 'uid': 'u', 'op': 'line',
                                                             'line': 'su geheim-beispiel'})
        self.assertEqual((got['line'], got['line_len']), ('***', 18))
        self.assertEqual(got['op'], 'line')
        self.assertNotIn('geheim', str(got))

    def test_gpio_pin_as_number(self):
        got = commands._audit_args('prp.gpio_client_send', {'peer': 'MD2ABC', 'op': 'set', 'pin': 17, 'value': 1})
        self.assertEqual((got['pin'], got['value'], got['op'], got['peer']), (17, 1, 'set', 'MD2ABC'))

    def test_pin_elsewhere_stays_masked(self):
        self.assertEqual(commands._audit_args('x.other', {'pin': 1234})['pin'], '***')
        self.assertEqual(commands._audit_args('prp.gpio_client_send', {'pin': '17'})['pin'], '***')    # no text

    def test_audit_plain_guard(self):
        self.assertEqual(commands.AUDIT_PLAIN, {'prp.gpio_client_send': ('pin',)},
                         'AUDIT_PLAIN: each new entry needs a reading of DEV-Security (SECURITY>CORE-163)')


class SecretArgs(unittest.TestCase):
    """ SECURITY>CORE-164 MUSS: a secret in the arguments only over a transport that may carry it """
    ARGS = {'own': 'MD1ABC', 'peer': 'MD2ABC', 'secret': '0123456789abcdef0123456789abcdef'}

    def entry(self):
        return SimpleNamespace(name='prp.shell_key_set', local_only=True)

    def refusal(self, rec, origin='net'):
        with mock.patch.object(net_admin, 'remote_system_on', return_value=True):
            return net_admin.refusal(self.entry(), origin, 'admin', dict(self.ARGS), rec)

    def test_guard(self):
        self.assertEqual(net_admin.SECRET_ARGS, {'prp.shell_key_set': ('secret',)},
                         'SECRET_ARGS: each new entry needs a reading of DEV-Security (SECURITY>CORE-164)')
        self.assertIn('prp.shell_key_set', net_admin.ARG_RULES)

    def test_clear_line_refused_and_audited(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            for plain in (None, False, lambda: None, lambda: False, lambda: 1):
                with self.subTest(plain=plain):
                    rec = SimpleNamespace(account='MD1ABC', plain=plain)
                    self.assertEqual(self.refusal(rec), net_admin.SECRET_ARG_TEXT)
            self.assertEqual(self.refusal(None), net_admin.SECRET_ARG_TEXT)
        self.assertIn('make a new key', net_admin.SECRET_ARG_TEXT)
        for call in sec.audit.call_args_list:
            self.assertEqual(call.args[:2], ('gui', 'secret_refused'))
            self.assertEqual((call.kwargs['why'], call.kwargs['name']), ('no_tls', 'prp.shell_key_set'))
            self.assertNotIn(self.ARGS['secret'], str(call))

    def test_error_in_the_check_refused(self):
        def boom():
            raise RuntimeError('x')
        with mock.patch('core.security.get_security'), self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(self.refusal(SimpleNamespace(plain=boom)), net_admin.SECRET_ARG_TEXT)

    def test_safe_transport_and_local(self):
        self.assertEqual(self.refusal(SimpleNamespace(plain=lambda: True)), '')
        self.assertEqual(self.refusal(SimpleNamespace(plain=True)), '')
        self.assertEqual(self.refusal(None, origin='local'), '')


if __name__ == '__main__':
    unittest.main()
