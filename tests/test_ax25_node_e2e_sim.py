"""
End-to-end tests of the node station D with PoPT's real code (tests/node_e2e_sim.py, PRIO 38 c, R36):
L2 digi, L3 digi, routing digi and node connect, each A -> D -> C over one simulated radio channel.
Real on D: port receive/send path, AX25Conn (station config, CLI, user DB, cleanup), ConnectionManager, POPT_CFG.
Every green case also checks: data both ways byte for byte, clean disconnect from either end, nothing left on D,
no ERROR/CRITICAL log line.
Known findings of the report (DEV-AX25/berichte/BEFUND_L3DIGI_NODECONNECT.md) are expectedFailure with their
number; a fix turns them into an unexpected success, then the decorator goes.
"""
import unittest

from cfg.constant import SERVICE_CH_START
from node_e2e_sim import CALL_A, CALL_C, NodeSim, STATION

DATA_A = bytes((i * 7) % 26 + 65 for i in range(700))
DATA_C = bytes((i * 11) % 26 + 97 for i in range(700))


class _Base(unittest.TestCase):
    def _data_both_ways(self, sim, text_before=b''):
        sim.a.tx_raw += DATA_A
        sim.c.tx_raw += DATA_C
        self.assertTrue(sim.run_until(lambda: len(sim.c.rx_data) >= len(DATA_A)
                                      and len(sim.a.rx_data) >= len(text_before) + len(DATA_C), max_s=600))
        self.assertEqual(bytes(sim.c.rx_data), DATA_A)
        self.assertEqual(bytes(sim.a.rx_data[len(text_before):]), DATA_C)

    def _clean_end(self, sim, from_c=False):
        (sim.c if from_c else sim.a).conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and sim.c.closed and not sim.d_conns()
                                      and not sim.digi_entries(), max_s=300),
                        f'left on D: {[(c.uid, c.l3_state_id) for c in sim.d_conns()]}')
        self.assertEqual(sim.manager.get_all_connections(), {})

    def _no_errors(self, sim):
        self.assertEqual(sim.errors.lines, [])


class TestDigiL2(_Base):
    def test_repeats_only(self):
        with NodeSim(mode='l2') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertEqual((sim.d_conns(), sim.digi_entries()), ([], 0))
            self._data_both_ways(sim)
            self._clean_end(sim)
            self._no_errors(sim)


class TestDigiL3(_Base):
    def _run(self, from_c=False, transparent=True, **kw):
        with NodeSim(mode='l3', **kw) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.digi_entries(), 1)
            channels = sim.channels()
            self.assertEqual(len(set(channels)), 2)
            self.assertGreaterEqual(min(channels), SERVICE_CH_START)          # service channels (R35)
            sim.run_for(10)
            text = bytes(sim.a.rx_data)
            if transparent:
                self.assertEqual(text, b'')                                   # no text of D for the caller
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim, from_c=from_c)
            self._no_errors(sim)
            return sim

    def test_station_call(self):
        sim = self._run()
        self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))

    def test_disconnect_from_target(self):
        self._run(from_c=True)

    def test_ssid_of_the_digi_call_picks_the_port(self):
        """ digi_cfg under MD2DIG, path via MD2DIG-1: rule 'ssid' sends on port 1 """
        sim = self._run(ports=(1,), digi_ssid=1, transparent=False)
        self.assertEqual(sim.c_seen_path, (CALL_A, [f'{STATION}-1']))

    @unittest.expectedFailure
    def test_ssid_of_the_digi_call_transparent(self):
        """ Befund D1: accept_connection asks get_digi_is_enabled('MD2DIG-1'), digi_cfg is under 'MD2DIG': the
            link is not taken as a digi link and the caller gets '*** Connected to MD3CCC' in his stream """
        self._run(ports=(1,), digi_ssid=1)

    def test_digi_call_without_station_config(self):
        """ (b) R35: links of the digi use the port's parameters """
        self._run(station=False)


