"""
PRIO 104 K2: shell session key and tags (prp/prp_shell/sig.py) - key AND password needed, KS new per login,
direction/op/counter/request counter in the tag, replay refused, 3 wrong tags close, a real PRP login gives
both sides the same session key.
"""
import hashlib
import os
import shutil
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from prp import prp_auth_handler
from prp.prp_admin.prpAdmin_sig import AdminSigner
from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from prp.prp_shell import sig
from prp.prp_shell.keys import ShellKeyStore
from tests.test_prp_login_reflection import Core, Root

KEY = bytes(range(16))
PW_HASH = hashlib.sha256(b'langes-passwort').digest()
NONCE = bytes(16)
ADMIN, OWN = 'MD1ABC-2', 'MD2XYZ'
OP_LINE = 2


def _pair(ks=None):
    ks = ks or sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN)
    return sig.ShellSigner(ks, 'client'), sig.ShellSigner(ks, 'server')


class KeyTest(unittest.TestCase):
    def test_all_parts_needed(self):
        for args in ((b'', PW_HASH, NONCE), (KEY, b'', NONCE), (KEY, PW_HASH, b'1234567'), (KEY, PW_HASH, bytes(8)),
                     (KEY, PW_HASH, bytes(17))):         # SOLL 3: exactly 16 bytes
            with self.assertRaises(ValueError):
                sig.derive_session_key(*args, ADMIN, OWN)
        with self.assertRaises(ValueError):
            sig.derive_session_key(KEY, PW_HASH, NONCE, OWN, OWN.lower())

    def test_each_part_changes_ks(self):
        base = sig.derive_session_key(KEY, PW_HASH, NONCE, ADMIN, OWN)
        others = (sig.derive_session_key(bytes(16), PW_HASH, NONCE, ADMIN, OWN),          # other key
                  sig.derive_session_key(KEY, bytes(32), NONCE, ADMIN, OWN),              # other password
                  sig.derive_session_key(KEY, PW_HASH, b'\x01' * 16, ADMIN, OWN),         # next login
                  sig.derive_session_key(KEY, PW_HASH, NONCE, OWN, ADMIN),                # roles swapped
                  sig.derive_session_key(KEY, PW_HASH, NONCE, 'MD1ABC', OWN))             # SSID
        self.assertEqual(len({base} | set(others)), 6)


class SignerTest(unittest.TestCase):
    def test_request_and_answer(self):
        client, server = _pair()
        ctr, tag = client.sign(OP_LINE, b'ls -l')
        self.assertTrue(server.verify(OP_LINE, ctr, b'ls -l', tag))
        actr, atag = server.sign(OP_LINE, b'total 0', req_counter=ctr)
        self.assertTrue(client.verify(OP_LINE, actr, b'total 0', atag, req_counter=ctr))

    def test_bindings(self):
        client, _server = _pair()
        ctr, tag = client.sign(OP_LINE, b'ls')
        for args in ((OP_LINE + 1, ctr, b'ls', tag), (OP_LINE, ctr, b'ls ', tag),       # other op, other data
                     (OP_LINE, ctr + 1, b'ls', tag)):                                    # other counter
            self.assertFalse(_pair()[1].verify(*args), args)
        self.assertFalse(_pair()[1].verify(OP_LINE, ctr, b'ls', tag, req_counter=1))  # answer form
        self.assertTrue(_pair()[1].verify(OP_LINE, ctr, b'ls', tag))
        # an own request heard back is no answer (direction in the tag)
        client2, _ = _pair()
        c2, t2 = client2.sign(OP_LINE, b'x')
        self.assertFalse(client2.verify(OP_LINE, c2, b'x', t2))

    def test_replay_refused(self):
        client, server = _pair()
        ctr, tag = client.sign(OP_LINE, b'reboot')
        self.assertTrue(server.verify(OP_LINE, ctr, b'reboot', tag))
        self.assertFalse(server.verify(OP_LINE, ctr, b'reboot', tag))
        self.assertEqual(server.fails, 1)

    def test_three_wrong_tags_close(self):
        client, server = _pair()
        for _ in range(sig.SIG_MAX_FAILS):
            self.assertFalse(server.verify(OP_LINE, 5, b'x', b'\0' * 6))
        self.assertTrue(server.closed)
        ctr, tag = client.sign(OP_LINE, b'ls')
        self.assertFalse(server.verify(OP_LINE, ctr, b'ls', tag))                     # stays closed
        with self.assertRaises(RuntimeError):
            server.sign(OP_LINE, b'')

    def test_verify_error_refused_and_logged(self):
        _client, server = _pair()
        with mock.patch.object(sig, 'make_tag', side_effect=RuntimeError('x')), \
                mock.patch.object(sig, 'log_throttled') as log:
            self.assertFalse(server.verify(OP_LINE, 1, b'x', b'\0' * 6))
        self.assertTrue(log.called)
        self.assertEqual(server.fails, 1)


class OpenSignerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ShellKeyStore(os.path.join(self.dir, 'k.json'))

    def test_key_and_login_needed(self):
        admin_sig = AdminSigner()
        admin_sig.set_rx_key(b'k' * 32, login=(PW_HASH, NONCE))
        self.assertIsNone(sig.open_signer(admin_sig, 'server', ADMIN, OWN, self.store))     # no shell key
        self.store.set_key(OWN, ADMIN, KEY)
        self.assertIsNotNone(sig.open_signer(admin_sig, 'server', ADMIN, OWN, self.store))
        admin_sig.set_rx_key(None, login=(PW_HASH, NONCE))                                  # logout
        self.assertIsNone(admin_sig.shell_login('server'))
        self.assertIsNone(sig.open_signer(admin_sig, 'server', ADMIN, OWN, self.store))

    def test_error_no_signer(self):
        admin_sig = mock.Mock()
        admin_sig.shell_login.side_effect = RuntimeError('x')
        with mock.patch.object(sig, 'log_throttled') as log:
            self.assertIsNone(sig.open_signer(admin_sig, 'server', ADMIN, OWN, self.store))
        self.assertTrue(log.called)


class RealLoginTest(unittest.TestCase):
    """ a PRP login between two instances gives both sides the same login material, so the same KS """

    def setUp(self):
        p = mock.patch.object(prp_auth_handler, 'report_conn')
        p.start()
        self.addCleanup(p.stop)

    def test_same_session_key_both_sides(self):
        pw = 'langes-passwort'
        srv_root, cli_root = Root(Core(), 'S', pw=pw), Root(Core(), 'C', pw=pw)
        for root in (srv_root, cli_root):          # the stub of R20 has no del_pending (R61: _drop_own_login)
            root.prp_state_manager.del_pending = lambda *a: None
        server, client = PRPAuthHandler(srv_root), PRPAuthHandler(cli_root)
        server.handle_login_req(True, b'')
        challenge = srv_root.sent(PRP_OPT_LOGIN_REQ, False)[-1]
        self.assertEqual(len(challenge), sig.NONCE_LEN)
        client.request_login(pw)
        client.handle_login_req(False, challenge)
        server.handle_login_resp(True, cli_root.sent(PRP_OPT_LOGIN_RESP, True)[-1])
        client.handle_login_resp(False, srv_root.sent(PRP_OPT_LOGIN_RESP, False)[-1])
        s_login, c_login = server.admin_sig.shell_login('server'), client.admin_sig.shell_login('client')
        self.assertIsNotNone(s_login)
        self.assertEqual(s_login, c_login)
        self.assertEqual(s_login, (PW_HASH, challenge))
        ks_s = sig.derive_session_key(KEY, *s_login, ADMIN, OWN)
        ks_c = sig.derive_session_key(KEY, *c_login, ADMIN, OWN)
        self.assertEqual(ks_s, ks_c)


if __name__ == '__main__':
    unittest.main()
