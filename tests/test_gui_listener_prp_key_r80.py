"""
R80 (SECURITY>CORE-164 1): prp.shell_key_new (secret_result) through a remote GUI listener without TLS: a reveal
is refused by the listener before the core is asked - no key is made, nothing written. Without reveal the core
refuses the secret_result anyway (refuse_secret). Port 0, calls MD<n>xxx.
"""
import unittest
from unittest import mock

import test_gui_listener_loopback_r66 as L


class KeyNewClearLine(L.Env):
    extra = {'host': '0.0.0.0'}             # outside loopback without TLS (N199): clear_net

    def test_reveal_refused_no_key_made(self):
        c = self.conn()
        a = self.ok_login(c)
        with mock.patch('prp.prp_shell.keys.new_key') as new_key:
            for reveal in (True, False):
                with self.subTest(reveal=reveal):
                    body = {'name': 'prp.shell_key_new', 'args': {'own': 'MD1ABC', 'peer': 'MD2ABC'}}
                    if reveal:
                        body['reveal'] = True
                    status, answer, _ = self.send(c, 'POST', '/gui/v1/call', body, a['token'])
                    self.assertEqual(status, 403, answer)
            new_key.assert_not_called()
        refused = [x for x in self.sec.calls if x[0] == 'audit' and x[2] == 'secret_refused']
        self.assertEqual([x[5]['why'] for x in refused], ['no_tls'])


if __name__ == '__main__':
    unittest.main()
