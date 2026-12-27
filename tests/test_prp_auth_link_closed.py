"""
R72 load bug hunt L4: the end of a link gives the server's open challenge back to the registry at once
(PRPAuthHandler.link_closed from PRPremote.close). Before, it counted NONCE_TTL_S (600 s) against NONCE_PER_CALL
(4 open challenges per base call): a station on a flaky link that lost the link 4 times during the login was
refused 'too many open logins of this call' for up to 10 minutes. Calls are made up for the test.
"""
import os
import unittest
from unittest import mock

from prp import prp_auth_handler as auth_mod
from prp.prp_auth_handler import NONCE_PER_CALL, PRPAuthHandler, _NonceRegistry
from prp.prp_remote import PRPremote


def _server(reg, nonce):
    auth = PRPAuthHandler.__new__(PRPAuthHandler)
    auth._nonces = reg
    auth._srv_nonce = nonce
    auth._password_hash = auth._cli_nonce = auth._pending_key = auth._login_since = None
    assert reg.issue(nonce, 'MD1AAA-3') == ''
    return auth


class LinkClosedTest(unittest.TestCase):
    def test_closed_link_frees_its_challenge(self):
        reg = _NonceRegistry()
        links = [_server(reg, os.urandom(16)) for _ in range(NONCE_PER_CALL)]
        self.assertEqual(reg.issue(os.urandom(16), 'MD1AAA-5'), 'too many open logins of this call')
        nonce = links[0]._srv_nonce
        links[0].link_closed()
        self.assertIsNone(links[0]._srv_nonce)
        self.assertFalse(reg.is_open(nonce))
        self.assertTrue(reg.is_ours(nonce))                     # remembered as used: never accepted again
        self.assertEqual(reg.issue(os.urandom(16), 'MD1AAA-5'), '')

    def test_own_login_on_its_way_ends(self):
        auth = _server(_NonceRegistry(), os.urandom(16))
        auth._state_manager = mock.Mock()
        auth._login_since, auth._password_hash = 123.0, b'h' * 32
        auth.link_closed()
        self.assertIsNone(auth._login_since)
        self.assertIsNone(auth._password_hash)
        auth.link_closed()                                      # twice: nothing left, no error

    def test_never_raises(self):
        auth = PRPAuthHandler.__new__(PRPAuthHandler)
        auth._nonces = mock.Mock(done=mock.Mock(side_effect=RuntimeError('x')))
        auth._srv_nonce = b'n' * 16
        with self.assertLogs(auth_mod.logger.name, level='WARNING'):
            auth.link_closed()

    def test_prp_remote_close_calls_it(self):
        prp = PRPremote.__new__(PRPremote)
        prp._uid = 'MD1AAA:MD2BBB'
        for name in ('_prp_admin', '_log_stream', '_userdb_sync', '_remote_monitor', '_prp_auth'):
            setattr(prp, name, mock.Mock())
        prp.close()
        prp._prp_auth.link_closed.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
