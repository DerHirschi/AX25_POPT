import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R34 user report: system schema, box CLI / NODE stayed active with 'User 2' while there were only two outgoing
link setups (routing) on port 1 and one BBS forward on port 0, no user at the node. Now only real sessions at the
CLI / node count, and the box is active only together with its line host-cli. Rows as cli_user_collect.conn_row()
gives them (calls and ports invented)."""
import unittest
from types import SimpleNamespace

from gui.schema import model as m
from gui.schema import sources as src

PORTS = [{'id': 0, 'typ': 'KISSTCP', 'name': 'P0'}, {'id': 1, 'typ': 'KISSTCP', 'name': 'P1'}]

LINK_OUT_1 = {'kind': 'l2', 'up': 'MD1TES', 'target': 'TEST01', 'port': 1, 'state': 'out', 'calls': ['TEST01'],
              'uid': 'A1', 'path': ['port:1', 'host']}
LINK_OUT_2 = {'kind': 'l2', 'up': 'MD1TES', 'target': 'TEST02', 'port': 1, 'state': 'out', 'calls': ['TEST02'],
              'uid': 'A2', 'path': ['port:1', 'host']}
FORWARD = {'kind': 'l2', 'up': 'MD1TES', 'target': 'MD2XYZ', 'port': 0, 'state': 'out', 'calls': ['MD2XYZ'],
           'bbs': True, 'uid': 'F1', 'path': ['port:0', 'host']}
USER = {'kind': 'l2', 'up': 'MD3ABC', 'target': 'Node', 'port': 0, 'state': 'con', 'uid': 'U1', 'path': ['port:0']}
NEIGHBOUR_IN = {'kind': 'l2', 'up': 'TEST03', 'target': 'Node', 'port': 1, 'state': 'con', 'uid': 'N1',
                'path': ['port:1']}
TERMINAL = {'kind': 'l2', 'up': 'MD4DEF', 'target': 'Term', 'port': 0, 'state': 'con', 'uid': 'T1',
            'path': ['port:0', 'host']}
L4_USER = {'kind': 'l4', 'up': 'MD5GHI', 'target': 'Node', 'port': None, 'state': 'con', 'uid': 'NR-1',
           'path': ['netrom']}

PEERS = {('TEST01', 1), ('TEST02', 1), ('TEST03', 1)}


def view(rows, peers=PEERS):
    inp = {'ports': PORTS, 'host': {'running': True}, 'conns': [src.conn_input(r, peers) for r in rows]}
    return m.build_view(inp)


class TestReportedCase(unittest.TestCase):

    def test_link_setups_and_forward_are_no_users(self):
        v = view([LINK_OUT_1, LINK_OUT_2, FORWARD])
        cli = v.nodes['cli']
        self.assertEqual(cli.lines, ['sy_users 0'])
        self.assertEqual(cli.state, m.OK)
        self.assertNotEqual(v.edge('host', 'cli').state, m.ACTIVE)
        paths = {c.uid: c.path for c in v.conns}
        self.assertEqual(paths['A1'], ['port:1', 'host', 'router'])
        self.assertEqual(paths['F1'], ['port:0', 'host', 'bbs'])
        self.assertEqual(v.header['conns'], 3)                  # still listed on the right

    def test_without_routing_snapshot_still_no_users(self):
        """ before the first routing snapshot: outgoing connections end at the host, not at the CLI """
        v = view([LINK_OUT_1, LINK_OUT_2, FORWARD], peers=set())
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 0'])
        self.assertEqual({c.uid: c.path for c in v.conns}['A1'], ['port:1', 'host'])


class TestRealUsers(unittest.TestCase):

    def test_user_counts_and_line_is_active(self):
        v = view([USER, LINK_OUT_1, FORWARD])
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 1'])
        self.assertEqual(v.nodes['cli'].state, m.ACTIVE)
        self.assertEqual(v.edge('host', 'cli').state, m.ACTIVE)

    def test_neighbour_link_in_and_sysop_terminal_no_users(self):
        v = view([NEIGHBOUR_IN, TERMINAL])
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 0'])
        paths = {c.uid: c.path for c in v.conns}
        self.assertEqual(paths['N1'], ['port:1', 'host', 'router'])
        self.assertEqual(paths['T1'], ['port:0', 'host'])

    def test_netrom_circuit_to_the_node_is_a_user(self):
        v = view([L4_USER])
        self.assertEqual({c.uid: c.path for c in v.conns}['NR-1'], ['router', 'host', 'cli'])
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 1'])

    def test_fallback_path_without_tokens(self):
        rows = [dict(r) for r in (LINK_OUT_1, TERMINAL, USER)]
        for r in rows:
            r.pop('path')
        v = view(rows)
        paths = {c.uid: c.path for c in v.conns}
        self.assertEqual(paths['A1'], ['port:1', 'host', 'router'])
        self.assertEqual(paths['T1'], ['port:0', 'host'])
        self.assertEqual(paths['U1'], ['port:0', 'host', 'cli'])
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 1'])


class TestRoutingPeers(unittest.TestCase):

    def test_from_snapshot(self):
        engine = SimpleNamespace(latest_snapshot=lambda: {'peers': [{'call': 'test01', 'port_id': 1},
                                                                    {'call': '', 'port_id': 2}]})
        self.assertEqual(src.routing_peers(engine), {('TEST01', 1)})
        self.assertEqual(src.routing_peers(None), set())
        self.assertEqual(src.routing_peers(SimpleNamespace(latest_snapshot=lambda: None)), set())

    def test_forward_to_a_neighbour_stays_bbs(self):
        fwd = dict(FORWARD, target='TEST01', port=1, calls=['TEST01'], path=['port:1', 'host'])
        row = src.conn_input(fwd, PEERS)
        self.assertFalse(row['routing_link'])
        self.assertEqual(row['path'], ['port:1', 'host', 'bbs'])


if __name__ == '__main__':
    unittest.main()
