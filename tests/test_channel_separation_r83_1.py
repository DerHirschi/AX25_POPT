"""
R83-1 B3 - MANDATORY TEST channel separation (KOORDINATION>CORE-346, user: standard module from R83-1 on).
Every link is a channel of its own, with its C text. Live (2.127.103): a self-connect over AXIP localhost
(MD2AAA-2 > MD2AAA, both ends in the same port) put the incoming and the outgoing link on the SAME channel, no C text,
DISC after 15 s - the incoming SABM was taken as the answer of the own outgoing link, whose address is its reverse
(CORE-339 table check both ways). Now an incoming SABM checks its own address only.

Matrix (real AX25Port, AX25Conn, ConnectionManager - tests/node_e2e_sim.py, station MD2DIG, CLI NODE):
- own calls: self-connect MD2DIG-2 > MD2DIG and MD2DIG > MD2DIG-2 in one port (the port hears its own frames);
- foreign calls: the same call pair both ways in one port (MD1AAA > MD2DIG in, MD2DIG > MD1AAA out);
- own echoes: own frames coming back (AXIP echo, KISS echo) create, take over or end no channel.
Calls MD<n>xxx.
"""
import unittest

from node_e2e_sim import CALL_A, STATION, NodeSim
from portgroup_sim import decode

HOLD_S = 20.0       # live: DISC after 15 s


class _Loop:
    """ the port hears what it sends (AXIP to localhost, KISS echo): every own frame comes back into rx_handler """

    def __init__(self, sim, echo=True):
        self.sim, self.port, self.back = sim, sim.ports[sim.mh_port], []
        send = self.port.tx_out

        def tx_out(fr, ch=0):
            send(fr, ch)
            if echo:
                self.back.append(bytes(fr.data_bytes))
        self.port.tx_out = tx_out

    def step(self):
        self.sim.step()
        while self.back:
            self.port.rx_handler(decode(self.back.pop(0)))

    def run_until(self, cond, max_s=60.0):
        end = self.sim.clock.now + max_s
        while not cond():
            if self.sim.clock.now >= end:
                return False
            self.step()
        return True

    def run_for(self, seconds):
        end = self.sim.clock.now + seconds
        while self.sim.clock.now < end:
            self.step()


def _up(conns):
    return [c for c in conns if c.l3_state_id == 5]


class TestSelfConnect(unittest.TestCase):

    def _self_connect(self, own, dest, second_station=False):
        with NodeSim(mode='node') as sim:
            if second_station:                  # the called SSID is an own station of its own (config as live)
                sim.cfg['port_cfgs'][sim.mh_port]['parm_StationCalls'] = [STATION, dest]
                sim.cfg['stat_cfgs'][dest] = dict(sim.cfg['stat_cfgs'][STATION], stat_parm_Call=dest)
            sim.a.closed = True                 # the simulated caller MD1AAA stays silent here
            loop = _Loop(sim)
            port = sim.ports[sim.mh_port]
            out, why = sim.manager.new_outgoing_connection(dest_call=dest, own_call=own, port_id=sim.mh_port,
                                                           exclusive=True, channel=1)
            self.assertTrue(out, why)
            self.assertTrue(loop.run_until(lambda: len(_up(port.connections.values())) == 2, 30),
                            [(c.uid, c.l3_state_id, c.ch_index) for c in port.connections.values()])
            inc = [c for c in port.connections.values() if c is not out]
            self.assertEqual(len(inc), 1)
            self.assertEqual((inc[0].my_call_str, inc[0].to_call_str), (dest, own))
            self.assertNotEqual(int(inc[0].ch_index), int(out.ch_index), 'both ends on one channel')
            loop.run_for(HOLD_S)
            self.assertEqual(len(_up(port.connections.values())), 2, 'a link ended by itself')
            self.assertIn(f'{dest} ('.encode(), bytes(out.rx_buf_rawData), 'no C text / prompt of the called end')
            self.assertEqual(sim.errors.lines, [])
            return out, inc[0]

    def test_ssid_to_station(self):
        self._self_connect(f'{STATION}-2', STATION)

    def test_station_to_own_ssid_station(self):
        self._self_connect(STATION, f'{STATION}-2', second_station=True)


class TestForeignPairBothWays(unittest.TestCase):

    def test_in_and_out_with_the_same_peer(self):
        """ MD1AAA calls MD2DIG; then MD2DIG calls MD1AAA in the same port: one address is one AX.25 link, so the
            second goes out with another own SSID - two links, two channels """
        with NodeSim(mode='node') as sim:
            port = sim.ports[sim.mh_port]
            sim.a.set_T1()
            self.assertTrue(sim.run_until(sim.a_up, 30))
            self.assertEqual(len(port.connections), 1)
            out, why = sim.manager.new_outgoing_connection(dest_call=CALL_A, own_call=STATION, port_id=sim.mh_port,
                                                           exclusive=True, channel=2)
            self.assertTrue(out, why)
            conns = list(port.connections.values())
            self.assertEqual(len(conns), 2, [c.uid for c in conns])
            self.assertEqual(len({c.uid for c in conns}), 2)
            self.assertEqual(len({int(c.ch_index) for c in conns}), 2, 'two links on one channel')
            self.assertEqual(sim.errors.lines, [])


class TestOwnEcho(unittest.TestCase):

    def test_echo_of_an_outgoing_link_to_a_foreign_call(self):
        """ MD2DIG calls MD1AAA; every own frame comes back (AXIP/KISS echo): no second link, no channel change,
            the link comes up and stays """
        with NodeSim(mode='node') as sim:
            loop = _Loop(sim)
            port = sim.ports[sim.mh_port]
            sim.a.closed = True                 # MD1AAA does not answer: only the echo of our own frames comes in
            out, why = sim.manager.new_outgoing_connection(dest_call=CALL_A, own_call=STATION, port_id=sim.mh_port,
                                                           exclusive=True, channel=1)
            self.assertTrue(out, why)
            ch = int(out.ch_index)
            loop.run_for(8)
            self.assertEqual(list(port.connections.values()), [out], [c.uid for c in port.connections.values()])
            self.assertLess(out.l3_state_id, 5, 'the echo of our SABM was taken as an answer')
            self.assertEqual(int(out.ch_index), ch)
            self.assertEqual(sim.errors.lines, [])


if __name__ == '__main__':
    unittest.main()
