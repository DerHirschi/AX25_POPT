import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing > Netz > Schema (user 23.12., KOORDINATION>NETROM-96): behind a link neighbour a pale line ran on to the
anchor circle and ended in the void when its group showed no destination - no destination known over it, or all
of them hidden by 'only routes over measured links'. Every line of the schema has to end at a node or at an
anchor that carries a destination; a link without visible destinations gets no spoke."""
import math
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.routing.topology import layout_ring
from tests.display_ok import display_ok


def snap(measured=('MD2AAA',)):
    """MD2AAA: measured link with two destinations; MD2BBB: link without any destination; MD2CCC: link with a
    destination, but not measured (hidden with 'only routes over measured links'); MD2DDD: switched off."""
    peers = [dict(call=c, typ='I', enabled=c != 'MD2DDD', link_state='down' if c == 'MD2DDD' else 'up',
                  quality=40, my_quality=40 if c in measured else 0) for c in ('MD2AAA', 'MD2BBB', 'MD2CCC', 'MD2DDD')]
    nodes = [dict(call=call, alias='', best_quality=100, best_peer=best, hops=2,
                  routes=[dict(peer=best, quality=100, route_quality=100, lt=2)])
             for call, best in (('MD3AA', 'MD2AAA'), ('MD3AB', 'MD2AAA'), ('MD3CA', 'MD2CCC'))]
    return dict(status=dict(node_call='MD1TES', alias='TESTN'), peers=peers, nodes=nodes)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestNoStub(unittest.TestCase):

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

    def draw(self, measured_only=False, zoom=1.0):
        self.tab._v_measured.set(measured_only)
        self.tab.update_snapshot(snap())
        self.tab._zoom = zoom
        self.tab._pan = (0.0, 0.0)
        self.tab._draw_schema(force=True)
        c = self.tab._canvas
        width, height = c.winfo_width(), c.winfo_height()
        radius = (min(width, height) / 2 - 60) * zoom
        cx, cy = width / 2, height / 2
        ring = layout_ring(self.tab._net, self.tab._last_peer)
        place = lambda p: (cx + p[0] * radius, cy + p[1] * radius)      # noqa: E731
        nodes = {call: place(p) for call, p in ring.pos.items()}
        dest_anchors = {place(ring.anchor_of[d]) for d in ring.anchor_of if d in nodes}
        buses = [[place(p) for p in bus] for link, bus in ring.buses.items()
                 if len(bus) > 1 and any(ring.group.get(d) == link for d in nodes)]
        ends = []
        for item in c.find_all():
            if c.type(item) == 'line':
                xy = c.coords(item)
                ends += [(xy[0], xy[1]), (xy[-2], xy[-1])]
        return ring, nodes, dest_anchors, buses, ends, place

    @staticmethod
    def near(point, points, tol=1.5):
        return any(math.hypot(point[0] - x, point[1] - y) <= tol for x, y in points)

    @staticmethod
    def on_bus(point, buses, tol=1.5):
        """on the drawn bus of a group that shows destinations (the spoke of a wide group ends on it)"""
        px, py = point
        for bus in buses:
            for (x1, y1), (x2, y2) in zip(bus, bus[1:]):
                dx, dy = x2 - x1, y2 - y1
                k = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / ((dx * dx + dy * dy) or 1)))
                if math.hypot(px - x1 - k * dx, py - y1 - k * dy) <= tol:
                    return True
        return False

    def check_every_line_ends_somewhere(self, measured_only, zoom=1.0):
        ring, nodes, dest_anchors, buses, ends, place = self.draw(measured_only, zoom)
        self.assertTrue(ends)
        for end in ends:
            self.assertTrue(self.near(end, nodes.values()) or self.near(end, dest_anchors)
                            or self.on_bus(end, buses), f'line ends in the void at {end}')
        return ring, ends, place

    def test_link_without_destinations_has_no_spoke(self):
        ring, ends, place = self.check_every_line_ends_somewhere(False)
        self.assertFalse(self.near(place(ring.anchors['MD2BBB']), ends))
        self.assertFalse(self.near(place(ring.anchors['MD2DDD']), ends))
        self.assertTrue(self.near(place(ring.anchors['MD2AAA']), ends))      # counter-check: spoke with group
        self.assertTrue(self.near(place(ring.anchors['MD2CCC']), ends))

    def test_measured_only_hides_the_spoke_of_an_unmeasured_link(self):
        ring, ends, place = self.check_every_line_ends_somewhere(True)
        self.assertNotIn('MD3CA', self.tab._net.nodes)
        self.assertFalse(self.near(place(ring.anchors['MD2CCC']), ends))
        self.assertTrue(self.near(place(ring.anchors['MD2AAA']), ends))

    def test_zoomed_like_the_user(self):
        self.check_every_line_ends_somewhere(True, zoom=3.8)


if __name__ == '__main__':
    unittest.main()
