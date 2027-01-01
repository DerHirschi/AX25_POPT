"""
TW-243 (DEV-Testwache, blind): a ring of NET/ROM nodes loses one link.

NET/ROM/INP routing: when a link dies, the routes over it go away and the nodes use the other way round the ring.
Within bounded time every node reaches every other one again, and at no moment does any node's next hop chain
towards a destination run in a circle (a loop would burn the TTL of every frame). An L4 circuit that ran over
the dead link goes on over the new way (L3 picks the new neighbour, L4 repeats what was lost). Spec:
foreign_protocols_netrom.md 1/4 (INP: changes reported within 10 s), netrom_popt_deviations.md.

Only the routing simulation (tests/test_routing_sim.py), all links INP. No real nodes, no test network.
"""
import unittest

from tests.tw243_nr_sim import NetSim, chunks

CONVERGE_MAX = 120          # s after the link died


def next_hop(eng, dest):
    _node, peer, quality = eng.db.iscall(dest)
    if peer is None or not quality:
        return None
    return peer.call


class _Ring(NetSim):
    LEARN = 60

    def walk(self, start, dest):
        """('ok'|'none'|'loop', path) following the best next hop of each node"""
        path = [start]
        cur = start
        while cur != dest:
            nxt = next_hop(self.eng[cur], dest)
            if nxt is None:
                return 'none', path
            if nxt in path:
                return 'loop', path + [nxt]
            if nxt not in self.eng:
                return 'none', path + [nxt]
            path.append(nxt)
            cur = nxt
        return 'ok', path

    def all_pairs(self):
        return [(x, y) for x in self.NODES for y in self.NODES if x != y]

    def assert_full_mesh(self):
        for x, y in self.all_pairs():
            state, path = self.walk(x, y)
            self.assertEqual(state, 'ok', f'{x} -> {y}: {state} {path}')

    def break_and_watch(self, x, y):
        loops = []
        self.kill_link(x, y)

        def check(_sec):
            bad = False
            for s, d in self.all_pairs():
                state, path = self.walk(s, d)
                if state == 'loop':
                    loops.append((_sec, path))
                if state != 'ok':
                    bad = True
            return not bad
        done = self.advance(CONVERGE_MAX, each=check)
        return done, loops


class TestRing4(_Ring):
    NODES = ('MD1NDA', 'MD2NDB', 'MD3NDC', 'MD4NDD')
    LINKS = (('MD1NDA', 'MD2NDB'), ('MD2NDB', 'MD3NDC'), ('MD3NDC', 'MD4NDD'), ('MD4NDD', 'MD1NDA'))

    def test_routes_before(self):
        self.assert_full_mesh()

    def _break_used_link(self, first_hop_link):
        way = self.walk('MD1NDA', 'MD3NDC')[1]
        self.assertEqual(len(way), 3, f'two hops expected: {way}')
        x, y = (way[0], way[1]) if first_hop_link else (way[1], way[2])
        done, loops = self.break_and_watch(x, y)
        self.assertEqual(loops, [], 'next hop chain ran in a circle while converging')
        self.assertIsNotNone(done, f'not converged {CONVERGE_MAX} s after {x}-{y} died')
        new = self.walk('MD1NDA', 'MD3NDC')[1]
        self.assertNotIn(way[1], new, f'still over the old way: {new}')

    def test_first_hop_link_dies(self):
        self._break_used_link(True)

    def test_far_link_dies(self):
        self._break_used_link(False)

    def test_circuit_survives_the_change(self):
        way = self.walk('MD1NDA', 'MD3NDC')[1]
        session, cir = self.connect(self.a, self.c)
        self.assertEqual(session.state, 'connected')
        remote = self.c.sessions[-1]
        first = chunks(4, tag=1)
        self.a.l4.queue_user_data(cir, first)
        self.advance(5)
        self.assertEqual(bytes(remote.rx), first)
        self.kill_link(way[1], way[2])
        second = chunks(8, tag=2)
        self.a.l4.queue_user_data(cir, second)
        self.advance(300, each=lambda _s: bytes(remote.rx) == first + second)
        self.assertEqual(bytes(remote.rx), first + second, 'data lost or doubled over the route change')
        self.assertEqual(session.state, 'connected')
        back = b'answer\r'
        self.c.l4.queue_user_data(self.far_circuit(self.c), back)
        self.advance(10)
        self.assertEqual(bytes(session.rx), back)

    def test_link_back_no_loop(self):
        """the link comes back: routes settle again without a circle"""
        self.break_and_watch('MD2NDB', 'MD3NDC')
        self.dead.discard(('MD2NDB', 'MD3NDC'))
        self.dead.discard(('MD3NDC', 'MD2NDB'))
        self.b._handle(('link_up', self.conns[('MD2NDB', 'MD3NDC')]))
        self.c._handle(('link_up', self.conns[('MD3NDC', 'MD2NDB')]))
        loops = []

        def check(_sec):
            for s, d in self.all_pairs():
                state, path = self.walk(s, d)
                if state == 'loop':
                    loops.append((_sec, path))
            return False
        self.advance(CONVERGE_MAX, each=check)
        self.assertEqual(loops, [])
        self.assert_full_mesh()


class TestRing3(_Ring):
    NODES = ('MD1NDA', 'MD2NDB', 'MD3NDC')
    LINKS = (('MD1NDA', 'MD2NDB'), ('MD2NDB', 'MD3NDC'), ('MD3NDC', 'MD1NDA'))

    def test_direct_link_dies(self):
        self.assertEqual(self.walk('MD1NDA', 'MD3NDC')[1], ['MD1NDA', 'MD3NDC'])
        done, loops = self.break_and_watch('MD1NDA', 'MD3NDC')
        self.assertEqual(loops, [])
        self.assertIsNotNone(done, f'not converged {CONVERGE_MAX} s after the link died')
        self.assertEqual(self.walk('MD1NDA', 'MD3NDC')[1], ['MD1NDA', 'MD2NDB', 'MD3NDC'])


if __name__ == '__main__':
    unittest.main()
