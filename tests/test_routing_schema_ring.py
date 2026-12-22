import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing > Netz > Schema tidied up (R40): destinations as outer ring, one group per link with gaps, each link in
front of its group, a destination without a way stays in the group of its last link; alternatives only for the
selected destination (a selected link gets a counter), labels without overlap."""
import math
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab_routing import STR_TABLE_ROUTING
from gui.routing.topology import build_network, layout_ring, layout_schematic, LabelPlacer, RING_DEST, \
    RING_ALTERNATE, RING_LINK


def snap(dests=None, links=('MD2AAA', 'MD2BBB', 'MD2CCC')):
    """dests: list of (call, best_peer, other peers); best_peer '' = unreachable (other peers dead ways)."""
    dests = dests if dests is not None else [
        ('MD3AA', 'MD2AAA', ['MD2BBB']), ('MD3AB', 'MD2AAA', []), ('MD3AC', 'MD2AAA', ['MD2BBB']),
        ('MD3BA', 'MD2BBB', []), ('MD3BB', 'MD2BBB', ['MD2CCC']),
        ('MD3CA', 'MD2CCC', ['MD2BBB']), ('MD3XX', '', ['MD2CCC']), ('MD3YY', '', [])]
    nodes = []
    for call, best, others in dests:
        routes = ([dict(peer=best, quality=100, lt=2)] if best else []) + \
                 [dict(peer=p, quality=200 if best else 0, lt=3) for p in others]
        nodes.append(dict(call=call, alias='', best_quality=100 if best else 0, best_peer=best, hops=2,
                          routes=routes))
    return dict(status=dict(node_call='MD1TES', alias='TESTN'),
                peers=[dict(call=c, typ='I', enabled=True, link_state='up', quality=40) for c in links],
                nodes=nodes)


def angle(xy):
    return math.atan2(xy[1], xy[0])


def turn(a, b):
    """counter-clockwise angle from a to b in [0, 2 pi)"""
    return (b - a) % (2 * math.pi)


class TestRingLayout(unittest.TestCase):

    def test_groups_and_link_in_front(self):
        ring = layout_ring(build_network(snap()))
        self.assertEqual(ring.pos['MD1TES'], (0.0, 0.0))
        self.assertEqual({d: l for d, l in ring.group.items() if l == 'MD2AAA'},
                         {'MD3AA': 'MD2AAA', 'MD3AB': 'MD2AAA', 'MD3AC': 'MD2AAA'})
        self.assertEqual(ring.group['MD3XX'], 'MD2CCC')      # without a way: the link of its dead way
        self.assertEqual(ring.group['MD3YY'], '')            # nothing known: group without link
        for link in ('MD2AAA', 'MD2BBB', 'MD2CCC'):
            self.assertAlmostEqual(math.hypot(*ring.pos[link]), RING_LINK)
            # link and anchor on one ray, in the middle of the group
            self.assertAlmostEqual(angle(ring.pos[link]), angle(ring.anchors[link]))
            members = sorted(angle(ring.pos[d]) for d, l in ring.group.items() if l == link)
            mid = math.atan2(sum(math.sin(a) for a in members), sum(math.cos(a) for a in members))
            self.assertAlmostEqual(math.cos(mid - angle(ring.pos[link])), 1.0, places=6)

    def test_gap_between_groups(self):
        ring = layout_ring(build_network(snap()))
        order = sorted((angle(ring.pos[d]) % (2 * math.pi), l) for d, l in ring.group.items())
        steps_in, steps_between = [], []
        for (a1, l1), (a2, l2) in zip(order, order[1:] + order[:1]):
            (steps_in if l1 == l2 else steps_between).append(turn(a1, a2))
        self.assertTrue(steps_between)
        self.assertGreater(min(steps_between), max(steps_in))

    def test_remembered_link_wins_over_dead_way(self):
        net = build_network(snap())
        self.assertEqual(net.nodes['MD3XX'].last_peer, 'MD2CCC')
        ring = layout_ring(net, {'MD3XX': 'MD2AAA', 'MD3YY': 'MD2BBB', 'MD3AA': 'MD2CCC'})
        self.assertEqual(ring.group['MD3XX'], 'MD2AAA')
        self.assertEqual(ring.group['MD3YY'], 'MD2BBB')
        self.assertEqual(ring.group['MD3AA'], 'MD2AAA')      # a best way always wins over the memory

    def test_failure_keeps_the_place(self):
        """the link of a group fails: its destinations lose their way, keep their group and their place"""
        before = layout_ring(build_network(snap()))
        dead = snap([(c, '' if b == 'MD2BBB' else b, o if b != 'MD2BBB' else ['MD2BBB'] + o)
                     for c, b, o in [('MD3AA', 'MD2AAA', []), ('MD3AB', 'MD2AAA', []), ('MD3AC', 'MD2AAA', []),
                                     ('MD3BA', 'MD2BBB', []), ('MD3BB', 'MD2BBB', []), ('MD3CA', 'MD2CCC', []),
                                     ('MD3XX', '', ['MD2CCC']), ('MD3YY', '', [])]])
        memory = {d: l for d, l in before.group.items() if l}
        after = layout_ring(build_network(dead), memory)
        for call in ('MD3BA', 'MD3BB'):
            self.assertEqual(after.group[call], 'MD2BBB')
            self.assertEqual(after.pos[call], before.pos[call])
            self.assertEqual(build_network(dead).nodes[call].state, 'down')

    def test_deterministic_and_bounded(self):
        many = [(f'MD3{chr(65 + i % 26)}{chr(65 + i // 26)}', ('MD2AAA', 'MD2BBB', 'MD2CCC')[i % 3], [])
                for i in range(185)]
        first = layout_ring(build_network(snap(many)))
        second = layout_ring(build_network(snap(list(reversed(many)))))
        self.assertEqual(first.pos, second.pos)
        self.assertEqual(layout_schematic(build_network(snap(many))), first.pos)
        radii = {round(math.hypot(*first.pos[d]), 6) for d in first.group}
        self.assertEqual(radii, {round(RING_DEST, 6), round(RING_DEST - RING_ALTERNATE, 6)})   # dense: two rings
        for x, y in first.pos.values():
            self.assertLessEqual(math.hypot(x, y), 1.0)

    def test_many_links_small_groups(self):
        links = tuple(f'MD2L{i:02d}' for i in range(20))
        ring = layout_ring(build_network(snap([('MD3AA', 'MD2L00', [])], links=links)))
        self.assertEqual(len(ring.anchors), 20)                  # a link without destinations keeps its place
        angles = sorted(angle(ring.pos[l]) % (2 * math.pi) for l in links)
        self.assertGreater(min(turn(a, b) for a, b in zip(angles, angles[1:])), 0.1)

    def test_empty(self):
        ring = layout_ring(build_network(snap([], links=())))
        self.assertEqual(ring.pos, {'MD1TES': (0.0, 0.0)})


class TestLabelPlacer(unittest.TestCase):

    def test_collision(self):
        placer = LabelPlacer(pad=0)
        self.assertTrue(placer.take((0, 0, 10, 10)))
        self.assertFalse(placer.take((5, 5, 15, 15)))            # overlaps: refused
        self.assertTrue(placer.take((10, 0, 20, 10)))            # touches only
        self.assertTrue(placer.take((5, 5, 15, 15), force=True))
        self.assertEqual(len(placer.boxes), 3)

    def test_text(self):
        texts = STR_TABLE_ROUTING['rt_net_alt_count']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertEqual(text.format(n=7)[:2], '+7')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestSchemaDrawing(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.patches = [mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key',
                                   return_value=None),
                        mock.patch('gui.routing.tab_network.POPT_CFG.set_guiPARM_main')]
        for p in self.patches:
            p.start()
        from gui.routing.tab_network import NetworkTab
        self.tab = NetworkTab(self.root, SimpleNamespace(own_station_calls=lambda: ['MD1TES'], popt=None))
        self.tab.pack(fill='both', expand=True)
        self.root.geometry('900x600')
        self.tab._views.select(1)
        self.root.update()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.root.destroy()

    def alt_lines(self):
        c = self.tab._canvas
        wait = self.tab._colors['wait']
        return [i for i in c.find_all() if c.type(i) == 'line' and c.itemcget(i, 'fill') == wait]

    def texts(self):
        c = self.tab._canvas
        return [c.itemcget(i, 'text') for i in c.find_all() if c.type(i) == 'text']

    def test_selected_link_counter_instead_of_fan(self):
        self.tab.update_snapshot(snap())
        self.tab._selected = 'MD2BBB'
        self.tab._draw_schema(force=True)
        self.assertEqual(self.alt_lines(), [])
        counters = {t.format(n=3) for t in STR_TABLE_ROUTING['rt_net_alt_count']}
        self.assertTrue(counters & set(self.texts()))       # MD3AA, MD3AC, MD3CA have a way over MD2BBB

    def test_selected_destination_shows_its_alternatives(self):
        self.tab.update_snapshot(snap())
        self.tab._selected = 'MD3AA'
        self.tab._draw_schema(force=True)
        self.assertEqual(len(self.alt_lines()), 1)

    def test_no_destination_line_across_the_core(self):
        """no line segment runs from the core straight to the ring: destination lines start at their anchor"""
        self.tab.update_snapshot(snap())
        self.tab._draw_schema(force=True)
        c = self.tab._canvas
        width, height = c.winfo_width(), c.winfo_height()
        radius = min(width, height) / 2 - 60
        dist = lambda x, y: math.hypot(x - width / 2, y - height / 2) / radius      # noqa: E731
        segments = 0
        for item in c.find_all():
            if c.type(item) != 'line':
                continue
            xy = c.coords(item)
            points = [(xy[i], xy[i + 1]) for i in range(0, len(xy), 2)]
            for p1, p2 in zip(points, points[1:]):
                inner, outer = sorted((dist(*p1), dist(*p2)))
                self.assertFalse(inner < 0.5 and outer > 0.75, f'segment {p1} {p2} crosses from core to ring')
                segments += 1
        self.assertGreater(segments, 10)

    def test_labels_do_not_overlap_when_zoomed(self):
        many = [(f'MD3{chr(65 + i % 26)}{chr(65 + i // 26)}', ('MD2AAA', 'MD2BBB', 'MD2CCC')[i % 3], [])
                for i in range(185)]
        self.tab.update_snapshot(snap(many))
        self.tab._zoom_by(4.77)
        c = self.tab._canvas
        radius = (min(c.winfo_width(), c.winfo_height()) / 2 - 60) * self.tab._zoom
        self.tab._pan = (0.0, 0.78 * radius)                    # top of the ring in the middle of the view
        self.tab._draw_schema(force=True)
        boxes = [c.bbox(i) for i in c.find_all() if c.type(i) == 'text' and c.itemcget(i, 'text').startswith('MD3')]
        self.assertTrue(boxes)
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                overlap = a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                self.assertFalse(overlap, (a, b))


if __name__ == '__main__':
    unittest.main()
