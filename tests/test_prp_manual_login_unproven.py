"""
R67 polish (KOORDINATION>PRP-67 point 3):
  * SECURITY>PRP-61 KANN 2: a login by hand on a link whose call is only claimed (call_unproven) still goes out,
    but with a warning in the log that the call is not proven, so the user knows whom the response goes to.
  * SECURITY>PRP-60 KANN 1: a PRPremote without a connection counts as unproven (no auto login).
Calls made up, no password is used (request_login is replaced).
"""
import unittest
from types import SimpleNamespace

from prp.prp_remote import PRPremote
from tests.log_assert import assert_no_logs
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret


def _remote(conn):
    r = PRPremote.__new__(PRPremote)
    manual, auto = [], []
    r.__dict__.update(_state_manager=SimpleNamespace(get_remote=lambda k: None, pending_states={}),
                      _to_call_str='MD2BBB', no_auto_login_once=False, _connection=conn,
                      _rights=SimpleNamespace(get_prp_auto_login=lambda c: True, get_auth_password=lambda c: 'x',
                                              get_prp_secret=secret_of(lambda c: 'x'),
                                              get_sys_password=lambda c: None),
                      _prp_auth=SimpleNamespace(request_login=lambda password: manual.append(password) or True))
    return r, manual


class ManualLoginUnprovenTest(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)

    def test_manual_login_on_unproven_link_warns_and_goes_out(self):
        r, manual = _remote(SimpleNamespace(call_unproven=True))
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertTrue(r.cmd_login_request())
        self.assertEqual(manual, [None])                 # N169: the stored PRP secret (H), no clear text
        self.assertIn('only claimed', ''.join(cm.output))

    def test_counter_check_proven_link_no_warning(self):
        r, manual = _remote(SimpleNamespace(call_unproven=False))
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertTrue(r.cmd_login_request())
        self.assertEqual(manual, [None])                 # N169: the stored PRP secret (H), no clear text

    def test_no_connection_no_auto_login(self):
        r, manual = _remote(None)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(r.auto_login())
        self.assertEqual(manual, [])

    def test_counter_check_connection_proven_auto_login(self):
        r, manual = _remote(SimpleNamespace(call_unproven=False))
        self.assertTrue(r.auto_login())
        self.assertEqual(manual, [None])                 # N169: the stored PRP secret (H), no clear text


if __name__ == '__main__':
    unittest.main()
