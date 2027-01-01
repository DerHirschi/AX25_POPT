"""
KOORDINATION>CORE-339 (flake of test_l4_connected_telnet_core328 on ws2): the check 'address free' and the entry of
a new link in the port's table were two steps with the build of the AX25Conn (0.5 s under load) between them. Two
nodes with a link to each other set it up at the same time: node B accepted A's SABM (port thread) while its own
routing connect to A was being built (core thread) - then the outgoing link overwrote the incoming one. Two L2
links for one address, B's routing on the dead one, A's frames piled up, no CONNECT ACK, no prompt of B.

Real AX25Port, AX25Conn and ConnectionManager of D (tests/node_e2e_sim.py). The outgoing build is held until the
peer's SABM has had its chance to come in on a second thread (the port thread). Whatever the order: one link
object for the address, and the SABM reaches it. Calls MD<n>xxx.
"""
import threading
import unittest
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod
from node_e2e_sim import CALL_A, STATION, NodeSim
from tw_digi_helpers import ctl_u, raw_frame
from portgroup_sim import decode

PEER_WAIT_S = 1.0       # how long the build waits for the peer's SABM thread


class TestConnectCollision(unittest.TestCase):

    def test_incoming_sabm_while_outgoing_is_built(self):
        with NodeSim(mode='node') as sim:
            port = sim.ports[sim.mh_port]
            real = port_mod.AX25Conn
            built = []
            peer = []

            def sabm_of_a():
                port.rx_handler(decode(raw_frame(CALL_A, STATION, (), (), ctl_u('SABM'), None)))

            def slow_build(ax25_frame, *args, **kw):
                if not kw.get('rx', True) and not peer:
                    th = threading.Thread(target=sabm_of_a, name='sim-port-thread')
                    peer.append(th)
                    th.start()
                    th.join(PEER_WAIT_S)        # with the fix the SABM waits for this build
                conn = real(ax25_frame, *args, **kw)
                built.append(conn)
                return conn
            with mock.patch.object(port_mod, 'AX25Conn', slow_build):
                out = port.build_new_connection(own_call=STATION, dest_call=CALL_A, via_calls=[])
                peer[0].join(10)
            self.assertFalse(peer[0].is_alive())
            self.assertTrue(out)
            same = [c for c in built if {c.my_call_str, c.to_call_str} == {STATION, CALL_A}]
            self.assertEqual(len(same), 1, 'two link objects for one address: %r' % [c.uid for c in built])
            self.assertIs(port.connections.get(out.uid), out)
            self.assertEqual([c for c in port.connections.values() if c is not out and
                              {c.my_call_str, c.to_call_str} == {STATION, CALL_A}], [])
            self.assertEqual(sim.errors.lines, [])


if __name__ == '__main__':
    unittest.main()
