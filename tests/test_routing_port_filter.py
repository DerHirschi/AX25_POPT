"""Port filter of a user port (Telnet link_ports, user decision 2026-12-19: 'never send on
locked ports'): NET/ROM circuits, route tests and PING of such a user never leave on a locked port."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.routing.constants import INP, DG
from core.routing.routing_db import Peer, user_port_filter
from tests.test_routing_cli import make_node_cli
from tests.test_routing_sim import RoutingSimBase, FakeConn, pump

ALLOWED = {0}


def allowed(port_id: int) -> bool:
    return int(port_id) in ALLOWED


def user_conn(port_ok=allowed):
    return SimpleNamespace(own_port=SimpleNamespace(link_port_allowed=port_ok), to_call_str='MD8TES',
                           port_id=9)


class TestUserPortFilter(unittest.TestCase):
    def test_source(self):
        self.assertIs(user_port_filter(user_conn()), allowed)
        self.assertIsNone(user_port_filter(SimpleNamespace(own_port=SimpleNamespace())))   # radio port
        self.assertIsNone(user_port_filter(None))

    def test_user_connection_passed_on(self):
        """Telnet T6: link_port_allowed(port_id, conn) decides per user (guest or not). The filter
        must pass the user's own connection, else one guest online restricts every Telnet user."""
        calls = []

        def gate(port_id, conn=None):
            calls.append((port_id, conn))
            return conn is not None and conn.to_call_str == 'MD8TES' and port_id == 1

        conn = user_conn(gate)
        port_ok = user_port_filter(conn)
        self.assertTrue(port_ok(1))
        self.assertFalse(port_ok(2))
        self.assertEqual(calls, [(1, conn), (2, conn)])
        other = user_conn(gate)
        other.to_call_str = 'MD9TES'
        self.assertFalse(user_port_filter(other)(1))


