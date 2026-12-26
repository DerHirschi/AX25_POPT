"""
R42 (coordination decision 22.12., spec agreed with DEV-Plan-Protokoll): circuits to a node that left the node
table end after params l4_node_gone (factory 60 s, 0 = off) unless the node came back; DiscReq ends at once.
Spec: doc/protokolle/netrom_popt_deviations.md 3.12.

Before, a link loss (reset_peer) dropped the nodes without telling L4: the circuit kept repeating over the new
way and ended with 'failure' after the L4 retries (~116 s in the test network), while TNN had dropped its side.
The service runs once per worker second; the tests call it with a controlled clock, so the moment may differ by
one worker round from the real run (tolerance agreed in the review).
"""
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_netrom import l4 as l4mod
from ax25.ax25_netrom.l4 import CONNECTED, DISC_REQUEST, DISCONNECTED, LINK_SETUP
from cfg.logger_config import logger
from core.routing.config import getNew_routing_cfg, normalize_routing_cfg
from core.routing.constants import DEFAULT_PARAMS, L4_NODE_GONE
from tests.test_routing_sim import WIRE, FakeSession, RoutingSimBase, link, pump

class NodeGoneBase(RoutingSimBase):
    def setUp(self):
        super().setUp()
        self.t0 = time.monotonic()     # the late-frame DISREQ (3.9) checks its entry against the real clock
        self.now = [self.t0]

    def _service(self, at=None):
        """One run of the per-second service on A at monotonic time t0 + at."""
        if at is not None:
            self.now[0] = self.t0 + at
        with mock.patch.object(l4mod.time, 'monotonic', lambda: self.now[0]):
            with self.a.db.lock:
                self.a.l4.node_gone_service()
        self.a.dispatch_sessions()

    def _circuit(self):
        self.advance(15)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        cir.session = session
        session.circuit = cir
        pump()
        self.advance(2)
        self.a.dispatch_sessions()
        self.assertEqual(cir.state, CONNECTED)
        remote = self.c.l4.active()[0]
        self.assertEqual(remote.state, CONNECTED)
        self._service(0)                    # node present: seen
        self.assertTrue(cir.node_seen)
        return cir, remote, session

    def _link_loss(self):
        """L2 link A-B gone on both ends: A drops BBB and every node behind it."""
        self.a._handle(('link_down', self.a.db.find_peer('BBB').conn))
        self.b._handle(('link_down', self.b.db.find_peer('AAA').conn))
        self.assertNotIn('CCC', self.a.db.nodes)

    def _link_back(self):
        link(self.a, self.b)
        pump()
        self.advance(15)
        self.assertIn('CCC', self.a.db.nodes)


