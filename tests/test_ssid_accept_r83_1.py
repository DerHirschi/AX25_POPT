"""
R83-1 B1 (KOORDINATION>CORE-346): a PoPT station without SSID takes connects to every SSID of its call, except an
SSID another own entity names explicitly (an own station with that SSID on any port, the node call, a digi SSID of an
enabled digi) - those come first. Before: only the exact call; a SABM to MD2DIG-1 at station MD2DIG went unanswered.

Real AX25Port, AX25Conn and ConnectionManager of D (tests/node_e2e_sim.py), station MD2DIG without SSID on port 0.
Calls MD<n>xxx.
"""
import unittest

from cfg.default_config import getNew_port_cfg
from node_e2e_sim import CALL_A, STATION, NodeSim
from tw_digi_helpers import ctl_u, raw_frame
from portgroup_sim import decode


def _sabm(port, to_call):
    port.rx_handler(decode(raw_frame(CALL_A, to_call, (), (), ctl_u('SABM'), None)))


def _links_to(port, my_call):
    return [c for c in port.connections.values() if c.my_call_str == my_call and c.to_call_str == CALL_A]


class TestSsidAccept(unittest.TestCase):

    def test_other_ssid_taken_by_station_without_ssid(self):
        for ssid in (1, 7, 15):
            with self.subTest(ssid=ssid), NodeSim(mode='node') as sim:
                port = sim.ports[sim.mh_port]
                _sabm(port, f'{STATION}-{ssid}')
                links = _links_to(port, f'{STATION}-{ssid}')
                self.assertEqual(len(links), 1, list(port.connections))
                self.assertEqual(sim.errors.lines, [])

    def test_exact_call_as_before(self):
        with NodeSim(mode='node') as sim:
            port = sim.ports[sim.mh_port]
            _sabm(port, STATION)
            self.assertEqual(len(_links_to(port, STATION)), 1, list(port.connections))

    def test_foreign_call_not_taken(self):
        with NodeSim(mode='node') as sim:
            port = sim.ports[sim.mh_port]
            _sabm(port, 'MD3FOO-1')
            self.assertEqual(list(port.connections), [])

    def test_own_station_with_that_ssid_comes_first(self):
        """ MD2DIG-1 is an own station on another port: the station MD2DIG of port 0 does not take it """
        with NodeSim(mode='node') as sim:
            sim.cfg['port_cfgs'][5] = dict(getNew_port_cfg(), parm_PortNr=5, parm_PortName='SIM5',
                                           parm_PortTyp='KISSTCP', parm_StationCalls=[f'{STATION}-1'])
            port = sim.ports[sim.mh_port]
            _sabm(port, f'{STATION}-1')
            self.assertEqual(list(port.connections), [])
            _sabm(port, f'{STATION}-2')
            self.assertEqual(len(_links_to(port, f'{STATION}-2')), 1, list(port.connections))

    def test_digi_ssid_comes_first(self):
        """ the digi of MD2DIG answers to SSID 1 (digi_ssids): a connect to MD2DIG-1 is no station link """
        with NodeSim(mode='l2', digi_cfg=dict(digi_ssids=[1])) as sim:
            port = sim.ports[sim.mh_port]
            _sabm(port, f'{STATION}-1')
            self.assertEqual(_links_to(port, f'{STATION}-1'), [])
            _sabm(port, f'{STATION}-3')
            self.assertEqual(len(_links_to(port, f'{STATION}-3')), 1, list(port.connections))


if __name__ == '__main__':
    unittest.main()
