"""
PRP-317 (routing hunt, two real instances over AXIP with a fault proxy): after a runtime N+ / N- switch under load
the old L2 link was still ending (its DISC not answered yet) when the link manager connected again. The port then
took the next free SSID (R46 L1: own station call), so the new link ran as MD1NOD-1 > MD2NOD; the neighbour took
that as a user connect to its node, not as its link, and every connect of its own was ended here as a 'second L2
link' - a half-open link for minutes. Now the link waits, without a try, until the old link has left the port (at
most OLD_LINK_WAIT_S), and _connect checks it again. KOORDINATION: a routing link is never set up under another
SSID - a connection the port builds under another call is ended at once (link and L+ test connect).
Invented calls. Spec: doc/protokolle/netrom_popt_deviations.md.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.routing import link_manager as lm
from tests import test_routing_sim as rsim


class _Port:
    def __init__(self):
        self.connections = {}

    @staticmethod
    def device_up():
        return True


def _conn(own, dest):
    return SimpleNamespace(my_call_str=own, to_call_str=dest)


class OldLinkStillEnding(unittest.TestCase):
    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [('MD2NOD', rsim.INP)])
        self.port = _Port()
        self.eng.popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: self.port}))
        self.peer = self.eng.db.find_peer('MD2NOD')
        self.peer.next_connect = 0.0
        self.eng.l3.send_mini_beacon = lambda peer: None

    def connects(self):
        return [a for a, _o in self.eng.links._requests if a == 'connect']

    def test_waits_without_a_try_until_the_old_link_is_gone(self):
        self.port.connections['old'] = _conn('MD1NOD', 'MD2NOD')       # our DISC not answered yet
        for _ in range(5):
            self.eng.links.tick()
        self.assertEqual(self.connects(), [])
        self.assertEqual(self.peer.connect_tries, 0)
        del self.port.connections['old']
        self.eng.links.tick()
        self.assertEqual(len(self.connects()), 1)
        self.assertEqual(self.peer.connect_tries, 1)

    def test_an_incoming_old_link_counts_too(self):
        self.port.connections['old'] = _conn('MD1NOD', 'MD2NOD-0')
        self.eng.links.tick()
        self.assertEqual(self.connects(), [])

    def test_other_ssids_and_the_peers_own_link_do_not_block(self):
        self.port.connections['user'] = _conn('MD1NOD-1', 'MD2NOD')     # a user connect, not the link
        self.port.connections['other'] = _conn('MD1NOD', 'MD3NOD')
        self.eng.links.tick()
        self.assertEqual(len(self.connects()), 1)

    def test_at_most_old_link_wait_then_as_before(self):
        self.port.connections['stuck'] = _conn('MD1NOD', 'MD2NOD')
        with mock.patch.object(lm.time, 'time', return_value=1000.0):
            self.eng.links.tick()
        self.assertEqual(self.connects(), [])
        with mock.patch.object(lm.time, 'time', return_value=1000.0 + lm.OLD_LINK_WAIT_S), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            self.eng.links.tick()
        self.assertEqual(len(self.connects()), 1)
        self.assertTrue([r for r in logs.output if 'did not end' in r], logs.output)

    def test_connect_checks_again(self):
        """ the old link came back between tick() and the core thread: no connect, the try does not count """
        self.eng.links.tick()
        self.assertEqual(len(self.connects()), 1)
        self.eng.links._requests.clear()
        self.port.connections['old'] = _conn('MD1NOD', 'MD2NOD')
        self.eng.popt.connection_manager = mock.Mock()
        self.eng.links._connect(self.peer)
        self.eng.popt.connection_manager.new_outgoing_connection.assert_not_called()
        self.eng._handle(self.eng._q.get_nowait())
        self.assertEqual((self.peer.connect_tries, self.peer.link_state), (0, 'down'))

    def built(self, own):
        """ the connection manager returns a link set up under own (the port's SSID choice) """
        conn = mock.Mock(my_call_str=own, to_call_str='MD2NOD')
        self.eng.popt.connection_manager = mock.Mock()
        self.eng.popt.connection_manager.new_outgoing_connection.return_value = (conn, '')
        return conn

    def test_never_a_link_under_another_ssid(self):
        """ KOORDINATION (PRP-317): the port gave MD1NOD-1 - ended at once, a failed try, never the link """
        conn = self.built('MD1NOD-1')
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.eng.links._connect(self.peer)
        conn.conn_disco.assert_called_once()
        conn.set_l3_link.assert_not_called()
        self.eng._handle(self.eng._q.get_nowait())
        self.assertIsNone(self.peer.conn)
        self.assertEqual(self.peer.link_state, 'down')
        self.assertIn('address in use', self.peer.last_error)
        self.assertTrue([r for r in logs.output if 'instead of MD1NOD' in r], logs.output)

    def test_the_node_call_is_taken(self):
        conn = self.built('MD1NOD')
        self.eng.links._connect(self.peer)
        conn.conn_disco.assert_not_called()
        conn.set_l3_link.assert_called_once()


class LplusTestConnect(unittest.TestCase):
    """ the L+ test connect (our call with the test SSID) gets the same lock """

    def setUp(self):
        self.eng = rsim.make_engine('MD1NOD', 'NODEA', [('MD2NOD', rsim.INP)])
        self.port = _Port()
        self.eng.popt = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: self.port}))
        self.eng.popt.connection_manager = mock.Mock()
        self.peer = self.eng.db.find_peer('MD2NOD')
        self.peer.meas_conn = None
        self.own = 'MD1NOD-%d' % int(self.eng.params.get('test_ssid', 15))

    def status(self):
        return self.eng._q.get_nowait()[-1]

    def test_skips_the_round_while_the_last_test_connect_is_in_the_port(self):
        self.port.connections['old'] = _conn(self.own, 'MD2NOD')
        self.eng.lplus.connect(self.peer)
        self.eng.popt.connection_manager.new_outgoing_connection.assert_not_called()
        self.assertEqual(self.status(), 'setup_failed')

    def test_another_ssid_is_ended(self):
        conn = mock.Mock(my_call_str='MD1NOD-14', to_call_str='MD2NOD')
        self.eng.popt.connection_manager.new_outgoing_connection.return_value = (conn, '')
        with self.assertLogs('PoPT', level='WARNING'):
            self.eng.lplus.connect(self.peer)
        conn.conn_disco.assert_called_once()
        self.assertEqual(self.status(), 'setup_failed')


if __name__ == '__main__':
    unittest.main()
