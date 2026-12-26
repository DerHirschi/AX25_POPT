"""
R66 bug hunt (PRP auto login): auto_login asks whether WE are logged in there (remote login_ok), not whether the
peer is logged in here (own login_ok). Before, a peer that logged in here first kept our auto login from running.
Calls made up for the test, no password is used (cmd_login_request is replaced).
"""
import unittest
from types import SimpleNamespace

from prp.prp_remote import PRPremote
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret


def _remote(own_ok, remote_ok):
    r = PRPremote.__new__(PRPremote)
    sent = []
    states = SimpleNamespace(get_remote=lambda k: remote_ok if k == 'login_ok' else None, pending_states={})
    r.__dict__.update(_state_manager=states, _to_call_str='MD2BBB', no_auto_login_once=False,
                      _connection=SimpleNamespace(call_unproven=False),
                      _prp_auth=SimpleNamespace(is_authenticated=lambda call: own_ok, login_valid=lambda: own_ok),
                      _rights=SimpleNamespace(get_prp_auto_login=lambda c: True, get_auth_password=lambda c: 'x',
                                              get_prp_secret=secret_of(lambda c: 'x'),
                                              get_sys_password=lambda c: None),
                      cmd_login_request=lambda password='': sent.append(1) or True)
    return r, sent


class AutoLoginDirectionTest(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)

    def test_peer_logged_in_here_we_still_log_in_there(self):
        r, sent = _remote(own_ok=True, remote_ok=False)
        self.assertTrue(r.auto_login())
        self.assertEqual(sent, [1])

    def test_counter_check_already_logged_in_there(self):
        r, sent = _remote(own_ok=False, remote_ok=True)
        self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])


if __name__ == '__main__':
    unittest.main()
