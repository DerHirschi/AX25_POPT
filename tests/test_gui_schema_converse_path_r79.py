import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-2-115 (user 29.12., remote GUI, system schema): two L4 connections in the list were converse links to other
converse hosts - the chosen path ended at HOST ('ROUTER -> HOST <call>'), expected up to the box CONVERSE. The path
end now comes from the purpose of the connection: a converse host link (LocalConverse.link_connections) ends at
CONVERSE, a BBS forward at BBS, a user at CLI/NODE, a local link at LOCAL - each with its counter-check. Rows as
cli_user_collect.conn_row() gives them; calls and ports invented (MD<n>xxx)."""
import threading
import unittest
from types import SimpleNamespace

from gui.schema import model as m
from gui.schema import sources as src

PORTS = [{'id': 0, 'typ': 'KISSTCP', 'name': 'P0'}, {'id': 1, 'typ': 'AXIP', 'name': 'P1'}]

L4_LINK_OUT = {'kind': 'l4', 'up': 'MD1AAA-10', 'target': 'MD2BBB-10', 'port': None, 'state': 'out',
               'calls': ['MD2BBB-10'], 'uid': 'C1', 'path': ['netrom', 'host']}
L4_LINK_IN = {'kind': 'l4', 'up': 'MD3CCC-10', 'target': 'Conv', 'port': None, 'state': 'con', 'uid': 'C2',
              'path': ['netrom']}
L2_LINK_OUT = {'kind': 'l2', 'up': 'MD1AAA-10', 'target': 'MD4DDD-10', 'port': 0, 'state': 'out',
               'calls': ['MD4DDD-10'], 'uid': 'C3', 'path': ['port:0', 'host']}
AXIP_LINK_IN = {'kind': 'l2', 'up': 'MD5EEE-10', 'target': 'Conv', 'port': 1, 'state': 'con', 'uid': 'C4',
                'path': ['port:1', 'axip']}
FORWARD = {'kind': 'l2', 'up': 'MD1AAA', 'target': 'MD6FFF', 'port': 0, 'state': 'out', 'calls': ['MD6FFF'],
           'bbs': True, 'uid': 'F1', 'path': ['port:0', 'host']}
USER = {'kind': 'l2', 'up': 'MD7GGG', 'target': 'Node', 'port': 0, 'state': 'con', 'uid': 'U1', 'path': ['port:0']}
L4_USER = {'kind': 'l4', 'up': 'MD8HHH', 'target': 'Node', 'port': None, 'state': 'con', 'uid': 'U2',
           'path': ['netrom']}
LOCAL = {'kind': 'l4', 'up': 'MD9III', 'target': 'Node', 'port': None, 'state': 'con', 'uid': 'LL1',
         'path': ['local']}
LINKS = {'C1', 'C2', 'C3', 'C4'}
ROWS = (L4_LINK_OUT, L4_LINK_IN, L2_LINK_OUT, AXIP_LINK_IN, FORWARD, USER, L4_USER, LOCAL)


def view(rows, converse=LINKS, without_path=False):
    rows = [dict(r) for r in rows]
    if without_path:
        for r in rows:
            r.pop('path')
    inp = {'ports': PORTS, 'host': {'running': True},
           'conns': [src.conn_input(r, set(), converse) for r in rows]}
    return m.build_view(inp)


def paths(v) -> dict:
    return {c.uid: c.path for c in v.conns}


class TestConverseLinksEndAtConverse(unittest.TestCase):
    def test_every_kind_of_link(self):
        p = paths(view(ROWS))
        self.assertEqual(p['C1'], ['router', 'host', 'converse'])          # the reported case, outgoing
        self.assertEqual(p['C2'], ['router', 'host', 'converse'])          # incoming over NET/ROM
        self.assertEqual(p['C3'], ['port:0', 'host', 'converse'])          # L2 on a radio port
        self.assertEqual(p['C4'], ['port:1', 'security', 'host', 'converse'])   # AXIP: through SECURITY

    def test_counter_check_same_rows_not_marked(self):
        p = paths(view(ROWS, converse=set()))
        self.assertEqual(p['C1'], ['router', 'host'])                       # as reported before the fix
        self.assertEqual(p['C2'], ['router', 'host', 'cli'])
        self.assertEqual(p['C3'], ['port:0', 'host'])

    def test_without_path_tokens(self):
        p = paths(view(ROWS, without_path=True))
        self.assertEqual(p['C1'], ['router', 'host', 'converse'])
        self.assertEqual(p['C3'], ['port:0', 'host', 'converse'])
        self.assertEqual(p['C4'][-1], 'converse')

    def test_the_other_purposes_keep_their_end(self):
        p = paths(view(ROWS))
        self.assertEqual(p['F1'], ['port:0', 'host', 'bbs'])                # BBS forward
        self.assertEqual(p['U1'], ['port:0', 'host', 'cli'])                # user at the node
        self.assertEqual(p['U2'], ['router', 'host', 'cli'])
        self.assertEqual(p['LL1'][-1], 'local')                             # local link

    def test_links_are_no_cli_users_and_light_the_converse_line(self):
        v = view(ROWS)
        self.assertEqual(v.nodes['cli'].lines, ['sy_users 2'])              # U1, U2 - no converse link
        self.assertIn(v.edge('host', 'converse'), v.path_edges(paths(v)['C1']))
        self.assertEqual(paths(view(ROWS, converse=set()))['C2'][-1], 'cli')     # counter-check: counted before

    def test_marked_link_is_never_a_routing_link(self):
        row = src.conn_input(dict(L2_LINK_OUT), {('MD4DDD-10', 0)}, LINKS)
        self.assertFalse(row['routing_link'])
        self.assertEqual(row['path'], ['port:0', 'host', 'converse'])
        row = src.conn_input(dict(L2_LINK_OUT), {('MD4DDD-10', 0)}, set())      # counter-check: a neighbour
        self.assertTrue(row['routing_link'])


class Conn:
    """ a transport connection (hashable, as the real ones are) """
    def __init__(self, uid):
        self.uid = uid


class TestConverseUids(unittest.TestCase):
    def test_from_link_connections(self):
        conv = SimpleNamespace(link_connections=lambda: [SimpleNamespace(uid='C1'), SimpleNamespace(uid=''),
                                                         SimpleNamespace()])
        self.assertEqual(src.converse_uids(conv), {'C1'})
        self.assertEqual(src.converse_uids(None), set())
        self.assertEqual(src.converse_uids(SimpleNamespace()), set())

    def test_failing_converse_marks_nothing(self):
        def broken():
            raise RuntimeError('gone')
        self.assertEqual(src.converse_uids(SimpleNamespace(link_connections=broken)), set())

    def test_local_converse_link_connections(self):
        from cli.LocalConverse import LocalConverse
        conv = LocalConverse.__new__(LocalConverse)
        a, b, c = Conn('C1'), Conn('C2'), Conn('C3')
        conv._plock = threading.Lock()
        conv._conn_peer = {a: SimpleNamespace(handle=a), b: SimpleNamespace(handle=None),
                           c: SimpleNamespace(handle=a)}            # b not open, c an old transport
        self.assertEqual(conv.link_connections(), [a])


if __name__ == '__main__':
    unittest.main()
