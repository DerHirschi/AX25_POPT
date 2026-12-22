"""
Port of an incoming NET/ROM session (security bug hunt R42, SECURITY>NETROM-9, coordinator 22.12.): never port 0
as a stand-in. Port 0 is often a radio port, and rights by port (converse admin, BBS forward partner, C text,
login reports) took a NET/ROM user from an unknown neighbour as one on that port.

- _peer_port(call): port of the best route's link, None when the engine knows none.
- The session of an incoming circuit gets the port of the link the CONREQ came over (cir.rx_peer), not the
  route back to the claimed origin node; unclear -> NO_PORT (-1), which matches no port config.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.popt_config import POPT_CFG
from ax25.ax25_netrom import l4_session  # noqa: F401  (loaded, so mock.patch finds it)
from core.routing import engine as engine_mod
from core.routing.engine import NO_PORT, RoutingEngine

USER = 'MD3USR'


class TestPortHelpers(unittest.TestCase):
    def eng(self, peer):
        return SimpleNamespace(db=SimpleNamespace(iscall=lambda call: (object() if peer else None, peer, 0)))

    def test_unknown_call_none_not_0(self):
        self.assertIsNone(RoutingEngine._peer_port(self.eng(None), 'MD9XXX'))

    def test_known_link_port(self):
        self.assertEqual(RoutingEngine._peer_port(self.eng(SimpleNamespace(port_id=2)), 'MD2NBR'), 2)
        self.assertEqual(RoutingEngine._peer_port(self.eng(SimpleNamespace(port_id=0)), 'MD2NBR'), 0)   # real link

    def test_invalid_port_ids(self):
        for bad in (None, -1, True, '0', 1.0):
            self.assertIsNone(engine_mod._port_of(SimpleNamespace(port_id=bad)), bad)

    def test_no_port_matches_no_port_config(self):
        self.assertEqual(POPT_CFG.get_port_CFG_fm_id(NO_PORT), {})

    def test_circuit_port_from_rx_peer(self):
        self.assertIsNone(engine_mod._circuit_port(SimpleNamespace()))
        self.assertIsNone(engine_mod._circuit_port(SimpleNamespace(rx_peer=None)))
        self.assertEqual(engine_mod._circuit_port(SimpleNamespace(rx_peer=SimpleNamespace(port_id=3))), 3)


class TestIncomingSession(unittest.TestCase):
    def setUp(self):
        self.made = []

        def session(popt, **kw):
            self.made.append(kw)
            return SimpleNamespace(uid='u1', _is_service_connection=False, start_cli=lambda: None,
                                   conn_cleanup=lambda: None, via_calls=[])
        patcher = mock.patch('ax25.ax25_netrom.l4_session.NetRomL4Session', side_effect=session)
        patcher.start()
        self.addCleanup(patcher.stop)
        cm = SimpleNamespace(l4_sessions={}, insert_new_connection_PH=lambda **kw: None,
                             accept_new_connection=lambda conn: None)
        # the route back to every node leaves on port 0 (a radio port), as the old fallback did
        self.eng = SimpleNamespace(
            popt=SimpleNamespace(connection_manager=cm), _peer_port=lambda call: 0,
            db=SimpleNamespace(lock=threading.RLock(), iscall=lambda call: (None, SimpleNamespace(port_id=0), 0)),
            l4_disconnect=lambda cir: None)

    def incoming(self, **kw):
        cir = SimpleNamespace(user_call=USER, local_call='MD1NOD', l3node='MD3NBR', origin_node='MD3NBR', **kw)
        RoutingEngine._new_incoming_session(self.eng, cir)
        self.assertEqual(len(self.made), 1)
        return self.made[0]['port_id']

    def test_unknown_neighbour_no_port(self):
        self.assertEqual(self.incoming(), NO_PORT)

    def test_rx_peer_none_no_port(self):
        self.assertEqual(self.incoming(rx_peer=None), NO_PORT)

    def test_port_of_the_arrival_link_not_the_route(self):
        self.assertEqual(self.incoming(rx_peer=SimpleNamespace(port_id=4)), 4)      # AXIP link, route on 0



if __name__ == '__main__':
    unittest.main()
