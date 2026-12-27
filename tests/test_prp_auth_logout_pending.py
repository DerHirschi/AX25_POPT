"""
R66 bug hunt (PRP login, client side): a logout ends a login of ours that is still on its way, and every answer
removes the pending LOGIN_RESP.
  * Before, a late ACK after the logout set remote login_ok and the tx key again (the server had logged us out).
  * Before, the pending LOGIN_RESP was never removed: auto_login ran once per link and every later login logged
    "already pending, overwriting".
Calls and the password are made up for the test.
"""
import unittest

from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_RESP


class _States:
    def __init__(self):
        self.remote, self.pending = {}, {}

    def set_remote(self, key, value):
        self.remote[key] = value

    def add_pending(self, opt_id, cfg):
        self.pending[opt_id] = cfg

    def del_pending(self, opt_id):
        self.pending.pop(opt_id, None)

    @property
    def pending_states(self):
        return self.pending


class LogoutPendingTest(unittest.TestCase):
    def _auth(self):
        auth = PRPAuthHandler.__new__(PRPAuthHandler)
        sent, keys = [], []
        auth._prp_root = type('R', (), {'uid': f'MD1AAA:MD2BBB:{self.id()}',
                                        'prp_tx': lambda _s, **kw: sent.append(kw)})()
        auth._state_manager = states = _States()
        auth.admin_sig = type('G', (), {'set_tx_key': lambda _s, k, **_kw: keys.append(k)})()
        auth._nonces = type('N', (), {'is_ours': lambda _s, nonce: False})()
        auth._password_hash = auth._cli_nonce = auth._pending_key = None
        auth.login_refusal = ''
        auth._call = 'MD2BBB'
        return auth, states, sent, keys

    def _login_until_response(self, auth):
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'n' * 16)            # the challenge: our response goes out

    def test_late_ack_after_logout_sets_nothing(self):
        auth, states, sent, keys = self._auth()
        self._login_until_response(auth)
        self.assertEqual(sent[-1]['opt_id'], PRP_OPT_LOGIN_RESP)
        auth.initiate_logout()
        with self.assertLogs(level='WARNING'):             # dropped as an ACK without our login
            auth.handle_login_resp(False, PRP_ACK)
        self.assertNotEqual(states.remote.get('login_ok'), True)
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)
        self.assertTrue(all(k is None for k in keys), keys)

    def test_counter_check_ack_without_logout_logs_in(self):
        auth, states, _sent, keys = self._auth()
        self._login_until_response(auth)
        auth.handle_login_resp(False, PRP_ACK)
        self.assertIs(states.remote['login_ok'], True)
        self.assertIsNotNone(keys[-1])
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)       # answered: the next login is free

    def test_nack_removes_the_pending_login(self):
        auth, states, _sent, _keys = self._auth()
        self._login_until_response(auth)
        self.assertIn(PRP_OPT_LOGIN_RESP, states.pending)
        auth.handle_login_resp(False, PRP_NACK)
        self.assertIs(states.remote['login_ok'], False)
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)

    def test_refusal_before_the_challenge_ends_our_login(self):
        """ B3 (R72 bug hunt): the server refuses the request at once ('no handshake'): its NACK ends our
        login, so it does not wait LOGIN_WAIT_S and the next login is free; it only sets False """
        auth, states, _sent, keys = self._auth()
        auth._login_since = None
        auth.request_login('test-passwort-123')
        self.assertIn(PRP_OPT_LOGIN_RESP, states.pending)
        auth.handle_login_resp(False, PRP_NACK)
        self.assertIs(states.remote['login_ok'], False)
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)
        self.assertIsNone(auth._login_since)
        self.assertIsNone(auth._password_hash)
        self.assertTrue(all(k is None for k in keys), keys)

    def test_ack_before_the_challenge_still_dropped(self):
        """ counter-check: an ACK counts only after our response (SECURITY>PRP-57), a NACK without any login of
        ours is still dropped """
        auth, states, _sent, _keys = self._auth()
        auth._login_since = None
        with self.assertLogs(level='WARNING'):                # one warning: the same key is throttled after it
            auth.handle_login_resp(False, PRP_NACK)
            self.assertNotIn('login_ok', states.remote)
            auth.request_login('test-passwort-123')
            auth.handle_login_resp(False, PRP_ACK)
        self.assertNotEqual(states.remote.get('login_ok'), True)
        self.assertIn(PRP_OPT_LOGIN_RESP, states.pending)          # still waiting for the challenge

    def test_finalize_logout_ends_a_login_on_its_way(self):
        auth, states, _sent, _keys = self._auth()
        self._login_until_response(auth)
        auth.handle_logout(False, b'')                      # the server's logout confirmation
        self.assertIsNone(auth._pending_key)
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)


if __name__ == '__main__':
    unittest.main()
