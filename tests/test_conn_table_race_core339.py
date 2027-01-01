"""
KOORDINATION>CORE-339 (flake of test_l4_connected_telnet_core328 on ws2): the check 'address free' and the entry of
a new link in the port's table were two steps with the build of the AX25Conn (0.5 s under load) between them. Two
nodes with a link to each other set it up at the same time: node B accepted A's SABM (port thread) while its own
routing connect to A was being built (core thread) - then the outgoing link overwrote the incoming one. Two L2
links for one address, B's routing on the dead one, A's frames piled up, no CONNECT ACK, no prompt of B.

Real AX25Port, AX25Conn and ConnectionManager of D (tests/node_e2e_sim.py).
- the outgoing build is held while the peer's SABM comes in on a second thread (the port thread): one link object;
- KOORDINATION>CORE-340: both ways at the same time from two threads over many rounds, under a time limit (no
  deadlock: nothing is built or called under the table lock) - every link object built is in the table (none
  overwritten) and each address has one.
Calls MD<n>xxx.
"""
import threading
import unittest
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod
from node_e2e_sim import CALL_A, STATION, NodeSim
from tw_digi_helpers import ctl_u, raw_frame
from portgroup_sim import decode

PEER_WAIT_S = 1.0       # how long the build waits for the peer's SABM thread
ROUNDS = 30
ROUND_LIMIT_S = 10.0    # a thread still running after this: hangs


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

    def test_both_ways_from_two_threads(self):
        with NodeSim(mode='node') as sim:
            port = sim.ports[sim.mh_port]
            real = port_mod.AX25Conn
            built = []
            built_lock = threading.Lock()

            def build(ax25_frame, *args, **kw):
                conn = real(ax25_frame, *args, **kw)
                with built_lock:
                    built.append(conn)
                return conn
            with mock.patch.object(port_mod, 'AX25Conn', build):
                for n in range(ROUNDS):
                    peer = 'MD1%s%s' % ('ABCDEFGHIJ'[n // 10], 'KLMNOPQRST'[n % 10])
                    start = threading.Barrier(2)
                    errors = []

                    def outgoing(peer=peer, start=start, errors=errors):
                        try:
                            start.wait(ROUND_LIMIT_S)
                            port.build_new_connection(own_call=STATION, dest_call=peer, via_calls=[])
                        except Exception as ex:     # noqa: BLE001  reported below
                            errors.append(repr(ex))

                    def incoming(peer=peer, start=start, errors=errors):
                        try:
                            start.wait(ROUND_LIMIT_S)
                            port.rx_handler(decode(raw_frame(peer, STATION, (), (), ctl_u('SABM'), None)))
                        except Exception as ex:     # noqa: BLE001  reported below
                            errors.append(repr(ex))
                    threads = [threading.Thread(target=outgoing, name='sim-core-thread'),
                               threading.Thread(target=incoming, name='sim-port-thread')]
                    for th in threads:
                        th.start()
                    for th in threads:
                        th.join(ROUND_LIMIT_S)
                    with self.subTest(round=n, peer=peer):
                        self.assertEqual([th.name for th in threads if th.is_alive()], [], 'hangs')
                        self.assertEqual(errors, [])
                        mine = [c for c in built if c.to_call_str == peer]
                        self.assertGreaterEqual(len(mine), 1)
                        table = [c for c in port.connections.values() if c.to_call_str == peer]
                        for conn in mine:
                            self.assertIn(conn, table, 'link object %s overwritten' % conn.uid)
                        addresses = [(c.my_call_str, c.to_call_str) for c in table]
                        self.assertEqual(len(addresses), len(set(addresses)), addresses)
            self.assertEqual(sim.errors.lines, [])


if __name__ == '__main__':
    unittest.main()
