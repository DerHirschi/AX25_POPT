"""
R83 (DEV-Web review W2-1, KOORDINATION): chan.priv_login carries login_cmd, the text PoPT sends to the peer node for
the Priv (SYS) login - it may hold a password ('SYS <pw>'). The net audit (commands._audit_args, also the security
audit line net_command) names only its length, like a console line; the Priv password itself stays '***'. Values
invented.
"""
import unittest

import core.ui_port.conn_port  # noqa: F401  registers chan.priv_login
from core.ui_port import commands

ARGS = {'ch_id': 3, 'sys_pw': 'geheim123', 'attempts': 3, 'fill': 20, 'login_cmd': 'SYS geheim123'}


class PrivLoginAuditTest(unittest.TestCase):
    def test_login_cmd_never_in_the_audit(self):
        out = commands._audit_args('chan.priv_login', dict(ARGS))
        self.assertNotIn('geheim123', repr(out))
        self.assertEqual(out['login_cmd'], '***')
        self.assertEqual(out['login_cmd_len'], len(ARGS['login_cmd']))
        self.assertEqual(out['sys_pw'], '***')
        self.assertEqual((out['ch_id'], out['attempts'], out['fill']), (3, 3, 20))

    def test_the_audit_lines_of_a_net_command(self):
        """ the real path: _audit_net -> log hook and the security audit line net_command """
        from types import SimpleNamespace
        from unittest import mock
        lines = []
        commands.set_audit_hook(lambda *a: lines.append(a))
        self.addCleanup(commands.set_audit_hook, None)
        sec = mock.Mock()
        rec = SimpleNamespace(id='c1', account='MD5ADM', peer='192.0.2.7')
        with mock.patch('core.security.get_security', return_value=sec):
            commands._audit_net('c1', 'admin', 'chan.priv_login', dict(ARGS), rec=rec)
        self.assertEqual(len(lines), 1)
        self.assertTrue(sec.audit.called)
        self.assertNotIn('geheim123', repr(lines) + repr(sec.audit.call_args_list))
        self.assertIn('login_cmd_len', repr(sec.audit.call_args_list))

if __name__ == '__main__':
    unittest.main()
