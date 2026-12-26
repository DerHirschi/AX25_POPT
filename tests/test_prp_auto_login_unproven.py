"""
KOORDINATION-379 (Security SOLL): no PRP auto login to a call that is only claimed on the link (conn.call_unproven:
alias, 'reconnected to', guest; core.routing.local_link.call_unproven, fail closed). Otherwise a node could name
a call and get our login response to that call's password to guess offline. One log line per link; a manual
login stays possible. Calls made up, no password is used (cmd_login_request is replaced).
"""
import unittest
from types import SimpleNamespace

from prp.prp_remote import PRPremote
from tests.log_assert import assert_no_logs
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret


def _remote(conn):
    r = PRPremote.__new__(PRPremote)
    sent = []
    r.__dict__.update(_state_manager=SimpleNamespace(get_remote=lambda k: None, pending_states={}),
                      _to_call_str='MD2BBB', no_auto_login_once=False, _connection=conn, uid='MD1AAA:MD2BBB',
                      _rights=SimpleNamespace(get_prp_auto_login=lambda c: True, get_auth_password=lambda c: 'x',
                                              get_prp_secret=secret_of(lambda c: 'x'),
                                              get_sys_password=lambda c: None),
                      cmd_login_request=lambda password='': sent.append(1) or True)
    return r, sent


class _Broken:
    @property
    def call_unproven(self):
        raise RuntimeError('state lost')


class AutoLoginUnprovenTest(unittest.TestCase):
    def setUp(self):
        prop = PRPremote.is_handshake
        PRPremote.is_handshake = property(lambda _s: True)
        self.addCleanup(setattr, PRPremote, 'is_handshake', prop)

    def test_unproven_call_no_auto_login_one_log_line(self):
        r, sent = _remote(SimpleNamespace(call_unproven=True))
        with self.assertLogs(level='WARNING') as cm:
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])
        self.assertIn('not proven', ''.join(cm.output))
        with assert_no_logs(self, level='WARNING'):
            self.assertFalse(r.auto_login())             # once per link
        self.assertEqual(sent, [])

    def test_unproven_call_manual_login_stays(self):
        """ the main path (N169): a real rights manager with prp_pw_sha256 and no SYS field; the login by hand
        warns about the unproven call and goes out with the stored H; without the secret nothing goes out """
        import hashlib
        from UserDB.rights_manager import PRPRightsManager
        from prp.prp_auth_handler import stored_prp_hash
        secret = hashlib.sha256(b'Langes-PRP-Passwort').hexdigest()
        entry = SimpleNamespace(call_str='MD2BBB', auth_password=None, prp_pw_sha256=secret)
        udb = SimpleNamespace(get_entry=lambda call, add_new=True: entry if call == 'MD2BBB' else None)
        rights = PRPRightsManager(SimpleNamespace(userDB=udb))
        rights.get_sys_password = lambda c: None
        r, _sent = _remote(SimpleNamespace(call_unproven=True))
        r._rights = rights
        self.assertEqual(stored_prp_hash(rights, 'MD2BBB'), bytes.fromhex(secret))
        manual = []
        del r.cmd_login_request                       # the real one, as the login button calls it
        r._prp_auth = SimpleNamespace(request_login=lambda password: manual.append(password) or True)
        with self.assertLogs(level='WARNING') as cm:
            self.assertTrue(r.cmd_login_request())
        self.assertIn('not proven', ''.join(cm.output))
        self.assertEqual(manual, [None])              # the handler answers with the stored H, no clear text
        entry.prp_pw_sha256 = None                    # no PRP secret, no SYS field, no sys_pw: no login
        self.assertFalse(r.cmd_login_request())
        self.assertEqual(manual, [None])

    def test_unknown_proof_counts_as_unproven(self):
        r, sent = _remote(_Broken())
        with self.assertLogs(level='WARNING'):
            self.assertFalse(r.auto_login())
        self.assertEqual(sent, [])

    def test_counter_check_proven_call_logs_in(self):
        r, sent = _remote(SimpleNamespace(call_unproven=False))
        self.assertTrue(r.auto_login())
        self.assertEqual(sent, [1])


if __name__ == '__main__':
    unittest.main()
