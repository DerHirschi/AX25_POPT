"""
A switched-off link stays off: after a restart (config load), when the neighbour connects us,
sends NODES or NET/ROM frames, and when a connect request was queued before the switch-off.
Only the sysop switches it on again.
"""
import unittest
from types import SimpleNamespace

from ax25.ax25_netrom import codec
from tests.test_routing_sim import make_engine, FakeConn, WIRE, ENGINES

NBR = 'MD2NBR'


def drain(eng):
    while not eng._q.empty():
        eng._handle(eng._q.get())


class TestDisabledLink(unittest.TestCase):
    def setUp(self):
        WIRE.clear()
        ENGINES.clear()
        self.e = make_engine('MD1NOD', 'NODE', [])
        # restart: links come from the stored config
        self.load(enabled=False)

    def load(self, enabled: bool, auto_ports=None):
        routing = dict(links=[dict(call=NBR, typ='I', port_id=0, enabled=enabled)])
        self.e.auto.configure(dict(ports=auto_ports or {}, max_km=0, unknown=True))
        peers = self.e.auto.merge(self.e.links.build_peers(routing))
        self.e.db.set_peers(peers)
        self.e.refresh_claim_map()
        return self.e.db.find_peer(NBR, 0)

    def incoming(self):
        conn = FakeConn(self.e, 'MD1NOD', NBR)
        conn.is_incoming_conn = True
        conn.my_call_str = 'MD1NOD'
        conn.l3_state_id = 5
        return conn

    def test_loaded_disabled(self):
        peer = self.e.db.find_peer(NBR, 0)
        self.assertFalse(peer.enabled)
        self.assertFalse(self.e.links.needs_l2_link(peer))
        self.e.links.tick()
        self.assertEqual(list(self.e.links._requests), [])          # never connected by us
        self.assertFalse(peer.snapshot()['enabled'])                 # display: switched off

    def test_neighbour_connects_us(self):
        conn = self.incoming()
        self.assertIsNone(self.e.claim_incoming_link(conn))         # no interlink
        # with autorouting on the port: the configured (switched-off) link wins
        self.load(enabled=False, auto_ports={0: 2})
        self.assertIs(self.e.claim_auto_link(conn, 0xCF), False)
        drain(self.e)
        peer = self.e.db.find_peer(NBR, 0)
        self.assertFalse(peer.enabled or peer.auto or peer.is_up)
        self.assertEqual(self.e.auto.snapshot()['refused'][0]['reason'], 'configured')

    def test_nodes_broadcast_ignored(self):
        payload = codec.encode_nodes_broadcast('NBR', [])
        self.load(enabled=False, auto_ports={0: 1})
        self.e._handle(('ui', 0, dict(from_call_str=NBR, to_call_str='NODES', payload=payload)))
        peer = self.e.db.find_peer(NBR, 0)
        self.assertFalse(peer.enabled or peer.auto)
        self.assertEqual(peer.routes, {} if isinstance(peer.routes, dict) else type(peer.routes)())

    def test_link_up_of_disabled_link_is_dropped(self):
        conn = self.incoming()
        self.e._handle(('link_up', conn))
        peer = self.e.db.find_peer(NBR, 0)
        self.assertFalse(peer.is_up)
        self.assertIsNone(peer.conn)
        self.assertIn(('disconnect_conn', conn), list(self.e.links._requests))

    def test_queued_connect_after_switch_off(self):
        peer = self.load(enabled=True)
        self.e.links.tick()
        self.assertIn(('connect', peer), list(self.e.links._requests))
        self.load(enabled=False)                                     # sysop switches it off
        made = []
        self.e.popt = SimpleNamespace(connection_manager=SimpleNamespace(
            new_outgoing_connection=lambda **kw: made.append(kw) or (None, 'x')))
        self.e.links.core_task()
        self.assertEqual(made, [])                                   # no connect any more
        drain(self.e)
        self.assertEqual(peer.link_state, 'down')

    def test_user_connection_of_disabled_link_station_stays(self):
        """The station of a switched-off link connects us as a user (node call or another own
        call, text PID): it is no interlink, so the routing never sees it and never disconnects it.
        (AX25Conn reports link up/down only when l3_link is set; claim_auto_link only for PID CF/CE.)"""
        self.load(enabled=False, auto_ports={0: 2})
        for my_call in ('MD1NOD', 'MD1USR'):
            conn = self.incoming()
            conn.my_call_str = my_call
            conn.l3_link = None
            self.assertIsNone(self.e.claim_incoming_link(conn))
            self.assertIsNone(conn.l3_link)
        if my_call != 'MD1NOD':
            self.assertIsNone(self.e.claim_auto_link(conn, 0xCF))   # not the node call
        self.e.links.tick()
        drain(self.e)
        self.assertEqual([r for r in self.e.links._requests if r[0] == 'disconnect_conn'], [])
        peer = self.e.db.find_peer(NBR, 0)
        self.assertFalse(peer.is_up)
        self.assertIsNone(peer.conn)

    def test_switch_on_again(self):
        peer = self.load(enabled=True)
        self.assertTrue(self.e.links.needs_l2_link(peer))
        conn = self.incoming()
        self.assertIs(self.e.claim_incoming_link(conn), self.e)
        self.e._handle(('link_up', conn))
        self.assertTrue(peer.is_up)


if __name__ == '__main__':
    unittest.main()
