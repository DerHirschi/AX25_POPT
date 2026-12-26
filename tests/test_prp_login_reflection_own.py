"""
Nutzerbefund R37 (PRP>KOORDINATION-64): login from one own station to another own station of the same
PoPT instance. The L1 reflection lock refused the challenge of our own server. Now our client answers an own
challenge only when it went out on the other end of this very link ((a)-(e) in prp/prp_auth_handler.py);
over a foreign way (node) it stays refused - without login_fail, with a security notice and a reason for the
admin window. A real reflection stays refused with login_fail.
"""
import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp import prp_auth_handler
from prp.prp_auth_handler import PRPAuthHandler, REFLECT_OWN
from prp.prp_const import PRP_ACK, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

PW = 'geheim'


class Root:
    def __init__(self, core, own_call, peer_call, uid='U', pw=PW):
        self.uid = uid
        self.to_call_str = peer_call
        self.connection = SimpleNamespace(my_call_str=own_call, to_call_str=peer_call, my_call_str_add=own_call,
                                          to_call_str_add=peer_call, port_id=1)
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


class TestOwnStationLogin(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(prp_auth_handler, 'report_conn')
        self.report = p.start()
        self.addCleanup(p.stop)
        self.sec = mock.MagicMock()
        self.sec.login_wait.return_value = 0.0
        p = mock.patch.object(prp_auth_handler, 'get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.core = Core()

    def _pair(self, client_peer='MD2ABC', server_peer='MD1ABC', server_own='MD2ABC'):
        """ server: connection of MD2ABC (incoming), client: connection of MD1ABC (outgoing), one instance """
        s_root = Root(self.core, server_own, server_peer, uid='S')
        c_root = Root(self.core, 'MD1ABC', client_peer, uid='C')
        return s_root, PRPAuthHandler(s_root), c_root, PRPAuthHandler(c_root)

    def _challenge(self, s_root, server):
        server.handle_login_req(True, b'')
        return s_root.sent(PRP_OPT_LOGIN_REQ, False)[-1]

    def _login_fails(self):
        return [c for c in self.report.call_args_list if c[0][1:] == ('prp', 'login_fail')]

    def test_direct_link_in_one_instance_logs_in(self):
        s_root, server, c_root, client = self._pair()
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        response = c_root.sent(PRP_OPT_LOGIN_RESP, True)
        self.assertEqual(response, [_answer(challenge)])
        server.handle_login_resp(True, response[0])
        self.assertTrue(s_root.own.get('login_ok'))
        self.assertEqual(s_root.sent(PRP_OPT_LOGIN_RESP, False)[-1], PRP_ACK)
        self.assertEqual(self._login_fails(), [])
        self.assertEqual(client.login_refusal, '')

    def test_over_a_node_refused_with_reason_without_login_fail(self):
        # the client is connected to the node, the node comes to our server with our call (SSID changed)
        s_root, server, c_root, client = self._pair(client_peer='MD9NOD', server_peer='MD1ABC-14')
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(client.login_refusal, REFLECT_OWN)
        self.assertEqual(self._login_fails(), [])
        self.assertEqual(self.sec.notice.call_args[0][:2], ('prp', 'prp_reflect_own'))
        self.assertEqual(self.sec.notice.call_args[1]['severity'], 'info')
        # a new login attempt clears the reason
        client.request_login(PW)
        self.assertEqual(client.login_refusal, '')

    def test_foreign_reflection_stays_refused_with_login_fail(self):
        # we log in at MD3BAD; MD3BAD asked our server for a challenge and sends it back to us
        s_root, server, c_root, client = self._pair(client_peer='MD3BAD', server_peer='MD3BAD')
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(len(self._login_fails()), 1)
        self.assertEqual(client.login_refusal, '')
        self.sec.notice.assert_not_called()

    def test_same_connection_stays_a_reflection(self):
        root = Root(self.core, 'MD1ABC', 'MD3BAD')
        auth = PRPAuthHandler(root)
        challenge = self._challenge(root, auth)
        auth.request_login(PW)
        auth.handle_login_req(False, challenge)
        self.assertEqual(root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(len(self._login_fails()), 1)

    def test_node_reported_target_does_not_count(self):
        """ over a node PoPT takes the call of the node's '*** connected to' line as to_call_str; the node
        writes that line itself: (d) uses the L2 address """
        s_root, server, c_root, client = self._pair(client_peer='MD9NOD', server_peer='MD1ABC')
        c_root.connection.to_call_str = 'MD2ABC'            # from the node's text
        c_root.connection.to_call_str_add = 'MD9NOD'        # the link itself
        c_root.connection.my_call_str_add = 'MD1ABC'
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(client.login_refusal, REFLECT_OWN)
        self.assertEqual(self._login_fails(), [])

    def test_d_l2_address_only_no_fallback(self):
        """ SECURITY>PRP-21 SOLL-1: a link type without to_call_str_add is never paired, even when
        to_call_str names the right call """
        s_root, server, c_root, client = self._pair()
        c_root.connection.to_call_str_add = ''
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_d_digi_order(self):
        """ SECURITY>PRP-21 KANN-2: the server's incoming path is ours reversed - a swapped path differs """
        s_root, server, c_root, client = self._pair()
        c_root.connection.via_calls = ['MD7DIG', 'MD8DIG']
        s_root.connection.via_calls = ['MD7DIG', 'MD8DIG']
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        s_root.connection.via_calls = ['MD8DIG', 'MD7DIG']
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [_answer(challenge)])

    def test_d_same_digi_path(self):
        s_root, server, c_root, client = self._pair()
        c_root.connection.via_calls = ['MD7DIG']
        challenge = self._challenge(s_root, server)          # the server's link has no digi
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        s_root.connection.via_calls = ['MD7DIG']             # same path on both: paired
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [_answer(challenge)])

    def test_a_no_login_pending(self):
        s_root, server, c_root, client = self._pair()
        challenge = self._challenge(s_root, server)
        client.handle_login_req(False, challenge)               # no request_login: nothing pending
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_b_used_challenge_refused(self):
        s_root, server, c_root, client = self._pair()
        challenge = self._challenge(s_root, server)
        server.handle_login_resp(True, b'\x00' * 32)            # used up (wrong answer)
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_d_calls_must_match_exactly(self):
        for client_peer, server_peer, server_own in (('MD2ABC', 'MD1ABC-1', 'MD2ABC'),    # other SSID of us
                                                     ('MD2ABC-2', 'MD1ABC', 'MD2ABC'),    # other target SSID
                                                     ('MD2ABC', 'MD1ABC', 'MD4ABC')):     # other own station
            s_root, server, c_root, client = self._pair(client_peer, server_peer, server_own)
            challenge = self._challenge(s_root, server)
            client.request_login(PW)
            client.handle_login_req(False, challenge)
            self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [], (client_peer, server_peer, server_own))

    def test_e_replaced_challenge_refused(self):
        s_root, server, c_root, client = self._pair()
        old = self._challenge(s_root, server)
        self._challenge(s_root, server)                         # a new challenge replaces it on the server
        client.request_login(PW)
        client.handle_login_req(False, old)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_e_server_handler_gone(self):
        s_root, server, c_root, client = self._pair()
        challenge = self._challenge(s_root, server)
        server._srv_nonce = None                                # the server no longer holds it
        client.request_login(PW)
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])

    def test_check_error_is_a_reflection(self):
        """ B-0318: a throwing check never answers """
        s_root, server, c_root, client = self._pair()
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        with mock.patch.object(client._nonces, 'issuer_of', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', level='WARNING'):
            client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(len(self._login_fails()), 1)

    def test_notice_error_still_refuses(self):
        s_root, server, c_root, client = self._pair(client_peer='MD9NOD', server_peer='MD1ABC')
        challenge = self._challenge(s_root, server)
        client.request_login(PW)
        self.sec.notice.side_effect = RuntimeError('boom')
        client.handle_login_req(False, challenge)
        self.assertEqual(c_root.sent(PRP_OPT_LOGIN_RESP, True), [])
        self.assertEqual(client.login_refusal, REFLECT_OWN)


if __name__ == '__main__':
    unittest.main()
