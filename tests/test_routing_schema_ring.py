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
    RING_ALTERNATE, RING_LINK, RING_ANCHOR, RING_PIECE, ring_path, mark_spots
from tests.display_ok import display_ok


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


def big_snap():
    """NETROM-86 user picture (invented calls): own node, 5 links, one link brings 170 of 176 destinations,
    4 small links 2 + 1 + 2 + 1, 3 destinations without a way (179 in all)"""
    dests = [(f'MD3{chr(65 + i // 26)}{chr(65 + i % 26)}', 'MD2BIG', []) for i in range(170)]
    dests += [('MD4AA', 'MD2KLA', []), ('MD4AB', 'MD2KLA', []), ('MD4BA', 'MD2KLB', []),
              ('MD4CA', 'MD2KLC', []), ('MD4CB', 'MD2KLC', []), ('MD4DA', 'MD2KLD', ['MD2BIG'])]
    dests += [('MD5XA', '', []), ('MD5XB', '', []), ('MD5XC', '', [])]
    return snap(dests, links=('MD2BIG', 'MD2KLA', 'MD2KLB', 'MD2KLC', 'MD2KLD'))


def radius(xy):
    return math.hypot(*xy)


def seg_dist(p1, p2):
    """shortest distance of the segment p1-p2 from the centre"""
    (x1, y1), (x2, y2) = p1, p2
    dx, dy = x2 - x1, y2 - y1
    share = 0.0 if not (dx or dy) else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / (dx * dx + dy * dy)))
    return math.hypot(x1 + dx * share, y1 + dy * share)


def ang_dist(a, b):
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


