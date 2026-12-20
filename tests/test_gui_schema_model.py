import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""SY1 (GUI-35/37): Tk-free model of the system schema - boxes, lines, states, rates, security circles,
paths of connections, and "no data" instead of guessing when a source is missing."""
import unittest

from gui.schema import model as m
from gui.schema.demo import demo_inputs


def view_at(step, prev=None, **changes):
    inputs = demo_inputs(1000.0 + 2 * step, step)
    inputs.update(changes)
    return m.build_view(inputs, prev)


class TestBoxesAndLines(unittest.TestCase):
    def test_sides_and_fixed_slots(self):
        v = view_at(1)
        self.assertEqual(v.nodes['port:0'].side, 'radio')
        self.assertEqual(v.nodes['port:3'].side, 'ip')
        self.assertEqual(v.nodes['host'].slot, m.STAGES['host'])
        self.assertEqual(v.nodes['port:0'].slot, (0, 0))
        self.assertEqual(v.nodes['port:3'].slot, (4, 0))
        # a box keeps its place when other data change
        self.assertEqual(view_at(5).nodes['port:4'].slot, v.nodes['port:4'].slot)

    def test_lines(self):
        v = view_at(1)
        self.assertEqual(v.edge('port:0', 'host').proto, 'AX.25')
        self.assertEqual(v.edge('port:3', 'security').proto, 'UDP')
        self.assertEqual(v.edge('port:4', 'security').proto, 'TCP')
        self.assertIsNotNone(v.edge('port:0', 'digi'))          # digi active on port 0
        self.assertIsNone(v.edge('port:1', 'digi'))
        self.assertIsNotNone(v.edge('mcast', 'security'))
        self.assertIsNotNone(v.edge('aprsis', 'aprs'))

    def test_states(self):
        v = view_at(1)
        self.assertEqual(v.nodes['port:2'].state, m.OFF)          # not running
        self.assertEqual(v.edge('port:2', 'host').state, m.OFF)
        self.assertEqual(v.nodes['router'].state, m.WARN)          # 3 of 4 links up
        self.assertEqual(v.nodes['aprsis'].state, m.ACTIVE)
        self.assertEqual(m.STATE_MARK[m.WARN], '⚠')               # readable without colour

    def test_many_ports_are_folded(self):
        ports = [{'id': i, 'typ': 'KISSSER', 'name': f'P{i}', 'running': True} for i in range(9)]
        v = view_at(1, ports=ports)
        self.assertIn('more:radio', v.nodes)
        self.assertEqual(v.nodes['more:radio'].title, '+4')
        self.assertEqual(sum(1 for n in v.nodes.values() if n.kind == 'port' and n.side == 'radio'), 5)


class TestIGate(unittest.TestCase):
    def test_directions(self):
        v = view_at(1)                                            # demo: RF->IS open, IS->RF closed
        self.assertEqual(v.edge('aprsis', 'aprs').arrow, 'first')
        self.assertEqual(v.nodes['aprs'].lines[2:4], ['RF→IS sy_on', 'IS→RF sy_off'])          # GUI-59: in APRS
        self.assertEqual(v.nodes['aprsis'].lines, ['I-Gate sy_igate_up', 'RX 3/min', 'TX 1/min'])
        for rf, inet, arrow in ((True, True, 'both'), (False, True, 'last'), (False, False, 'none')):
            a = {'igate': 'up', 'rf_to_is': rf, 'is_to_rf': inet}
            self.assertEqual(m.igate_arrow(a), arrow)
        self.assertEqual(m.igate_arrow({'igate': 'connecting', 'rf_to_is': True}), 'none')
        self.assertEqual(m.igate_arrow(None), 'none')

    def test_locked_direction(self):
        v = view_at(1, aprs={'igate': 'up', 'rf_to_is': True, 'is_to_rf': False, 'is_to_rf_locked': True})
        self.assertEqual(v.nodes['aprs'].lines[2:4], ['RF→IS sy_on', 'IS→RF sy_locked'])
        self.assertEqual(v.edge('aprsis', 'aprs').arrow, 'first')

    def test_unknown_direction_is_question(self):
        v = view_at(1, aprs={'igate': 'up'})
        self.assertEqual(v.nodes['aprs'].lines[2:4], ['RF→IS ?', 'IS→RF ?'])
        self.assertEqual(v.nodes['aprsis'].lines, ['I-Gate sy_igate_up'])                  # no traffic: no line
        self.assertEqual(v.edge('aprsis', 'aprs').arrow, 'none')

    def test_arrow_change_redraws(self):
        a = view_at(1)
        b = view_at(1, aprs=dict(demo_inputs(0, 1)['aprs'], is_to_rf=True))
        self.assertNotEqual(a.signature(), b.signature())


class TestSecurityLines(unittest.TestCase):
    """GUI-48: which port gets a line over the security box comes from line_states (register_service)."""
    PORTS = [{'id': 1, 'typ': 'TNC-EMU-TCP-SRV', 'name': 'emu', 'running': True},
             {'id': 2, 'typ': 'KISSTCP', 'name': 'kiss', 'running': True},
             {'id': 3, 'typ': 'AXIP', 'name': 'axip', 'running': True},
             {'id': 4, 'typ': 'KISSSER', 'name': 'ser', 'running': True}]
    SEC = [{'service': 'tnc_emu', 'port_id': 1, 'proto': 'tcp', 'level': 'full', 'alarm': 'calm', 'sentence': 'e'},
           {'service': 'axip', 'port_id': 3, 'proto': 'tcp', 'level': 'half', 'alarm': 'calm', 'sentence': 'a'},
           {'service': 'ax25', 'port_id': -1, 'level': 'half', 'alarm': 'calm', 'sentence': 'r'}]

    def test_tnc_emu_server_goes_over_security(self):
        v = view_at(1, ports=self.PORTS, security=self.SEC)
        self.assertEqual(v.edge('port:1', 'host').proto, 'AX.25')            # the AX.25 line stays
        e = v.edge('port:1', 'security')
        self.assertEqual((e.proto, e.sec_service, e.sec_level), ('TCP', 'tnc_emu', 'full'))

    def test_proto_from_register_service(self):
        v = view_at(1, ports=self.PORTS, security=self.SEC)
        self.assertEqual(v.edge('port:3', 'security').proto, 'TCP')         # not the 'UDP except telnet' guess

    def test_outgoing_client_has_no_security_line(self):
        v = view_at(1, ports=self.PORTS, security=self.SEC)
        self.assertIsNone(v.edge('port:2', 'security'))
        self.assertIn('sy_outgoing', v.nodes['port:2'].lines)
        self.assertIsNone(v.edge('port:4', 'security'))                      # serial radio port
        self.assertEqual(v.edge('port:4', 'host').sec_level, 'half')        # its circle: service ax25

    def test_without_line_states_by_port_type(self):
        v = view_at(1, ports=self.PORTS, security=None)
        e = v.edge('port:1', 'security')
        self.assertEqual((e.proto, e.sec_level), ('TCP', None))              # '?' circle, no guess
        self.assertEqual(v.edge('port:3', 'security').proto, 'UDP')
        self.assertIsNone(v.edge('port:2', 'security'))

    def test_detail_says_whether_the_port_is_registered(self):
        """GUI-59: the click on a port box tells why it has (no) line over security."""
        v = view_at(1, ports=self.PORTS, security=self.SEC)
        self.assertIn('sy_sec_reg', v.nodes['port:1'].notes)          # TNC-EMU server registered
        self.assertIn('sy_sec_outgoing', v.nodes['port:2'].notes)     # KISSTCP client
        self.assertIn('sy_sec_unreg', v.nodes['port:4'].notes)        # serial: radio, no registration
        unreg = view_at(1, ports=self.PORTS, security=self.SEC[1:])   # TNC-EMU did not register (device down)
        e = unreg.edge('port:1', 'security')                          # its line stays, 'not watched'
        self.assertEqual((e.proto, e.sec_text), ('TCP', 'sy_not_watched'))
        self.assertIn('sy_sec_unreg_ip', unreg.nodes['port:1'].notes)
        nodata = view_at(1, ports=self.PORTS, security=None)
        self.assertIn('Security: sy_no_data', nodata.nodes['port:1'].notes)

    def test_entry_of_another_port_is_not_taken(self):
        sec = [dict(self.SEC[0], port_id=9)]
        v = view_at(1, ports=self.PORTS, security=sec)
        self.assertEqual(v.edge('port:1', 'security').sec_text, 'sy_not_watched')   # server: line, not watched
        self.assertEqual(v.edge('port:3', 'security').sec_text, 'sy_not_watched')


class TestRates(unittest.TestCase):
    def test_rates_from_counters(self):
        v1 = view_at(1)
        self.assertIsNone(v1.header['rate_rx'])                    # first tick: no rate yet
        v2 = view_at(2, prev=v1)
        rx, tx = v2.rates['port:3']
        self.assertAlmostEqual(rx, 600.0)
        self.assertAlmostEqual(tx, 900.0)
        self.assertEqual(v2.edge('port:3', 'security').width, 3)  # >= 1 kB/s: thick
        self.assertEqual(v2.edge('port:2', 'host').width, 1)      # idle

    def test_counter_restart_gives_no_rate(self):
        v1 = view_at(5)
        v2 = view_at(1, prev=v1)                                   # counters smaller: port restarted
        self.assertNotIn('port:3', v2.rates)


class TestNoData(unittest.TestCase):
    def test_missing_sources_show_no_data(self):
        v = view_at(1, router=None, bbs=None, mcast=None, aprs=None, conns=None)
        for nid in ('router', 'bbs', 'mcast', 'aprsis', 'aprs', 'cli'):
            self.assertEqual(v.nodes[nid].state, m.NODATA, nid)
            self.assertEqual(v.nodes[nid].lines, ['sy_no_data'], nid)
        self.assertIsNone(v.header['conns'])
        self.assertEqual(v.sources['router'], 'none')

    def test_no_ports(self):
        v = view_at(1, ports=None)
        self.assertEqual(v.nodes['none:radio'].state, m.NODATA)
        v = view_at(1, ports=[])                                  # known: none set up
        self.assertEqual((v.nodes['none:radio'].state, v.nodes['none:radio'].lines), (m.OFF, ['sy_no_ports']))
        self.assertNotIn('none:ip', v.nodes)

    def test_security_missing_means_question_not_guess(self):
        v = view_at(1, security=None)
        e = v.edge('port:3', 'security')
        self.assertIsNone(e.sec_level)
        self.assertEqual(e.sec_text, 'sy_no_data')
        self.assertEqual(v.nodes['security'].state, m.NODATA)


class TestSecurity(unittest.TestCase):
    def test_circles_from_line_states(self):
        v = view_at(1)
        self.assertEqual(v.edge('port:3', 'security').sec_level, 'full')
        self.assertEqual(v.edge('port:3', 'security').sec_alarm, 'busy')
        self.assertEqual(v.edge('port:0', 'host').sec_level, 'half')       # radio: service 'ax25'
        self.assertEqual(v.edge('mcast', 'security').sec_level, 'half')
        tel = v.edge('port:4', 'security')
        self.assertEqual(tel.sec_alarm, 'alert')
        self.assertEqual(tel.state, m.WARN)                                # alert marks the line
        self.assertEqual(v.nodes['security'].state, m.WARN)

    def test_unknown_service_is_not_watched(self):
        v = view_at(1, security=[])
        e = v.edge('port:3', 'security')
        self.assertEqual((e.sec_level, e.sec_text), ('empty', 'sy_not_watched'))


class TestPaths(unittest.TestCase):
    def setUp(self):
        self.v = view_at(1)
        self.paths = {c.uid: c.path for c in self.v.conns}

    def test_paths(self):
        p = self.paths
        self.assertEqual(p['C1'], ['port:0', 'host', 'router'])            # link via router
        self.assertEqual(p['C2'], ['port:1', 'host', 'cli'])               # direct AX.25
        self.assertEqual(p['C3'], ['port:3', 'security', 'host', 'bbs'])   # AXIP, BBS forward
        self.assertEqual(p['T1'], ['port:4', 'security', 'host', 'cli'])   # telnet
        self.assertEqual(p['D1'], ['port:0', 'digi', 'port:0'])            # digipeated
        self.assertEqual(p['NR-1'], ['router', 'host', 'cli'])             # NET/ROM L4
        self.assertEqual(p['LL1'], ['host', 'local'])                      # local interlink

    def test_path_given_by_collector_wins(self):
        row = {'kind': 'l2', 'uid': 'X', 'dst': 'TEST03', 'port': 1, 'path': ['port:1', 'host', 'bbs', 'nowhere']}
        v = view_at(1, conns=[row])
        self.assertEqual(v.conns[0].path, ['port:1', 'host', 'bbs'])       # unknown ids dropped

    def test_path_edges_and_warnings(self):
        tel = next(c for c in self.v.conns if c.uid == 'T1')
        edges = self.v.path_edges(tel.path)
        self.assertEqual([e.key for e in edges], [('port:4', 'security'), ('security', 'host'), ('host', 'cli')])
        self.assertEqual(tel.warnings, ['Telnet Port 4: schützt, 1 Sperre'])
        self.assertEqual(next(c for c in self.v.conns if c.uid == 'C2').warnings, [])


class TestHeaderAndSignature(unittest.TestCase):
    def test_header(self):
        v2 = view_at(2, prev=view_at(1))
        self.assertEqual(v2.header['conns'], 7)
        self.assertGreater(v2.header['rate_tx'], 0)
        self.assertGreaterEqual(v2.header['warnings'], 2)          # router + security

    def test_signature_ignores_numbers(self):
        a = view_at(3, prev=view_at(2))
        b = view_at(3, prev=view_at(2), host={'call': 'MD1TES', 'running': True, 'uptime': 5})
        self.assertEqual(a.signature(), b.signature())
        c = view_at(3, prev=view_at(2), router=None)
        self.assertNotEqual(a.signature(), c.signature())

    def test_fmt_rate(self):
        nb = m.NBSP
        self.assertEqual(m.fmt_rate(None), '–')
        self.assertEqual(m.fmt_rate(120), f'120{nb}B/s')
        self.assertEqual(m.fmt_rate(1234), f'1.2{nb}kB/s')              # EN default
        self.assertEqual(m.fmt_rate(1234, ','), f'1,2{nb}kB/s')
        self.assertEqual(m.fmt_bytes(18400, ','), f'18,4{nb}kB')
        self.assertEqual(m.fmt_bytes(None), '–')
        self.assertEqual(m.decimal_sep(lambda k: k), '.')               # no table entry: '.'
        self.assertEqual(m.decimal_sep({'sy_decimal': ','}.get), ',')

    def test_bad_source_values_do_not_raise(self):
        v = view_at(1, router={'enabled': True, 'links_up': None, 'links': 'x', 'nodes': 1, 'circuits': 0},
                    digi={'active': None, 'routes': []})
        self.assertIn('0/0', v.nodes['router'].lines[0])
        self.assertEqual(v.nodes['digi'].state, m.OK)
        ports = [{'id': 'A', 'typ': 'AXIP', 'name': 'x', 'running': True}]
        sec = [{'service': 'axip', 'port_id': 'A', 'level': 'full', 'alarm': 'calm', 'sentence': 's'}]
        v = view_at(1, ports=ports, security=sec)                       # non-integer port id
        self.assertEqual(v.edge('port:A', 'security').sec_level, 'full')


if __name__ == '__main__':
    unittest.main()


class TestRxEcho(unittest.TestCase):
    """PRIO 31: RX-Echo block like the digi - switch, rules as lines from source to target port."""
    RULES = [(0, 1, ()), (1, 0, ('MD2XYZ',)), (0, 2, ('TEST01', 'MD1TES'))]

    def view(self, d):
        return view_at(1, rx_echo=d)

    def test_box_and_lines(self):
        v = self.view({'on': True, 'rules': self.RULES})
        node = v.nodes['rx_echo']
        self.assertEqual(node.slot, (1, 1))
        self.assertEqual(node.state, m.OK)
        self.assertEqual(node.lines, ['sy_on', 'sy_rules 3', 'P0→P1', 'P1→P0'])
        self.assertEqual(node.notes, ['P0 → P1: sy_all', 'P1 → P0: MD2XYZ', 'P0 → P2: TEST01, MD1TES'])
        arrows = {e.a: e.arrow for e in v.edges if e.b == 'rx_echo'}
        self.assertEqual(arrows, {'port:0': 'both', 'port:1': 'both', 'port:2': 'first'})    # 2 only receives

    def test_source_only_points_to_the_box(self):
        v = self.view({'on': True, 'rules': [(1, 2, ())]})
        self.assertEqual({e.a: e.arrow for e in v.edges if e.b == 'rx_echo'}, {'port:1': 'last', 'port:2': 'first'})

    def test_off_and_no_data(self):
        v = self.view({'on': False, 'rules': self.RULES})
        self.assertEqual(v.nodes['rx_echo'].state, m.OFF)
        self.assertTrue(all(e.state == m.OFF for e in v.edges if e.b == 'rx_echo'))        # dashed, no arrows
        v = self.view(None)
        self.assertEqual(v.nodes['rx_echo'].state, m.NODATA)
        self.assertEqual(v.sources['rx_echo'], 'none')
        self.assertFalse([e for e in v.edges if e.b == 'rx_echo'])

    def test_unknown_or_folded_port_has_no_line(self):
        nodes = {'port:0': m.SchemaNode('port:0', 'port', 'P0', (0, 0), 'radio'),
                 'port:3': m.SchemaNode('port:3', 'port', 'AXIP', (4, 0), 'ip')}
        edges = m.rx_echo_edges({'rules': [(0, 9, ()), (3, 0, ())]}, nodes)        # 9 folded, 3 on the IP side
        self.assertEqual([(e.a, e.arrow) for e in edges], [('port:0', 'both')])