class TestPortFilterRouting(RoutingSimBase):
    """A knows CCC over BBB (port 0) and over the faster DDD (port 1, locked for the user)."""

    def setUp(self):
        super().setUp()
        self.ddd = Peer(dict(call='DDD', port_id=1, typ=INP))
        self.ddd.quality = 1
        self.ddd.set_link_state('up')
        self.ddd.conn = FakeConn(self.a, 'AAA', 'DDD')
        self.a.db.set_peers(list(self.a.db.peers) + [self.ddd])
        bbb = self.a.db.find_peer('BBB', 0)
        bbb.quality = 5
        self.a.db.add_route(bbb, 'CCC', 20)
        self.a.db.add_route(self.ddd, 'CCC', 2)
        self.sent = []
        orig = self.a.l3._send_i

        def spy(peer, frame):
            self.sent.append(peer.call)
            if peer is self.ddd:
                return True
            return orig(peer, frame)
        self.a.l3._send_i = spy

    def test_find_best(self):
        self.assertIs(self.a.db.find_best('CCC', DG)[1], self.ddd)
        self.assertEqual(self.a.db.find_best('CCC', DG, port_ok=allowed)[1].call, 'BBB')
        self.assertEqual(self.a.db.iscall('CCC', DG, allowed)[1].call, 'BBB')
        self.assertIsNone(self.a.db.find_best('CCC', DG, port_ok=lambda p: False)[1])

    def test_circuit_frames_only_on_allowed_ports(self):
        session = MagicMock()
        cir = self.a.l4.connect(session, 'CCC', 'MD8TES', port_ok=allowed)
        self.assertIsNotNone(cir)
        self.assertIs(cir.port_ok, allowed)
        self.assertEqual(self.sent, ['BBB'])            # CONREQ not over the faster DDD
        # every frame is routed again: still never over the locked port
        self.a.l4._to_l3(cir.l3node, b'\x00' * 20, port_ok=cir.port_ok)
        self.assertEqual(set(self.sent), {'BBB'})
        # without an allowed way the frame is not sent (L4 ends the circuit by its timeouts)
        self.a.db.find_peer('BBB').set_link_state('down')
        self.a.db.find_peer('BBB').quality = 0
        before = len(self.sent)
        self.assertFalse(self.a.l3.send_l4('CCC', b'\x00' * 20, allowed))
        self.assertEqual(len(self.sent), before)
        # a circuit without filter takes the best way
        self.assertTrue(self.a.l3.send_l4('CCC', b'\x00' * 20))
        self.assertEqual(self.sent[-1], 'DDD')

    def test_circuit_end_drops_filter(self):
        cir = self.a.l4.connect(MagicMock(), 'CCC', 'MD8TES', port_ok=allowed)
        self.a.l4._end(cir, 'test')
        self.assertIsNone(cir.port_ok)                 # a later (incoming) circuit in this slot: no filter

    def test_connect_event_takes_session_filter(self):
        session = MagicMock()
        session.port_ok = allowed
        self.a._handle(('l4_connect', session, 'CCC', 'MD8TES'))
        self.assertIs(session.circuit.port_ok, allowed)
        self.assertEqual(self.sent, ['BBB'])

    def test_cli_connect_no_allowed_way(self):
        only_locked = (lambda p: int(p) == 5)
        session, err = self.a.cli_l4_connect(user_conn(only_locked), 'CCC')
        self.assertIsNone(session)
        self.assertEqual(err, 'No route to CCC over an allowed port')
        session, err = self.a.cli_l4_connect(user_conn(only_locked), 'UNKNOWN')
        self.assertEqual((session, err), (None, ''))      # unknown: the normal AX.25 way is tried

    def test_route_test(self):
        uid, err = self.a.route_trace('CCC', requester='MD8TES', port_ok=allowed)
        self.assertTrue(uid, err)
        self.assertEqual(self.sent, ['BBB'])
        self.assertEqual(self.a.nrr.pending[uid]['via'], 'BBB')
        uid, err = self.a.route_trace('CCC', requester='MD8TES', port_ok=lambda p: False)
        self.assertEqual(uid, 0)
        self.assertEqual(self.sent, ['BBB'])
        # first hop test of a sysop over a locked port
        uid, err = self.a.route_trace('CCC', requester='MD8TES', via='DDD', port_ok=allowed)
        self.assertEqual(uid, 0)
        self.assertIn('not allowed', err)
        # without filter: the best way
        uid, _err = self.a.route_trace('CCC', requester='MD8TES')
        self.assertTrue(uid)
        self.assertEqual(self.sent[-1], 'DDD')
        pump()


class TestPortFilterCli(unittest.TestCase):
    def _run(self, cli, cmd, args=''):
        cli.set_parameter([a.encode() for a in args.split()] if args else [])
        return cli._command_set[cmd][1]()

    def test_ping_refused_with_port_filter(self):
        eng = MagicMock()
        eng.ip_ping.return_value = 1
        cli = make_node_cli(engine=eng)
        cli._connection.own_port.link_port_allowed = allowed
        self.assertIn('PING: not allowed on this port', self._run(cli, 'PING', '44.1.2.3'))
        eng.ip_ping.assert_not_called()

    def test_route_test_passes_filter(self):
        eng = MagicMock()
        eng.route_trace.return_value = (0, '')
        cli = make_node_cli(engine=eng)
        cli._connection.own_port.link_port_allowed = allowed
        with unittest.mock.patch('core.routing.cli_view.show_nodes', return_value=('x\r', 'CCC')):
            self._run(cli, 'NODES', 'CCC')
        self.assertIs(eng.route_trace.call_args.kwargs['port_ok'], allowed)

    def test_ip_port_rejects_virtual_port(self):
        cli = make_node_cli(engine=MagicMock())
        radio = SimpleNamespace(portname='VHF')
        telnet = SimpleNamespace(portname='TELNET', is_virtual_port=True)
        target = cli._command_set['IPROUTE'][1].__self__         # CliCmdIp of the node CLI
        target._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: radio, 3: telnet}))
        self.assertEqual(target._port_id('0'), 0)
        self.assertEqual(target._port_id('VHF'), 0)
        self.assertIsNone(target._port_id('3'))
        self.assertIsNone(target._port_id('TELNET'))


if __name__ == '__main__':
    unittest.main()
