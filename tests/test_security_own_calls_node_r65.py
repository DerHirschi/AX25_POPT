"""
R65 MUSS (TESTBBS>KOORDINATION-123, cause found by DEV-UserDB): the central list of the own calls missed the node
alias and the local entries of the routing config (own PoPT stations as local links). The UDS1 sync took the own
node alias for a foreign entry and offered it as 'new'. popt_providers()['node'] now gives node call, node alias and
call and alias of every local entry; the links (neighbours) stay out. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from core.security.own_calls import OwnCallGuard, popt_providers
from tests.test_security_core import Clock
from tests.test_security_own_calls import T0, frame

ROUTING = {
    'node_call': 'MD4NOD',
    'alias': 'MDNODE',
    'local': [{'call': 'MD4BOX-8', 'alias': 'MDBOX', 'typ': 'L', 'hidden': False, 'enabled': True},
              {'call': 'MD4CHT', 'alias': '', 'typ': 'L', 'hidden': True, 'enabled': False},
              'broken entry'],
    'links': [{'call': 'MD5NAB', 'alias': 'NACHB', 'typ': 'N'}],       # a neighbour: never ours
}


class Cfg:
    def __init__(self, routing):
        self.routing = routing

    def get_stat_CFG_keys(self):
        return ['MD2SAW']

    def get_BBS_cfg(self):
        return {'user': 'NOCALL'}

    def get_routing_cfg(self):
        return self.routing

    def get_pipe_CFG(self):
        return {}


class TestNodeProvider(unittest.TestCase):
    def node(self, routing):
        return sorted(popt_providers(Cfg(routing))['node']())

    def test_alias_and_local_entries(self):
        self.assertEqual(self.node(ROUTING), ['MD4BOX-8', 'MD4CHT', 'MD4NOD', 'MDBOX', 'MDNODE'])

    def test_links_are_no_own_calls(self):
        self.assertNotIn('MD5NAB', self.node(ROUTING))
        self.assertNotIn('NACHB', self.node(ROUTING))

    def test_only_node_call(self):
        # counter-check: what the old provider gave (node call only) still comes
        self.assertEqual(self.node({'node_call': 'MD4NOD'}), ['MD4NOD'])
        self.assertEqual(self.node({}), [])
        self.assertEqual(self.node({'local': 'x', 'alias': 7}), [])           # broken values: nothing, no error


class TestGuardList(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.g = OwnCallGuard(self.clock)
        for area, fnc in popt_providers(Cfg(ROUTING)).items():
            self.g.register(area, fnc)

    def test_own_calls_now(self):
        calls = set(self.g.own_calls_now())
        self.assertTrue({'MD2SAW', 'MD4NOD', 'MDNODE', 'MD4BOX-8', 'MDBOX', 'MD4CHT'} <= calls)
        self.assertFalse({'MD5NAB', 'NACHB'} & calls)
        self.assertEqual(self.g._area_errors, [])

    def test_alias_that_is_no_call_left_out(self):
        g = OwnCallGuard(self.clock)
        for area, fnc in popt_providers(Cfg({'node_call': 'MD4NOD', 'alias': 'NO_DE'})).items():
            g.register(area, fnc)
        self.assertNotIn('NO_DE', g.own_calls_now())
        self.assertIn('MD4NOD', g.own_calls_now())
        self.assertEqual(g._area_errors, [])                                 # not an error of the area

    def test_alias_heard_from_a_foreign_path_is_noticed(self):
        # the guard now knows the alias: a station sending as our node alias is seen like any own call
        self.g.own_calls_now()
        self.g.apply_cfg({'measure': True})
        self.clock.add(121)                                                  # after the startup grace
        self.g.rx(frame('MDNODE'), 3, 'KISSTCP')
        self.assertTrue(any(e['call'] == 'MDNODE' for e in self.g.snapshot()['seen']))
        self.g.rx(frame('MD5NAB'), 3, 'KISSTCP')                             # counter-check: neighbour not ours
        self.assertFalse(any(e['call'] == 'MD5NAB' for e in self.g.snapshot()['seen']))


if __name__ == '__main__':
    unittest.main()
