"""
L25 (DEV-Rechte BESTAND_RECHTE.md, KOORDINATION>PRP-24/-26): PRP login without block/handshake check and
without rate limit. Now: no challenge without handshake or for a blocked call; failed logins make the next
attempt wait - one counter: the login wait of the security system (sec.login_wait('prp', call)), without an
active security system a local wait in the same pattern (5 free, 30 s, doubled up to 15 min). Refusals
before the challenge are not reported as login_fail (SECURITY>PRP-6).
"""
import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp import prp_auth_handler
from prp.prp_auth_handler import FAIL_FREE, WAIT_BASE, WAIT_MAX, PRPAuthHandler
from prp.prp_const import PRP_ACK, PRP_NACK, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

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
        self.prp_rights = SimpleNamespace(get_auth_password=lambda c: PW, get_prp_secret=secret_of(lambda c: PW),
                                          is_remote_access_allowed=lambda c: not blocked)
        self.tx = []

    def prp_tx(self, opt_id, tx_flag, data, prio=False):
        self.tx.append((opt_id, tx_flag, bytes(data)))

    def last(self, opt_id, tx_flag):
        items = [d for o, t, d in self.tx if o == opt_id and t == tx_flag]
        return items[-1] if items else None


def _try(root, pw):
    """ one login attempt against root as server -> answer (ACK/NACK) """
    auth = PRPAuthHandler(root)
    root.tx.clear()
    auth.handle_login_req(True, b'')
    nonce = root.last(PRP_OPT_LOGIN_REQ, False)
    if nonce is None:
        return root.last(PRP_OPT_LOGIN_RESP, False)
    auth.handle_login_resp(True, hashlib.sha256(hashlib.sha256(pw.encode()).digest() + nonce).digest())
    return root.last(PRP_OPT_LOGIN_RESP, False)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestLoginLimits(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(prp_auth_handler, 'report_conn')
        self.report = p.start()
        self.addCleanup(p.stop)
        self.clock = _Clock()
        p = mock.patch.object(prp_auth_handler.time, 'monotonic', self.clock)
        p.start()
        self.addCleanup(p.stop)

    def kinds(self):
        return [c[0][2] for c in self.report.call_args_list]

    def test_no_login_without_handshake(self):
        root = Root(Core(), handshake=False)
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))      # no challenge sent
        self.assertNotIn('login_fail', self.kinds())

    def test_blocked_call_gets_no_challenge(self):
        root = Root(Core(), blocked=True)
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))
        self.assertNotIn('login_fail', self.kinds())                # SECURITY>PRP-6

    def test_is_blocked_is_used_when_there(self):
        root = Root(Core())
        root.prp_rights.is_blocked = lambda c: True
        self.assertEqual(_try(root, PW), PRP_NACK)

    def test_local_wait_rises_and_ends(self):
        core = Core()
        for _ in range(FAIL_FREE):
            self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)
        self.assertEqual(self.kinds().count('login_fail'), FAIL_FREE)
        # waiting: even the right password gets no challenge, and that is no new failure
        root = Root(core)
        self.assertEqual(_try(root, PW), PRP_NACK)
        self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))
        self.assertEqual(self.kinds().count('login_fail'), FAIL_FREE)
        self.assertEqual(_try(Root(core, 'MD3ABC'), PW), PRP_ACK)   # another call is not affected
        self.clock.now += WAIT_BASE + 1
        self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)      # 6th failure: twice as long
        self.clock.now += WAIT_BASE + 1
        self.assertEqual(_try(Root(core), PW), PRP_NACK)
        self.clock.now += WAIT_BASE
        self.assertEqual(_try(Root(core), PW), PRP_ACK)
        self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)      # good login started again
        self.assertEqual(_try(Root(core), PW), PRP_ACK)

    def test_wait_also_checked_before_the_response(self):
        # R19: challenges fetched on several connections before the failures counted
        core = Core()
        roots = [Root(core, f'MD2XYZ-{i}') for i in range(3)]
        auths = [PRPAuthHandler(r) for r in roots]
        for auth in auths:
            auth.handle_login_req(True, b'')                       # 3 challenges, no wait yet
        for _ in range(FAIL_FREE):
            _try(Root(core, 'MD2XYZ-9'), 'falsch')                 # now the base call waits
        nonce = roots[0].last(PRP_OPT_LOGIN_REQ, False)
        auths[0].handle_login_resp(True, hashlib.sha256(hashlib.sha256(PW.encode()).digest() + nonce).digest())
        self.assertEqual(roots[0].last(PRP_OPT_LOGIN_RESP, False), PRP_NACK)   # right, but not checked
        self.assertFalse(roots[0].own.get('login_ok'))
        self.assertEqual(self.kinds().count('login_fail'), FAIL_FREE)          # and not counted

    def test_local_wait_per_base_call_and_not_evicted(self):
        core = Core()
        for i in range(FAIL_FREE):
            _try(Root(core, f'MD2XYZ-{i}'), 'falsch')              # different SSIDs: one counter
        self.assertEqual(_try(Root(core, 'MD2XYZ'), PW), PRP_NACK)
        waits = prp_auth_handler._instance_state(Root(core))[1]
        with mock.patch.object(prp_auth_handler, 'WAIT_ENTRIES', 3):
            for i in range(10):
                waits.fail(f'MD{i}FL')                              # flood of other calls
        self.assertGreater(waits.wait('MD2XYZ-3'), 0)              # the wait stays

    def test_wait_has_a_maximum(self):
        core = Core()
        for _ in range(FAIL_FREE + 20):
            self.clock.now += WAIT_MAX + 1
            self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)
        self.clock.now += WAIT_MAX - 1
        self.assertEqual(_try(Root(core), PW), PRP_NACK)            # still waiting, not counted
        self.clock.now += 2
        self.assertEqual(_try(Root(core), PW), PRP_ACK)             # never longer than WAIT_MAX

    def test_security_wait_is_the_one_counter(self):
        sec = SimpleNamespace(active=True, engine=SimpleNamespace(enabled=True), waits={})
        sec.login_wait = lambda service, call: sec.waits.get((service, call), 0.0)
        with mock.patch.object(prp_auth_handler, 'get_security', return_value=sec):
            core = Core()
            for _ in range(FAIL_FREE + 3):
                self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)   # no local wait: security counts
            self.assertEqual(self.kinds().count('login_fail'), FAIL_FREE + 3)
            sec.waits[('prp', 'MD2XYZ-1')] = 120.0
            root = Root(core)
            self.assertEqual(_try(root, PW), PRP_NACK)
            self.assertIsNone(root.last(PRP_OPT_LOGIN_REQ, False))
            sec.waits.clear()                                             # sysop: SEC UNLOCK
            self.assertEqual(_try(Root(core), PW), PRP_ACK)
            self.assertIn('login_ok', self.kinds())

    def test_disabled_security_uses_the_local_wait(self):
        sec = SimpleNamespace(active=True, engine=SimpleNamespace(enabled=False), login_wait=lambda s, c: 0.0)
        with mock.patch.object(prp_auth_handler, 'get_security', return_value=sec):
            core = Core()
            for _ in range(FAIL_FREE):
                _try(Root(core), 'falsch')
            self.assertEqual(_try(Root(core), PW), PRP_NACK)

    def test_raising_security_uses_the_local_wait_and_logs_throttled(self):
        """ B-0318 / SECURITY P1: login_wait raises on an internal error -> local counter brakes, one log line """
        from cfg.log_helpers import Throttle
        def boom(service, call):
            raise RuntimeError('broken MD2XYZ-1')
        sec = SimpleNamespace(active=True, engine=SimpleNamespace(enabled=True), login_wait=boom)
        with mock.patch.object(prp_auth_handler, 'get_security', return_value=sec), \
                mock.patch('cfg.log_helpers._THROTTLE', Throttle()), \
                self.assertLogs(prp_auth_handler.logger, level='ERROR') as logs:
            core = Core()
            for _ in range(FAIL_FREE):
                self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)
            self.assertEqual(_try(Root(core), PW), PRP_NACK)               # the local brake holds
        lines = [line for line in logs.output if 'login_wait failed' in line]
        self.assertEqual(len(lines), 1)
        self.assertNotIn('MD2XYZ', lines[0])

    def test_core_without_weakref_shares_one_state(self):
        """ SECURITY>PRP-13 (1): a core that is no weak key must not get a new counter per connection,
        else no brake at all when the security wait fails too """
        from cfg.log_helpers import Throttle

        class SlotCore:
            __slots__ = ()                  # no __weakref__: weakref raises TypeError

        def boom(service, call):
            raise RuntimeError('down')
        sec = SimpleNamespace(active=True, engine=SimpleNamespace(enabled=True), login_wait=boom)
        fallback = (prp_auth_handler._NonceRegistry(), prp_auth_handler._LoginWait())
        with mock.patch.object(prp_auth_handler, 'get_security', return_value=sec), \
                mock.patch.object(prp_auth_handler, '_FALLBACK_STATE', fallback), \
                mock.patch('cfg.log_helpers._THROTTLE', Throttle()), \
                self.assertLogs(prp_auth_handler.logger, level='ERROR') as logs:
            core = SlotCore()
            self.assertIs(prp_auth_handler._instance_state(Root(core)), fallback)
            for _ in range(FAIL_FREE + 1):
                self.assertEqual(_try(Root(core), 'falsch'), PRP_NACK)
            self.assertGreater(fallback[1].wait('MD2XYZ-1'), 0)
            self.assertEqual(_try(Root(core), PW), PRP_NACK)               # the brake holds
        self.assertEqual(len([line for line in logs.output if 'no own login state' in line]), 1)


if __name__ == '__main__':
    unittest.main()