class TestNodeConnect(_Base):
    """ A connects to D's NODE station and types 'C MD3CCC [port]' (cli/cli_main/cliMain.py, real CLI) """

    def _setup(self, sim, cmd):
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(5)
        sim.a.tx_raw += cmd
        self.assertTrue(sim.run_until(sim.c_up, max_s=120))
        self.assertTrue(sim.run_until(lambda: b'*** Connected to MD3CCC\r' in bytes(sim.a.rx_data), max_s=30))
        return bytes(sim.a.rx_data)

    def test_connect_with_port(self):
        with NodeSim(mode='node') as sim:
            text = self._setup(sim, b'C MD3CCC 0\r')
            # the user's own call goes on, D in the path with H bit (TNN: the same, via MYCALL*)
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertGreaterEqual(min(sim.channels()), SERVICE_CH_START)
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim)
            self._no_errors(sim)

    def test_connect_heard_station_without_port(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            text = self._setup(sim, b'C MD3CCC\r')
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim)
            self._no_errors(sim)

    def test_onward_port_id_is_the_ssid_of_the_node_call(self):
        """ Befund N2: PoPT puts <station>-<port id> in the path (TNN: the node call as it is) """
        with NodeSim(mode='node', ports=(1,), heard={CALL_C: 1}) as sim:
            self._setup(sim, b'C MD3CCC\r')
            self.assertEqual(sim.c_seen_path, (CALL_A, [f'{STATION}-1']))

    def test_target_ends_user_back_at_the_node(self):
        with NodeSim(mode='node', heard={CALL_C: 0}) as sim:
            text = self._setup(sim, b'C MD3CCC\r')
            self._data_both_ways(sim, text_before=text)
            sim.c.conn_disco()
            self.assertTrue(sim.run_until(lambda: b'*** Reconnected to MD2DIG' in bytes(sim.a.rx_data), max_s=60))
            self.assertTrue(sim.a_up())
            self.assertEqual(len(sim.d_conns()), 1)
            self._clean_end_user_only(sim)
            self._no_errors(sim)

    def _clean_end_user_only(self, sim):
        sim.a.conn_disco()
        self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=120))

    def test_unknown_target_without_port(self):
        """ Befund N1: refused with 'Invalid Port' (TNN: 'unknown', the user may give a port) """
        with NodeSim(mode='node') as sim:
            self.assertTrue(sim.run_until(sim.a_up, max_s=60))
            sim.run_for(5)
            sim.a.tx_raw += b'C MD3CCC\r'
            self.assertTrue(sim.run_until(lambda: b'Link Busy' in bytes(sim.a.rx_data), max_s=30))
            self.assertIn(b'Invalid Port', bytes(sim.a.rx_data))
            self.assertIsNone(sim.c)
            self._no_errors(sim)


class TestRoutingDigi(_Base):
    """ the node call of the routing engine (DEV-NetRom) in A's path, target on a route """

    def test_link_comes_up(self):
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self.assertEqual(sim.c_seen_path, (CALL_A, [STATION]))
            self.assertEqual(sim.digi_entries(), 1)

    def _route_data(self, from_c=False):
        """ Befund R1 (R36): both sides of a routing digi without route digis have mirrored uids on one port;
            frames from C went to the caller's link (_rx_routing_digi: reverse_uid(uid) in connections) - the
            link stood still after the first I frame """
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.run_for(10)
            text = bytes(sim.a.rx_data)         # R2: '*** Connected to' (until R37)
            self._data_both_ways(sim, text_before=text)
            self._clean_end(sim, from_c=from_c)
            self._no_errors(sim)

    def test_data_both_ways(self):
        self._route_data()

    def test_data_both_ways_end_from_target(self):
        self._route_data(from_c=True)

    @unittest.expectedFailure
    def test_transparent_for_the_caller(self):
        """ Befund R2: D writes '*** Connected to MD3CCC' into the caller's stream (TNN: not on a via connect) """
        with NodeSim(mode='route', node_call=STATION) as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            sim.run_for(10)
            self.assertEqual(bytes(sim.a.rx_data), b'')

    @unittest.expectedFailure
    def test_node_call_without_station_config(self):
        """ Befund R3: node call is no PoPT station: 'No Station Config for <target>' on every SABM """
        with NodeSim(mode='route') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60))
            self._no_errors(sim)


if __name__ == '__main__':
    unittest.main()
