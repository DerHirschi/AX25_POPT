"""
R67 polish (SECURITY>PRP-61 KANN 1, KOORDINATION>PRP-67 point 2), PRP login, client side:
  * one login request gets one login response: a further challenge of the other end (with a nonce it picks)
    is dropped. Before, every challenge got its own response while the ACK was outstanding.
  * a login of ours without ACK/NACK ends after LOGIN_WAIT_S (password hash gone, pending LOGIN_RESP gone).
    Before, it stayed without a time limit.
Calls and the password are made up for the test.
"""
import unittest

from cfg.log_helpers import _THROTTLE
from prp.prp_auth_handler import LOGIN_WAIT_S, PRPAuthHandler
from prp.prp_const import PRP_ACK, PRP_OPT_LOGIN_RESP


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


class OneChallengeTest(unittest.TestCase):
    def setUp(self):
        _THROTTLE.reset()

    def _auth(self):
        auth = PRPAuthHandler.__new__(PRPAuthHandler)
        sent, keys = [], []
        auth._prp_root = type('R', (), {'uid': f'MD1AAA:MD2BBB:{self.id()}',
                                        'prp_tx': lambda _s, **kw: sent.append(kw)})()
        auth._state_manager = states = _States()
        auth.admin_sig = type('G', (), {'set_tx_key': lambda _s, k, **_kw: keys.append(k)})()
        auth._nonces = type('N', (), {'is_ours': lambda _s, nonce: False})()
        auth._password_hash = auth._cli_nonce = auth._pending_key = auth._login_since = None
        auth.login_refusal = ''
        auth._call = 'MD2BBB'
        return auth, states, sent, keys

    @staticmethod
    def _responses(sent):
        return [kw for kw in sent if kw['opt_id'] == PRP_OPT_LOGIN_RESP and kw['tx_flag']]

    def test_second_challenge_gets_no_response(self):
        auth, _states, sent, _keys = self._auth()
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'a' * 16)
        with self.assertLogs('PoPT', level='WARNING') as cm:
            auth.handle_login_req(False, b'b' * 16)
        self.assertEqual(len(self._responses(sent)), 1)
        self.assertIn('answered once', cm.output[0])

    def test_ack_after_dropped_second_challenge_still_counts(self):
        auth, states, _sent, keys = self._auth()
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'a' * 16)
        first_key = auth._pending_key
        with self.assertLogs('PoPT', level='WARNING'):
            auth.handle_login_req(False, b'b' * 16)
        auth.handle_login_resp(False, PRP_ACK)
        self.assertIs(states.remote.get('login_ok'), True)
        self.assertEqual(keys, [first_key])

    def test_counter_check_new_request_answers_again(self):
        auth, _states, sent, _keys = self._auth()
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'a' * 16)
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'b' * 16)
        self.assertEqual(len(self._responses(sent)), 2)

    def test_login_without_answer_ends_after_the_limit(self):
        auth, states, _sent, _keys = self._auth()
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'a' * 16)
        start = auth._login_since
        auth.task(now=start + LOGIN_WAIT_S - 1)
        self.assertIsNotNone(auth._password_hash)
        self.assertIn(PRP_OPT_LOGIN_RESP, states.pending)
        with self.assertLogs('PoPT', level='WARNING') as cm:
            auth.task(now=start + LOGIN_WAIT_S)
        self.assertIn('no answer to our login', cm.output[0])
        self.assertIsNone(auth._password_hash)
        self.assertIsNone(auth._pending_key)
        self.assertNotIn(PRP_OPT_LOGIN_RESP, states.pending)
        with self.assertLogs('PoPT', level='WARNING'):     # a late ACK is now one without our login
            auth.handle_login_resp(False, PRP_ACK)
        self.assertNotEqual(states.remote.get('login_ok'), True)

    def test_counter_check_answered_login_has_no_limit_left(self):
        auth, _states, _sent, _keys = self._auth()
        auth.request_login('test-passwort-123')
        auth.handle_login_req(False, b'a' * 16)
        auth.handle_login_resp(False, PRP_ACK)
        self.assertIsNone(auth._login_since)
        auth.task(now=10 ** 9)                              # nothing left to drop, no log


if __name__ == '__main__':
    unittest.main()
