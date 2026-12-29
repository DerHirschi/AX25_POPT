"""R71 (user 27.12., KOORDINATION GUI-224): Routing > Network > Schema moves and zooms like the other network pictures,
with the shared gui/gui_classes/zoom_pan.ZoomPan: dragging the free canvas moves, also at 100 %; a press on a node
never drags (its click chooses it); a double click on the free canvas = 100 % centred; after a click into the
picture + - 0 and the arrows. Calls MD<n>xxx. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.gui_classes import zoom_pan as zp
from tests.display_ok import display_ok


def snap():
    peers = [dict(call=c, typ='I', enabled=True, link_state='up', quality=40, my_quality=40)
             for c in ('MD2AAA', 'MD2BBB')]
    nodes = [dict(call=call, alias='', best_quality=100, best_peer=best, hops=2,
                  routes=[dict(peer=best, quality=100, route_quality=100, lt=2)])
             for call, best in (('MD3AA', 'MD2AAA'), ('MD3BA', 'MD2BBB'))]
    return dict(status=dict(node_call='MD5ABC', alias='TESTN'), peers=peers, nodes=nodes)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSchemaZoomPan(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        for p in (mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key', return_value=None),
                  mock.patch('gui.routing.tab_network.POPT_CFG.set_guiPARM_main')):
            p.start()
            self.addCleanup(p.stop)
        from gui.routing.tab_network import NetworkTab
        self.tab = NetworkTab(self.root, SimpleNamespace(own_station_calls=lambda: ['MD5ABC'], popt=None))
        self.tab.pack(fill='both', expand=True)
        self.root.geometry('900x600')
        self.tab._views.select(1)
        self.root.update()
        self.tab.update_snapshot(snap())
        self.tab._draw_schema(force=True)
        self.root.update()
        self.c = self.tab._canvas

    def ev(self, seq, x, y):
        self.c.event_generate(seq, x=x, y=y)
        self.root.update()

    def node_point(self):
        for item in self.c.find_all():
            if any(t.startswith('n:') for t in self.c.gettags(item)):
                x0, y0, x1, y1 = self.c.bbox(item)
                x, y = (x0 + x1) // 2, (y0 + y1) // 2
                if self.tab._call_at(x, y):
                    return x, y
        self.fail('no node drawn')

    def test_shared_helper(self):
        self.assertIsInstance(self.tab._view, zp.ZoomPan)
        self.assertEqual(self.tab._zoom, zp.ZOOM_MIN)
        self.assertEqual(self.tab._call_at(2, 2), '')

    def test_drag_free_canvas_moves_also_at_100(self):
        self.ev('<ButtonPress-1>', 5, 5)
        self.ev('<B1-Motion>', 35, 25)
        self.ev('<ButtonRelease-1>', 35, 25)
        self.assertEqual(self.tab._zoom, zp.ZOOM_MIN)
        self.assertEqual(self.tab._pan, (30.0, 20.0))

    def test_press_on_a_node_never_drags(self):
        x, y = self.node_point()
        self.ev('<ButtonPress-1>', x, y)
        self.ev('<B1-Motion>', x + 40, y + 40)
        self.ev('<ButtonRelease-1>', x + 40, y + 40)
        self.assertEqual(self.tab._pan, (0.0, 0.0))

    def test_double_click_free_fits_node_not(self):
        self.tab._zoom_by(2.0)
        self.tab._view.pan_by(50, 10)
        self.assertTrue(self.c.bind('<Double-Button-1>'))         # bound (Tk cannot generate a double click)
        x, y = self.node_point()
        self.tab._view.double(SimpleNamespace(x=x, y=y))
        self.assertNotEqual(self.tab._zoom, zp.ZOOM_MIN)
        self.tab._view.double(SimpleNamespace(x=3, y=3))
        self.assertEqual((self.tab._zoom, self.tab._pan), (zp.ZOOM_MIN, (0.0, 0.0)))
        self.assertEqual(self.tab._zoom_label.cget('text'), '100 %')

    def test_keys_after_a_click_into_the_picture(self):
        self.ev('<ButtonPress-1>', 5, 5)
        self.ev('<ButtonRelease-1>', 5, 5)
        self.c.focus_force()
        self.root.update()
        self.c.event_generate('<KeyPress>', keysym='plus')
        self.root.update()
        self.assertAlmostEqual(self.tab._zoom, zp.ZOOM_STEP)
        self.assertEqual(self.tab._zoom_label.cget('text'), '125 %')
        pan = self.tab._pan
        self.c.event_generate('<KeyPress>', keysym='Left')
        self.root.update()
        self.assertEqual(self.tab._pan, (pan[0] + zp.KEY_STEP_PX, pan[1]))
        self.c.event_generate('<KeyPress>', keysym='0')
        self.root.update()
        self.assertEqual((self.tab._zoom, self.tab._pan), (zp.ZOOM_MIN, (0.0, 0.0)))

    def test_buttons_and_draw_follow_the_helper(self):
        self.tab._zoom_by(zp.ZOOM_STEP)
        self.assertEqual(self.tab._view.zoom, zp.ZOOM_STEP)
        self.tab._zoom_fit()
        self.assertEqual(self.tab._view.zoom, zp.ZOOM_MIN)


if __name__ == '__main__':
    unittest.main()
