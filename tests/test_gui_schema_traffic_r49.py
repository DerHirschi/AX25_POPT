import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R49 (KOORDINATION>GUI-144, user report): in the system schema the inner lines, MCAST and SECURITY showed no
traffic - P1 AXIP ended lit at SECURITY, nothing after it was. Line activity now comes from the paths of the
connections with traffic (as the path mode), apart from the box state. Tk-free, test calls MD<n>xxx only."""
import unittest

from gui.schema import model as m

T0 = 1000.0


def inputs(ts, p1_bytes=0, conn_bytes=0, mcast_pkts=0, router_links_up=2, alert=False, sec_state=None,
           mcast_alert=False):
    data = {
        'ts': ts,
        'host': {'call': 'MD1HST', 'running': True},
        'ports': [{'id': 0, 'typ': 'KISSSER', 'name': 'radio', 'running': True, 'rx_bytes': 0, 'tx_bytes': 0},
                  {'id': 1, 'typ': 'AXIP', 'name': 'axip', 'running': True, 'rx_bytes': p1_bytes, 'tx_bytes': 0}],
        'conns': [{'uid': 'c1', 'kind': 'ax25', 'port': 1, 'dst': 'MD2NOD', 'link': True,
                   'rx_bytes': conn_bytes, 'tx_bytes': 0}],
        'router': {'enabled': True, 'links_up': router_links_up, 'links': 2, 'nodes': 3, 'circuits': 0},
        'security': [{'service': 'axip', 'port_id': 1, 'level': 'full', 'alarm': 'alert' if alert else 'calm',
                      'sentence': 'x'},
                     {'service': 'mcast', 'port_id': None, 'level': 'half', 'alarm': 'alert' if mcast_alert else 'calm',
                      'sentence': 'y'}],
        'mcast': {'active': True, 'members': 2, 'channels': {0: 2}, 'rx_pkts': mcast_pkts, 'tx_pkts': 0},
        'local': {'stations': 0, 'open': 0}, 'digi': {}, 'bbs': {'active': 0, 'queued': 0},
        'aprs': None, 'web': None, 'converse': None, 'rx_echo': None,
    }
    if sec_state is not None:
        data['security_state'] = sec_state
    return data


def two(**traffic):
    """ a view after one with no traffic, 2 s later; traffic: the counters in the second one """
    first = m.build_view(inputs(T0))
    return m.build_view(inputs(T0 + 2, **traffic), first)


class TestTraffic(unittest.TestCase):
    def test_p1_traffic_lights_path_to_router(self):
        v = two(p1_bytes=4000, conn_bytes=4000)
        for a, b in (('port:1', 'security'), ('security', 'host'), ('router', 'host')):
            self.assertEqual(v.edge(a, b).state, m.ACTIVE, (a, b))
            self.assertGreaterEqual(v.edge(a, b).width, 2, (a, b))
        self.assertEqual(v.edge('router', 'host').rate, 2000.0)
        self.assertEqual(v.edge('router', 'host').width, 3)          # thickness by amount, as outside
        self.assertEqual(v.nodes['security'].state, m.ACTIVE)        # traffic passes through it
        self.assertEqual(v.edge('host', 'bbs').state, m.OK)          # not on the path

    def test_port_traffic_without_connection_reaches_host(self):
        v = two(p1_bytes=400)
        self.assertEqual(v.edge('security', 'host').state, m.ACTIVE)
        self.assertEqual(v.edge('router', 'host').state, m.OK)

    def test_mcast_traffic(self):
        v = two(mcast_pkts=10)
        self.assertEqual(v.nodes['mcast'].state, m.ACTIVE)
        self.assertEqual(v.edge('mcast', 'security').state, m.ACTIVE)
        self.assertEqual(v.nodes['security'].state, m.ACTIVE)
        self.assertEqual(v.edge('security', 'host').state, m.ACTIVE)

    def test_no_traffic_all_ok(self):
        v = two()
        self.assertEqual(v.nodes['mcast'].state, m.OK)
        self.assertEqual(v.nodes['security'].state, m.OK)
        for a, b in (('port:1', 'security'), ('security', 'host'), ('router', 'host'), ('mcast', 'security')):
            self.assertEqual(v.edge(a, b).state, m.OK, (a, b))
            self.assertEqual(v.edge(a, b).width, 1, (a, b))
        # the same counters again: still no traffic
        self.assertEqual(m.build_view(inputs(T0 + 4), v).edge('security', 'host').state, m.OK)

    def test_warn_router_with_traffic(self):
        v = two(p1_bytes=4000, conn_bytes=4000, router_links_up=1)
        self.assertEqual(v.nodes['router'].state, m.WARN)            # the box keeps its warning
        self.assertEqual(v.edge('router', 'host').state, m.ACTIVE)   # the line shows the traffic
        idle = two(router_links_up=1)
        self.assertEqual(idle.edge('router', 'host').state, m.WARN)   # no traffic: as before

    def test_alarm_keeps_precedence(self):
        v = two(p1_bytes=4000, conn_bytes=4000, alert=True)
        self.assertEqual(v.edge('port:1', 'security').state, m.WARN)
        self.assertEqual(v.nodes['security'].state, m.WARN)
        v = two(p1_bytes=4000, sec_state=('Schutz aus.', 'off'))
        self.assertEqual(v.nodes['security'].state, m.OFF)
        self.assertEqual(v.edge('security', 'host').state, m.OFF)

    def test_mcast_alarm_stays_on_its_line(self):
        for pkts in (0, 10):
            v = two(mcast_pkts=pkts, mcast_alert=True)
            self.assertEqual(v.edge('mcast', 'security').state, m.WARN, pkts)

    def test_busy_security_alone_does_not_light_its_line(self):
        v = two(sec_state=('Schutz aktiv.', 'busy'))
        self.assertEqual(v.nodes['security'].state, m.ACTIVE)
        self.assertEqual(v.edge('security', 'host').state, m.OK)

    def test_counter_restart_is_no_traffic(self):
        first = m.build_view(inputs(T0, conn_bytes=9000, mcast_pkts=50))
        v = m.build_view(inputs(T0 + 2, conn_bytes=10, mcast_pkts=1), first)
        self.assertEqual(v.edge('router', 'host').state, m.OK)
        self.assertEqual(v.nodes['mcast'].state, m.OK)


if __name__ == '__main__':
    unittest.main()
