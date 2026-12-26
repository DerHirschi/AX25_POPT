"""
L1 (DEV-Rechte BESTAND_RECHTE.md, KOORDINATION>PRP-24): PRP login reflection. One nonce for server and
client role and the same password in both directions: an impostor sent our challenge back to us as its own
challenge (while we logged in there, e.g. auto login), took our answer as its response -> login_ok
without the password. Now separate nonces per role, and our client never answers a challenge this PoPT
instance issued (also on another connection).
"""
import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp import prp_auth_handler
from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

PW = 'geheim'


class Root:
    def __init__(self, core, uid='U', pw=PW):
        self.uid = uid
        self.to_call_str = 'MD2XYZ'
        self.port_handler = core
        self.own = {}
        self.prp_state_manager = SimpleNamespace(set_own=self.own.__setitem__, set_remote=lambda k, v: None,
                                                 add_pending=lambda *a: None)
        self.prp_rights = SimpleNamespace(get_auth_password=lambda c: pw, get_prp_secret=secret_of(lambda c: pw))
        self.tx = []

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        self.tx.append((opt_id, tx_flag, bytes(data)))

    def sent(self, opt_id, tx_flag):
        return [d for o, t, d in self.tx if o == opt_id and t == tx_flag]


class Core:
    """ stands for the PoPT core: all PRP connections of one instance share it """


def _answer(nonce, pw=PW):
    return hashlib.sha256(hashlib.sha256(pw.encode()).digest() + nonce).digest()