class TestNodeGone(NodeGoneBase):
    def test_node_back_within_term_keeps_the_circuit(self):
        cir, remote, session = self._circuit()
        self._link_loss()
        self._service(1)
        self.assertEqual(cir.node_gone_at, self.t0 + 1)
        self._service(40)
        self.assertEqual(cir.state, CONNECTED)
        self._link_back()
        self._service(45)
        self.assertEqual(cir.node_gone_at, 0.0)
        self._service(400)                  # far beyond the term: the node is back, nothing ends
        self.assertEqual(cir.state, CONNECTED)
        self.assertEqual(session.state, 'connected')

    def test_beyond_term_ends_with_message_and_sends_nothing(self):
        cir, remote, session = self._circuit()
        self._link_loss()
        sent = []
        with mock.patch.object(self.a.l4, '_to_l3', side_effect=lambda *a, **k: sent.append(a)):
            self._service(1)
            self._service(1 + L4_NODE_GONE - 1)
            self.assertEqual(cir.state, CONNECTED)
            with self.assertLogs(logger, logging.INFO) as logs:
                self._service(1 + L4_NODE_GONE)
        self.assertEqual(cir.state, DISCONNECTED)
        self.assertEqual(session.state, 'disc:node_gone')
        self.assertEqual(sent, [])
        self.assertEqual(self.a.counters.get('l4_node_gone'), 1)
        self.assertTrue(any(f'CCC gone for {L4_NODE_GONE} s, 1 circuit(s) ended' in line for line in logs.output))
        self.assertEqual(cir.end_cause, 'node_lost')        # route check: no new failure signal
        self.assertIn(('CCC', cir.index, cir.my_id), self.a.l4._gone)   # kept for the late DISREQ (3.9)

    def test_term_zero_is_off(self):
        """ 0 = the service is off, node_lost as before (TNN l3tol4): the link loss ends the circuit at once.
        Before R65 nobody called node_lost for nodes dropped by the link loss itself - the circuit stayed
        CONNECTED until the L4 tries ran out; this test held that """
        cir, remote, session = self._circuit()
        self.a.params['l4_node_gone'] = 0
        self._link_loss()
        self.assertNotEqual(cir.state, CONNECTED)
        self.assertEqual(cir.end_cause, 'node_lost')
        self.assertEqual(cir.node_gone_at, 0.0)

    def test_node_lost_by_obsolescence(self):
        """0 = off keeps node_lost as before (ends at once); with a term the service decides."""
        cir, remote, session = self._circuit()
        with self.a.db.lock:
            self.a.l4.node_lost('CCC')
        self.assertEqual(cir.state, CONNECTED)
        self.a.params['l4_node_gone'] = 0
        with self.a.db.lock:
            self.a.l4.node_lost('CCC')
        self.a.dispatch_sessions()
        self.assertEqual(cir.state, DISCONNECTED)
        self.assertEqual(session.state, 'disc:failure')

    def test_disc_request_ends_at_once(self):
        cir, remote, session = self._circuit()
        with self.a.db.lock:
            self.a.l4._endcir(cir)
        WIRE.clear()                        # the DISREQ never arrives, no DISACK
        self.assertEqual(cir.state, DISC_REQUEST)
        self._link_loss()
        self._service(1)
        self.assertEqual(cir.state, DISCONNECTED)
        self.assertEqual(session.state, 'disc:disc')        # the normal end message, no 'node unreachable'
        self.assertIn(('CCC', cir.index, cir.my_id), self.a.l4._gone)
        self.assertFalse(self.a.counters.get('l4_node_gone'))

    def test_setup_has_the_same_term(self):
        self.advance(15)
        session = FakeSession()
        cir = self.a.l4.connect(session, 'CCC', 'AAA-1')
        cir.session = session
        WIRE.clear()                        # the CONREQ never arrives
        self._service(0)
        self._link_loss()
        self._service(1)
        self._service(L4_NODE_GONE)
        self.assertEqual(cir.state, LINK_SETUP)
        self._service(1 + L4_NODE_GONE)
        self.assertEqual(cir.state, DISCONNECTED)
        self.assertEqual(session.state, 'disc:node_gone')
        self.assertNotIn(('CCC', cir.index, cir.my_id), self.a.l4._gone)  # no partner address in setup

    def test_node_never_known_is_left_to_l4(self):
        cir, remote, session = self._circuit()
        cir.node_seen = False               # e.g. CONREQ from a node that is not in our table
        self._link_loss()
        for at in (1, 1000):
            self._service(at)
        self.assertEqual(cir.state, CONNECTED)

    def test_node_back_after_term_late_frame_gets_one_disreq(self):
        cir, remote, session = self._circuit()
        self._link_loss()
        self._service(1)
        self._service(1 + L4_NODE_GONE)
        self.assertEqual(cir.state, DISCONNECTED)
        self._link_back()
        self._service(200)
        self.assertEqual(cir.state, DISCONNECTED)           # stays ended
        self.assertEqual(remote.state, CONNECTED)
        self.c.l4.queue_user_data(remote, b'still there?\r')
        self.advance(3)
        self.assertEqual(remote.state, DISCONNECTED)        # ended by A's DISREQ, not by retries
        self.assertEqual(remote.stats['retries'], 0)

    def test_node_seen_when_the_circuit_is_made(self):
        """Review DEV-Plan-Protokoll (NIT): a node lost within the first second of a new circuit counts as known."""
        self.advance(15)
        cir = self.a.l4.connect(FakeSession(), 'CCC', 'AAA-1')
        self.assertTrue(cir.node_seen)
        pump()
        remote = self.c.l4.active()[0]
        self.assertTrue(remote.node_seen)                   # incoming: AAA is in CCC's table

    def test_worker_second_runs_the_service(self):
        with mock.patch.object(self.a.l4, 'node_gone_service') as service:
            self.a._second_tick(1)
        service.assert_called_once_with()


class TestParam(unittest.TestCase):
    def test_factory_value_and_old_configs(self):
        self.assertEqual(DEFAULT_PARAMS['l4_node_gone'], 60)
        old = getNew_routing_cfg()
        old['params'].pop('l4_node_gone', None)
        self.assertEqual(normalize_routing_cfg(old)['params']['l4_node_gone'], 60)
        for value, want in ((0, 0), (5, 10), (10, 10), (600, 600), (9999, 3600)):
            cfg = getNew_routing_cfg()
            cfg['params']['l4_node_gone'] = value
            self.assertEqual(normalize_routing_cfg(cfg)['params']['l4_node_gone'], want, value)

    def test_foreign_params_without_key(self):
        e = SimpleNamespace(params={}, db=SimpleNamespace(nodes={}))
        self.assertEqual(l4mod.NetRomL4._node_gone_term(SimpleNamespace(p=e.params)), L4_NODE_GONE)


class TestMessage(unittest.TestCase):
    def _session(self):
        return mock.Mock(_disconnected=False, _popt_handler=SimpleNamespace(), cli_uplink=False, is_link=False,
                         l2_uplink=True, to_call_str='MD9CCC', net_label='NET/ROM')

    def test_node_gone_message(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        s = self._session()
        NetRomL4Session.on_netrom_disconnect(s, 'node_gone')
        s.send_sys_Msg_to_gui.assert_called_once_with('\r*** Failure with MD9CCC (NET/ROM): node unreachable\r')
        s.send_to_link.assert_called_once_with(b'\r*** Failure with MD9CCC: node unreachable\r')

    def test_failure_message_unchanged(self):
        from ax25.ax25_netrom.l4_session import NetRomL4Session
        s = self._session()
        NetRomL4Session.on_netrom_disconnect(s, 'failure')
        s.send_sys_Msg_to_gui.assert_called_once_with('\r*** Failure with MD9CCC (NET/ROM)\r')


if __name__ == '__main__':
    unittest.main()
