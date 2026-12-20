"""
L25 (DEV-Rechte BESTAND_RECHTE.md, KOORDINATION>PRP-24): PRP login without block/handshake check and without
rate limit. Now: no challenge without handshake or for a blocked call; 5 wrong answers in 10 min lock the
base call (all SSIDs, all connections of the instance) for 30 min; a good login resets the counter.
"""
import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp import prp_auth_handler
from prp.prp_auth_handler import FAIL_MAX, LOCK_S, PRPAuthHandler
from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP

PW = 'geheim'


class Core:
    pass


class Root:
    def __init__(self, core, call='MD2XYZ-1', handshake=True, blocked=False):
        self.uid = call
        self.to_call_str = call
        self.port_handler = core
        self.is_handshake = handshake
        self.own = {}
        self.prp_state_manager = SimpleNamespace(set_own=self.own.__setitem__, set_remote=lambda k, v: None,
                                                 add_pending=lambda *a: None)
        self.prp_rights = SimpleNamespace(get_auth_password=lambda c: PW,
                                          is_remote_access_allowed=lambda c: not blocked)
        self.tx = []

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        self.tx.append((opt_id, tx_flag, bytes(data)))

    def last(self, opt_id, tx_flag):
        items = [d for o, t, d in self.tx if o == opt_id and t == tx_flag]
        return items[-1] if items else None


def _try(root, pw):
    """ one login attempt against root as server -> answer (ACK/NACK) or None """
    auth = PRPAuthHandler(root)
    root.tx.clear()
    auth.handle_login_req(True, b'')
    nonce = root.last(PRP_OPT_LOGIN_REQ, False)
    if nonce is None:
        return root.last(PRP_OPT_LOGIN_RESP, False)
    auth.handle_login_resp(True, hashlib.sha256(hashlib.sha256(pw.encode()).digest() + nonce).digest())
    return root.last(PRP_OPT_LOGIN_RESP, False)


class TestLoginLimits(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(prp_auth_handler, 'report_conn')
        self.report = p.start()
        self.addCleanup(p.stop)

    def reasons(self):
        return [c[1].get('reason') for c in self.report.call_args_list]

    def test_no_login_without_handshake(self):
        root = Root(Core(), handshake=False)
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))      # no challenge sent
        self.assertIn('no handshake', self.reasons())

    def test_blocked_call_gets_no_challenge(self):
        root = Root(Core(), blocked=True)
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))
        self.assertIn('blocked', self.reasons())

    def test_is_blocked_is_used_when_there(self):
        root = Root(Core())
        root.prp_rights.is_blocked = lambda c: True
        self.assertEqual(_try(root, PW), PRP_NACK)

    def test_lockout_after_failures_for_all_ssids_and_connections(self):
        core = Core()
        for i in range(FAIL_MAX):
            self.assertEqual(_try(Root(core, f'MD2XYZ-{i}'), 'falsch'), PRP_NACK)
        # now even the right password is refused, other SSID, new connection
        root = Root(core, 'MD2XYZ')
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))
        self.assertTrue(any(c[0][2] == 'login_fail_series' for c in self.report.call_args_list))
        # another call is not affected
        self.assertEqual(_try(Root(core, 'MD3ABC'), PW), PRP_ACK)
        # after the lockout
        later = prp_auth_handler.time.monotonic() + LOCK_S + 1
        with mock.patch.object(prp_auth_handler.time, 'monotonic', return_value=later):
            self.assertEqual(_try(Root(core, 'MD2XYZ'), PW), PRP_ACK)

    def test_good_login_resets_the_counter(self):
        core = Core()
        for _ in range(FAIL_MAX - 1):
            _try(Root(core), 'falsch')
        self.assertEqual(_try(Root(core), PW), PRP_ACK)
        for _ in range(FAIL_MAX - 1):
            _try(Root(core), 'falsch')
        self.assertEqual(_try(Root(core), PW), PRP_ACK)

    def test_old_failures_expire(self):
        core = Core()
        t0 = prp_auth_handler.time.monotonic()
        with mock.patch.object(prp_auth_handler.time, 'monotonic', return_value=t0):
            for _ in range(FAIL_MAX - 1):
                _try(Root(core), 'falsch')
        with mock.patch.object(prp_auth_handler.time, 'monotonic',
                               return_value=t0 + prp_auth_handler.FAIL_WINDOW_S + 1):
            _try(Root(core), 'falsch')
            self.assertEqual(_try(Root(core), PW), PRP_ACK)


if __name__ == '__main__':
    unittest.main()
