""" core/ui_port/schema_port.py: schema.circuits, schema.converse, schema.mcast - the data of the detail windows of
the system schema (GUI-2-68), plain, only the shown fields (no address, no host of a member, no TCP port). """
import unittest
from types import SimpleNamespace as NS

import core.ui_port.schema_port as sp
from core.ui_port import QUERIES
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

ROUTING = {'status': {'node_call': 'MD2NOD'}, 'peers': [{'call': 'MD3NOD', 'addr': ('192.0.2.7', 10093)}],
           'nodes': [{'call': 'MD4NOD', 'best_peer': 'MD3NOD'}],
           'circuits': [{'index': 1, 'my_id': 2, 'state': 'connected', 'l3node': 'MD3NOD', 'outgoing': True}],
           'ip': {'secret': 1}, 'parts': {'status', 'peers', 'nodes', 'circuits'}}


class FakeEngine:
    def __init__(self, snap=None):
        self.snap, self.wanted = snap, ()

    def want_snapshot(self, *parts):
        self.wanted = parts

    def latest_snapshot(self):
        return self.snap


class FakeConverse:
    def host_status(self):
        return {'hostname': 'md2nod', 'bind': '192.0.2.5'}

    def link_rows(self):
        return [{'name': 'md3nod', 'state': 'up', 'call': 'MD3NOD', 'mode': 'tcp', 'port_id': 1,
                 'address': '192.0.2.9', 'tcp_port': 10093, 'host': '192.0.2.9'}]

    def snapshot(self):
        return {'links': [{'peer': 'md3nod', 'host': 'md3nod', 'rev': '1.6', 'users': 2, 'outgoing': True,
                           'addr': '192.0.2.9'}],
                'dests': [{'name': 'md4nod', 'via': 'md3nod', 'rtt': 3}],
                'users': [{'call': 'MD5XYZ', 'channel': 5, 'channels': [5], 'host': 'md2nod', 'nick': 'x'}],
                'remote_users': [{'host': 'md3nod', 'channels': [5], 'call': 'MD6XYZ'}]}


class FakeMcast:
    def mcast_snapshot(self):
        return {'active': True, 'members': 1, 'rx_pkts': 4, 'axip_list': ['192.0.2.8']}

    def mcast_channel_rows(self):
        return [{'ch_id': 0, 'name': 'CH0', 'members': 1, 'active': True}]

    def mcast_member_rows(self):
        return [{'call': 'MD1AAA', 'ch_id': 0, 'active': True, 'host': 'host-1a2b3c', 'addr': ('192.0.2.8', 10094)}]


def full_core():
    core = fake_core()
    core.get_routing_engine = lambda: FakeEngine(dict(ROUTING))
    core.get_loConverse = FakeConverse
    core.get_mcast_server = FakeMcast
    core._ui_schema_sources = NS(collect=lambda: {'ts': 1.0, 'ports': [], 'security': None})   # schema.state
    return core


class TestSchemaUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.schema_port'
    AREA = 'schema'

    def make_core(self):
        return full_core()


class TestDetailQueries(unittest.TestCase):
    def ask(self, name, core):
        return thaw(QUERIES[name].fnc(core))

    def test_roles_local_slow(self):
        for name, slow in (('schema.circuits', False), ('schema.converse', True), ('schema.mcast', True)):
            q = QUERIES[name]
            self.assertEqual((q.role, q.local_only, q.slow), ('operator', True, slow), name)

    def test_circuits(self):
        core = full_core()
        engine = FakeEngine(dict(ROUTING))
        core.get_routing_engine = lambda: engine
        got = self.ask('schema.circuits', core)
        self.assertEqual(engine.wanted, sp.CIRCUIT_PARTS)
        self.assertEqual(got['circuits'][0]['state'], 'connected')
        self.assertNotIn('ip', got)
        self.assertEqual(got['peers'], [{'call': 'MD3NOD'}])                # never the peer address
        self.assertNotIn('192.0.2', repr(got))
        self.assertEqual(sorted(got['parts']), sorted(sp.CIRCUIT_PARTS))
        core.get_routing_engine = lambda: None
        self.assertIsNone(self.ask('schema.circuits', core))
        core.get_routing_engine = lambda: FakeEngine(None)          # worker not yet published
        self.assertIsNone(self.ask('schema.circuits', core))

    def test_converse_only_shown_fields(self):
        core = full_core()
        got = self.ask('schema.converse', core)
        self.assertEqual(got['own_node'], 'md2nod')
        self.assertEqual(got['links'][0]['node'], 'md3nod')
        self.assertEqual(got['partners'][0],
                         {'name': 'md3nod', 'state': 'up', 'call': 'MD3NOD', 'mode': 'tcp', 'port_id': 1})
        self.assertEqual(got['users'], [{'channel': 5, 'channels': [5]}])
        self.assertNotIn('192.0.2', repr(got))
        self.assertNotIn('10093', repr(got))
        core.get_loConverse = lambda: None
        self.assertIsNone(self.ask('schema.converse', core))

    def test_circuits_same_picture_as_before(self):
        from gui.schema import detail_circuits
        a, b = detail_circuits.build(dict(ROUTING)), detail_circuits.build(self.ask('schema.circuits', full_core()))
        self.assertTrue(a.nodes)
        self.assertEqual({k: n.lines for k, n in a.nodes.items()}, {k: n.lines for k, n in b.nodes.items()})
        self.assertEqual((a.details, a.summary, len(a.edges)), (b.details, b.summary, len(b.edges)))

    def test_converse_same_picture_as_before(self):
        """ the window's model draws the same from the facade as from the live object (GUI-2-68) """
        from gui.schema import detail_converse
        conv = FakeConverse()
        status, snap = conv.host_status(), conv.snapshot()
        old = {'hostname': status['hostname'], 'partners': conv.link_rows(), 'links': snap['links'],
               'dests': snap['dests'], 'users': snap['users'], 'remote_users': snap['remote_users']}
        from gui.schema.detail_win import from_facade
        new = from_facade(self.ask('schema.converse', full_core()))
        a, b = detail_converse.build(old), detail_converse.build(new)
        self.assertTrue(a.nodes)
        self.assertEqual({k: n.lines for k, n in a.nodes.items()}, {k: n.lines for k, n in b.nodes.items()})
        self.assertEqual((a.details, a.summary, len(a.edges)), (b.details, b.summary, len(b.edges)))

    def test_mcast_only_shown_fields(self):
        from gui.schema import detail_mcast
        core = full_core()
        got = self.ask('schema.mcast', core)
        self.assertEqual(got['members'], [{'call': 'MD1AAA', 'ch_id': 0, 'active': True}])
        self.assertNotIn('host', repr(got))
        self.assertNotIn('192.0.2', repr(got))
        old = detail_mcast.read(FakeMcast())
        self.assertEqual(detail_mcast.build(dict(got)).signature(), detail_mcast.build(old).signature())
        core.get_mcast_server = lambda: None
        self.assertEqual(self.ask('schema.mcast', core), {'off': True})


if __name__ == '__main__':
    unittest.main()