class TestBigGroup(unittest.TestCase):
    """NETROM-86: a group over most of the ring gets one anchor per piece; anchors between link and ring;
    ways follow the anchor circle instead of running as chords."""

    def setUp(self):
        self.net = build_network(big_snap())
        self.ring = layout_ring(self.net)

    def test_big_group_has_piece_anchors_near_its_destinations(self):
        big = [d for d, link in self.ring.group.items() if link == 'MD2BIG']
        self.assertEqual(len(big), 170)                     # MD4DA's way over MD2BIG is only an alternative
        anchors = {self.ring.anchor_of[d] for d in big}
        self.assertGreaterEqual(len(anchors), 4)
        for dest in big:
            self.assertLessEqual(ang_dist(self.ring.anchor_angle[dest], self.ring.angle[dest]), RING_PIECE / 2 + 1e-6,
                                 dest)

    def test_small_groups_keep_one_anchor_in_front_of_the_link(self):
        for link in ('MD2KLA', 'MD2KLB', 'MD2KLC', 'MD2KLD'):
            members = [d for d, g in self.ring.group.items() if g == link]
            self.assertEqual({self.ring.anchor_of[d] for d in members}, {self.ring.anchors[link]}, link)
            self.assertAlmostEqual(angle(self.ring.anchors[link]), angle(self.ring.pos[link]))

    def test_anchors_between_link_and_ring(self):
        for xy in list(self.ring.anchor_of.values()) + list(self.ring.anchors.values()):
            self.assertTrue(RING_LINK < radius(xy) < RING_DEST - RING_ALTERNATE, xy)
        for link, xy in self.ring.anchors.items():          # the main anchor is on the ray of its link
            self.assertAlmostEqual(angle(xy), angle(self.ring.pos[link]))
        bus = self.ring.buses['MD2BIG']
        self.assertGreater(len(bus), 10)
        for xy in bus:
            self.assertAlmostEqual(radius(xy), RING_ANCHOR)

    def test_ways_follow_the_ring_not_chords(self):
        """every way link -> destination (own group or not) and destination -> destination keeps away from the
        core: no segment comes nearer to the centre than the link circle"""
        calls = [c for c in self.ring.pos if c != self.net.own]
        pairs = [('MD2BIG', d) for d in calls if d.startswith('MD3')][::7] + \
                [('MD2KLA', 'MD3AA'), ('MD2KLB', 'MD3GN'), ('MD3AA', 'MD3GN'), ('MD4DA', 'MD3DD')]
        for a, b in pairs:
            points = ring_path(self.ring, a, b)
            self.assertEqual((points[0], points[-1]), (self.ring.pos[a], self.ring.pos[b]))
            for p1, p2 in zip(points, points[1:]):
                self.assertGreaterEqual(seg_dist(p1, p2), RING_LINK - 1e-6, (a, b, p1, p2))

    def test_own_group_way_takes_the_bus_direction(self):
        """the far end of the big group is reached along the group, not through the gap and the small groups"""
        big = sorted((d for d, g in self.ring.group.items() if g == 'MD2BIG'), key=lambda d: self.ring.angle[d])
        first, last = big[0], big[-1]
        for dest in (first, last):
            points = ring_path(self.ring, 'MD2BIG', dest)
            angles = [self.ring.angle['MD2BIG']] + [self.ring.angle[dest]]
            low, high = min(angles) - RING_PIECE, max(angles) + RING_PIECE
            for xy in points[1:-1]:
                unwrapped = angle(xy)
                while unwrapped < low:
                    unwrapped += 2 * math.pi
                self.assertLessEqual(unwrapped, high, dest)

    def test_mark_spots_beside_the_line(self):
        spots = mark_spots(0, 0, 100, 0)
        self.assertEqual(len(spots), 29)
        self.assertTrue(all(abs(y) in (12, 24) for _x, y in spots[:-1]))    # beside the line ...
        self.assertEqual((round(spots[-1][0], 6), spots[-1][1]), (55.0, 0.0))    # ... on it only as last resort


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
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

    def big(self, locks=None):
        data = big_snap()
        if locks:
            data['locks'] = locks
        self.tab.update_snapshot(data)
        self.tab._draw_schema(force=True)
        return self.tab._canvas

    def test_big_group_labels_shown(self):
        c = self.big()
        shown = [t for t in self.texts() if t.startswith('MD3')]
        self.assertGreater(len(shown), 10)              # before: none at all on a full ring
        boxes = [c.bbox(i) for i in c.find_all() if c.type(i) == 'text']
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                overlap = a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                self.assertFalse(overlap, (a, b))

    def test_big_group_anchors_visible(self):
        c = self.big()
        self.assertGreaterEqual(len(c.find_withtag('anchor')), 4 + 4)      # big group pieces + 4 small groups

    def test_lock_marks_not_on_names(self):
        locks = dict(links={call: dict(codes='E< E> T') for call in ('MD2BIG', 'MD2KLA', 'MD2KLB', 'MD2KLC',
                                                                     'MD2KLD')})
        c = self.big(locks)
        marks = [c.bbox(i) for i in c.find_withtag('lock') if c.type(i) == 'text']
        self.assertEqual(len(marks), 5)
        names = [c.bbox(i) for i in c.find_all() if c.type(i) == 'text'
                 and c.itemcget(i, 'text').split(':')[-1] in ('MD1TES', 'MD2BIG', 'MD2KLA', 'MD2KLB', 'MD2KLC',
                                                              'MD2KLD')]
        self.assertEqual(len(names), 6)
        for m in marks:
            for n in names:
                self.assertFalse(m[0] < n[2] and n[0] < m[2] and m[1] < n[3] and n[1] < m[3], (m, n))

    def test_measured_only_count(self):
        """'measured routes only' counts what the schema shows: routes over a link with measured run time
        (NETROM>GUI-15); a link without measurement hides its destinations"""
        data = big_snap()
        for peer in data['peers']:
            peer['my_quality'] = 0 if peer['call'] == 'MD2KLC' else 40
        self.tab._v_measured.set(True)
        self.tab.update_snapshot(data)
        dests = sum(1 for n in self.tab._net.nodes.values() if n.kind == 'dest')
        self.assertEqual(dests, 176 - 2)                    # MD2KLC (2 destinations) not measured, 3 without way
        self.assertIn(str(dests), self.tab._count.cget('text'))
        self.assertIn('179', self.tab._count.cget('text'))


if __name__ == '__main__':
    unittest.main()
