"""Phase 6: Tk-free parts of the routing GUI (traffic lights, network model and layout)."""
import time
import unittest

from gui.routing import status_model as sm
from gui.routing.topology import build_network, layout_schematic, NetFilter


def snap(**over):
    base = dict(
        status=dict(node_call='MD1TES', alias='TESTN', enabled=True, running=True, status='running',
                    num_nodes=3, num_peers=2, last_change=0.0,
                    bridge=dict(cfg={'netrom': {'inp': False, 'flexnet': True}}, stats={'inp->netrom': 4})),
        peers=[dict(call='TEST01', alias='TEST1', port_id=2, typ='I', enabled=True, link_state='up', quality=42),
               dict(call='CB0SAW', alias='', port_id=2, typ='I', enabled=True, link_state='up', quality=44)],
        nodes=[dict(call='TEST03', alias='TEST3', best_quality=80, best_peer='TEST01', hops=2, ip='10.91.3.1',
                    routes=[dict(peer='TEST01', quality=80, lt=2), dict(peer='CB0SAW', quality=300, lt=5)]),
               dict(call='DB0XYZ', alias='', best_quality=120, best_peer='CB0SAW', hops=3, ip='',
                    routes=[dict(peer='CB0SAW', quality=120, lt=3)]),
               dict(call='OLD1', alias='', best_quality=0, best_peer='', hops=0, ip='', routes=[])],
        circuits=[],
        ip=dict(my_ip='10.91.4.1/24', routes=[dict(gateway='10.91.1.1', auto=True)], announcements=[
            dict(call='X', used=False)], drops=[], kernel=dict(active=False, error='disabled')),
    )
    base.update(over)
    return base


class LightsTest(unittest.TestCase):
    def test_engine(self):
        self.assertEqual(sm.engine_light(snap())[0], sm.GREEN)
        s = snap()
        s['peers'][0]['link_state'] = 'down'
        self.assertEqual(sm.engine_light(s)[0], sm.YELLOW)
        s['peers'][0]['on_demand'] = True                    # N- on demand: down is normal
        self.assertEqual(sm.engine_light(s)[0], sm.GREEN)
        s = snap()
        s['status']['node_call'] = ''
        self.assertEqual(sm.engine_light(s)[0], sm.RED)
        s = snap()
        s['status']['enabled'] = False
        self.assertEqual(sm.engine_light(s)[0], sm.OFF)

    def test_circuits_hang(self):
        watch = sm.CircuitWatch()
        cir = dict(index=0, my_id=1, state='DiscReq')
        s = snap(circuits=[cir])
        durations = watch.update(s['circuits'], now=1000)
        self.assertEqual(sm.circuits_light(s, durations)[0], sm.YELLOW)
        durations = watch.update(s['circuits'], now=1000 + sm.HANG_SEC + 1)
        self.assertEqual(sm.circuits_light(s, durations)[0], sm.RED)
        # configurable threshold (parameter cir_hang, default 90 s)
        self.assertEqual(sm.HANG_SEC, 90)
        s['status'].setdefault('params', {})['cir_hang'] = 300
        self.assertEqual(sm.circuits_light(s, durations)[0], sm.YELLOW)
        durations = watch.update(s['circuits'], now=1000 + 301)
        self.assertEqual(sm.circuits_light(s, durations)[0], sm.RED)
        cir['state'] = 'Conn'
        durations = watch.update(s['circuits'], now=1400)
        self.assertEqual(sm.circuits_light(s, durations)[0], sm.GREEN)

    def test_bridge_and_ip(self):
        light, info = sm.bridge_light(snap())
        self.assertEqual((light, info['blocked'], info['announced']), (sm.GREEN, ['netrom->inp'], 4))
        light, info = sm.ip_light(snap())
        self.assertEqual((light, info['gateways'], info['rejected']), (sm.GREEN, 1, 1))
        s = snap()
        s['ip']['drops'] = [dict(time=time.time() - 5, reason='netrom_congested')]
        self.assertEqual(sm.ip_light(s)[0], sm.YELLOW)
        s['ip']['kernel'] = dict(active=False, error='device popt0 missing')
        self.assertEqual(sm.ip_light(s)[0], sm.RED)
        s['ip']['my_ip'] = ''
        self.assertEqual(sm.ip_light(s)[0], sm.OFF)
        self.assertEqual(sm.overall([sm.GREEN, sm.YELLOW, sm.OFF]), sm.YELLOW)


class NetworkTest(unittest.TestCase):
    def test_build(self):
        net = build_network(snap())
        self.assertEqual(set(net.nodes), {'MD1TES', 'TEST01', 'CB0SAW', 'TEST03', 'DB0XYZ', 'OLD1'})
        kinds = sorted((e.a, e.b, e.kind) for e in net.edges)
        self.assertIn(('CB0SAW', 'TEST03', 'alt'), kinds)
        self.assertIn(('TEST01', 'TEST03', 'best'), kinds)
        self.assertEqual(net.nodes['OLD1'].state, 'down')

    def test_filters(self):
        net = build_network(snap(), flt=NetFilter(link='CB0SAW'))
        self.assertEqual({c for c, n in net.nodes.items() if n.kind == 'dest'}, {'DB0XYZ'})
        net = build_network(snap(), flt=NetFilter(reachable='no'))
        self.assertEqual({c for c, n in net.nodes.items() if n.kind == 'dest'}, {'OLD1'})
        net = build_network(snap(), flt=NetFilter(ip_only=True, alternatives=False))
        self.assertEqual({c for c, n in net.nodes.items() if n.kind == 'dest'}, {'TEST03'})
        self.assertFalse([e for e in net.edges if e.kind == 'alt'])
        net = build_network(snap(), flt=NetFilter(max_hops=2, text='tes'))
        self.assertEqual({c for c, n in net.nodes.items() if n.kind == 'dest'}, {'TEST03'})

    def test_nrr_edges(self):
        nrr = [dict(status='ok', hops=[dict(call='MD1TES'), dict(call='TEST01'), dict(call='TEST03*'),
                                       dict(call='?', missing=True), dict(call='MD1TES')])]
        net = build_network(snap(), nrr=nrr)
        self.assertIn(('TEST01', 'TEST03'), [(e.a, e.b) for e in net.edges if e.kind == 'nrr'])

    def test_layout_deterministic(self):
        first = layout_schematic(build_network(snap()))
        second = layout_schematic(build_network(snap()))
        self.assertEqual(first, second)
        self.assertEqual(first['MD1TES'], (0.0, 0.0))
        for x, y in first.values():
            self.assertLessEqual(abs(x), 1.0)
            self.assertLessEqual(abs(y), 1.0)


if __name__ == '__main__':
    unittest.main()