class TestLoginReflection(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(prp_auth_handler, 'report_conn')
        self.report = p.start()
        self.addCleanup(p.stop)

    def test_reflection_on_the_same_connection(self):
        ours = Root(Core())
        auth = PRPAuthHandler(ours)
        # the impostor asks us for a challenge ...
        auth.handle_login_req(True, b'')
        challenge = ours.sent(PRP_OPT_LOGIN_REQ, False)[-1]
        # ... while we log in there (auto login); it sends our challenge back as its own
        auth.request_login(PW)
        auth.handle_login_req(False, challenge)
        self.assertEqual(ours.sent(PRP_OPT_LOGIN_RESP, True), [])          # not answered
        self.assertEqual(self.report.call_args[0][1:], ('prp', 'login_fail'))
        # without our answer it has nothing that passes
        auth.handle_login_resp(True, b'\x00' * 32)
        self.assertFalse(ours.own.get('login_ok'))

    def test_reflection_across_connections_of_one_instance(self):
        core = Core()
        conn1, conn2 = Root(core, 'U1'), Root(core, 'U2')
        server, client = PRPAuthHandler(conn1), PRPAuthHandler(conn2)
        server.handle_login_req(True, b'')
        challenge = conn1.sent(PRP_OPT_LOGIN_REQ, False)[-1]
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(conn2.sent(PRP_OPT_LOGIN_RESP, True), [])
        # also after the challenge was used up
        server.handle_login_resp(True, b'\x00' * 32)
        client.handle_login_req(False, challenge)
        self.assertEqual(conn2.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_both_directions_at_once_keep_their_nonces(self):
        # before: the challenge we received as client overwrote the one we sent as server
        ours = Root(Core())
        auth = PRPAuthHandler(ours)
        auth.handle_login_req(True, b'')                       # we are server: challenge N1
        n1 = ours.sent(PRP_OPT_LOGIN_REQ, False)[-1]
        auth.request_login(PW)
        auth.handle_login_req(False, b'\x07' * 16)             # we are client: challenge N2 from them
        self.assertEqual(ours.sent(PRP_OPT_LOGIN_RESP, True), [_answer(b'\x07' * 16)])
        auth.handle_login_resp(True, _answer(n1))              # their correct answer to N1
        self.assertTrue(ours.own.get('login_ok'))
        self.assertEqual(ours.sent(PRP_OPT_LOGIN_RESP, False)[-1], PRP_ACK)

    def test_one_response_per_challenge(self):
        ours = Root(Core())
        auth = PRPAuthHandler(ours)
        auth.handle_login_req(True, b'')
        n1 = ours.sent(PRP_OPT_LOGIN_REQ, False)[-1]
        auth.handle_login_resp(True, b'\x01' * 32)             # wrong
        auth.handle_login_resp(True, _answer(n1))              # right, but the challenge is used up
        self.assertFalse(ours.own.get('login_ok'))
        self.assertEqual(ours.sent(PRP_OPT_LOGIN_RESP, False), [PRP_NACK])

    def test_normal_login_between_two_instances(self):
        c, s = Root(Core()), Root(Core())
        ca, sa = PRPAuthHandler(c), PRPAuthHandler(s)
        ca.request_login(PW)
        sa.handle_login_req(True, b'')
        ca.handle_login_req(False, s.sent(PRP_OPT_LOGIN_REQ, False)[-1])
        sa.handle_login_resp(True, c.sent(PRP_OPT_LOGIN_RESP, True)[-1])
        self.assertTrue(s.own.get('login_ok'))

    def test_registry_is_never_evicted(self):
        # R19 (KOORDINATION>PRP-28): a flood of LOGIN requests must not push our open challenge out
        reg = prp_auth_handler._NonceRegistry()
        first = (0).to_bytes(16, 'big')
        self.assertEqual(reg.issue(first, 'MD2VIC'), '')
        refused = 0
        for i in range(1, prp_auth_handler.NONCE_MAX + 50):
            refused += bool(reg.issue(i.to_bytes(16, 'big'), f'MD{i % 9}X{i:04d}'))
        self.assertTrue(refused)                               # full: new ones refused ...
        self.assertTrue(reg.is_ours(first))                    # ... the open one stays
        later = prp_auth_handler.time.monotonic() + prp_auth_handler.NONCE_TTL_S + 1
        with mock.patch.object(prp_auth_handler.time, 'monotonic', return_value=later):
            self.assertFalse(reg.is_ours(first))               # expires

    def test_registry_limits_per_call(self):
        reg = prp_auth_handler._NonceRegistry()
        for i in range(prp_auth_handler.NONCE_PER_CALL):
            self.assertEqual(reg.issue(i.to_bytes(16, 'big'), f'MD2ATK-{i}'), '')
        self.assertIn('this call', reg.issue(b'x' * 16, 'MD2ATK-9'))     # all SSIDs together
        self.assertEqual(reg.issue(b'y' * 16, 'MD3OTH'), '')             # another call is not affected
        reg.done((0).to_bytes(16, 'big'))
        self.assertFalse(reg.is_open((0).to_bytes(16, 'big')))
        self.assertTrue(reg.is_ours((0).to_bytes(16, 'big')))           # still refused as reflection
        self.assertEqual(reg.issue(b'z' * 16, 'MD2ATK'), '')

    def test_registry_rate_per_call(self):
        reg = prp_auth_handler._NonceRegistry()
        for i in range(prp_auth_handler.NONCE_RATE):
            n = i.to_bytes(16, 'big')
            self.assertEqual(reg.issue(n, 'MD2ATK'), '')
            reg.done(n)
        self.assertIn('too many login requests', reg.issue(b'x' * 16, 'MD2ATK'))
        later = prp_auth_handler.time.monotonic() + prp_auth_handler.NONCE_RATE_S + 1
        with mock.patch.object(prp_auth_handler.time, 'monotonic', return_value=later):
            self.assertEqual(reg.issue(b'x' * 16, 'MD2ATK'), '')

    def test_new_challenge_replaces_the_open_one(self):
        ours = Root(Core())
        auth = PRPAuthHandler(ours)
        for _ in range(prp_auth_handler.NONCE_PER_CALL + 2):   # one connection asking again and again
            auth.handle_login_req(True, b'')
        sent = ours.sent(PRP_OPT_LOGIN_REQ, False)
        self.assertEqual(len(sent), prp_auth_handler.NONCE_PER_CALL + 2)
        self.assertFalse(auth._nonces.is_open(sent[0]))         # replaced, accepted nowhere
        self.assertTrue(auth._nonces.is_open(sent[-1]))
        auth.handle_login_resp(True, _answer(sent[0]))          # the old one is not accepted
        self.assertFalse(ours.own.get('login_ok'))


if __name__ == '__main__':
    unittest.main()
