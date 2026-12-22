"""
PRIO 61 (O2a): own call warning - A4 own outgoing sessions, A5 SSID rewrite of the nodes, setup hints
own_call_no_calls / own_call_known_old. Calls MD<n>xxx, ports 10093+.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from core.security import setup_check
from core.security.own_calls import (OwnCallGuard, normalize_guard_cfg, popt_sessions, NullOwnCalls,
                                     KNOWN_OLD_DAYS, SESSION_POLL_SEC)
from tests.test_security_core import Clock, make_engine
from tests.test_security_own_calls import frame, OWN, T0


class A4Case(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.sessions = []
        self.g = OwnCallGuard(self.clock)
        self.g.register('test', lambda: list(OWN))
        self.g.register_sessions(lambda: list(self.sessions))
        self.g.apply_cfg({'measure': False, 'warn': True})
        self.clock.add(121)                      # after the startup grace (A2)

    def rx(self, call='MD2SAW-7', n=2):
        for _ in range(n):
            self.g.rx(frame(call), 3, 'KISSTCP')

    def tick(self):
        self.g.tick(self.clock())

    def notices(self):
        return self.g.take_notices()


class TestA4OwnSessions(A4Case):
    def test_counter_check_without_session_notices(self):
        self.tick()
        self.rx()
        self.assertEqual(len(self.notices()), 1)

    def test_own_outgoing_session_no_notice(self):
        self.sessions = ['MD2SAW-7']
        self.tick()
        self.rx()
        self.assertEqual(self.notices(), [])
        self.assertEqual(self.g.counts.get('own_session'), 2)

    def test_grace_after_the_session_then_notice(self):
        self.sessions = ['MD2SAW-7']
        self.tick()
        self.sessions = []
        self.clock.add(299)
        self.tick()
        self.rx()
        self.assertEqual(self.notices(), [])                 # within own_session_grace_s (300)
        self.clock.add(2)
        self.tick()
        self.rx()
        self.assertEqual(len(self.notices()), 1)             # grace over: foreign again

    def test_foreign_base_call_in_sessions_is_ignored(self):
        self.sessions = ['MD9XYZ-1', 'garbage', None]
        self.tick()
        self.rx()
        self.assertEqual(len(self.notices()), 1)

    def test_provider_raising_keeps_old_sessions_and_is_logged(self):
        self.sessions = ['MD2SAW-7']
        self.tick()

        def boom():
            raise RuntimeError('boom')
        self.g.register_sessions(boom)
        with mock.patch('core.security.own_calls._log_err') as log:
            self.clock.add(SESSION_POLL_SEC)
            self.tick()
        self.assertTrue(log.called)
        self.rx()
        self.assertEqual(self.notices(), [])                 # still in its grace: no false alarm from an error

    def test_poll_interval(self):
        calls = []
        self.g.register_sessions(lambda: calls.append(1) or [])
        for _ in range(5):
            self.tick()
        self.assertEqual(len(calls), 1)
        self.clock.add(SESSION_POLL_SEC)
        self.tick()
        self.assertEqual(len(calls), 2)


class TestA5SsidMap(A4Case):
    def check(self, ssid_map, call, quiet: bool):
        self.g.apply_cfg({'measure': False, 'warn': True, 'ssid_map': ssid_map})
        self.sessions = ['MD2SAW-1']
        self.g._sessions_read = None
        self.tick()
        self.rx(call)
        self.assertEqual(self.notices() == [], quiet, (ssid_map, call))

    def test_both(self):
        self.check('both', 'MD2SAW-14', True)                # 15-n
        self.notices()

    def test_n_plus_1(self):
        self.check('both', 'MD2SAW-2', True)

    def test_off_maps_nothing(self):
        self.check('off', 'MD2SAW-14', False)

    def test_15_n_only(self):
        self.check('15-n', 'MD2SAW-2', False)

    def test_without_session_mapped_ssid_notices(self):
        self.tick()
        self.rx('MD2SAW-14')
        self.assertEqual(len(self.notices()), 1)             # foreign SSID: 'check'

    def test_cfg_normalize(self):
        self.assertEqual(normalize_guard_cfg({'ssid_map': 'nope'})['ssid_map'], 'both')
        self.assertEqual(normalize_guard_cfg({'own_session_grace_s': 99999})['own_session_grace_s'], 3600)


class TestProvider(unittest.TestCase):
    def test_reads_outgoing_only_and_never_raises(self):
        def conn(call, incoming):
            return SimpleNamespace(my_call_str=call, is_incoming_conn=incoming)
        port = SimpleNamespace(connections={1: conn('MD2SAW-7', False), 2: conn('MD2SAW-3', True),
                                            3: None, 4: SimpleNamespace(my_call_str='MD2SAW-9')})
        handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: port, 1: None}))
        self.assertEqual(popt_sessions(handler)(), ['MD2SAW-7'])
        self.assertEqual(popt_sessions(SimpleNamespace())(), [])

    def test_null_has_register_sessions(self):
        self.assertIsNone(NullOwnCalls().register_sessions(lambda: []))


class TestSetupHints(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_a4_')
        self.clock = Clock(T0)
        self.eng = make_engine(self.clock, self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_no_calls_only_when_warn_on(self):
        self.assertEqual(setup_check.check_own_call_no_calls(self.eng, self.clock()), [])
        self.eng.own_calls.apply_cfg({'warn': True})
        hints = setup_check.check_own_call_no_calls(self.eng, self.clock())
        self.assertEqual([h['check'] for h in hints], ['own_call_no_calls'])
        self.eng.own_calls.register('test', lambda: list(OWN))
        self.assertEqual(setup_check.check_own_call_no_calls(self.eng, self.clock()), [])

    def test_known_old(self):
        oc = self.eng.own_calls
        oc.register('test', lambda: list(OWN))
        oc.apply_cfg({'warn': True, 'known': [{'call': 'MD2SAW-7', 'path': 'p3|direct'},
                                              {'call': 'MD2SAW-1', 'path': '', 'until': T0 + 1e9}]})
        self.assertEqual(setup_check.check_own_call_known_old(self.eng, self.clock()), [])
        self.clock.add(KNOWN_OLD_DAYS * 86400 - 10)
        oc.rx(frame('MD2SAW-7'), 3, 'KISSTCP')               # hit: the entry is used
        self.clock.add(20)
        self.assertEqual(setup_check.check_own_call_known_old(self.eng, self.clock()), [])
        self.clock.add(KNOWN_OLD_DAYS * 86400)
        hints = setup_check.check_own_call_known_old(self.eng, self.clock())
        self.assertEqual([(h['obj'], h['severity']) for h in hints], [('MD2SAW-7|p3|direct', 'info')])
        self.assertEqual(hints[0]['ref'], 'owncall:MD2SAW-7|p3|direct')

    def test_checks_registered(self):
        self.assertIn(setup_check.check_own_call_no_calls, setup_check.CHECKS)
        self.assertIn(setup_check.check_own_call_known_old, setup_check.CHECKS)


if __name__ == '__main__':
    unittest.main()
