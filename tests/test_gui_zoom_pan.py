import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R71 (user 27.12. via KOORDINATION): gui/gui_classes/zoom_pan.ZoomPan - one zoom/move behaviour for the network
pictures (Lagebild, FWD schema, routing schema): zoom 1-8x in steps of 1.25 around a point that stays in place,
moving also at 100 %, fit back to 100 % centred, apply() maps the fitted positions; the keys return 'break' (the
window's own <Key> does not see them). Counter checks: no zoom past the limits, a press on an item does not drag,
a double click on an item does not reset."""
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.gui_classes.zoom_pan import ZOOM_MAX, ZOOM_MIN, ZOOM_STEP, ZoomPan


def ev(x, y, **kw):
    return SimpleNamespace(x=x, y=y, **kw)


class _Canvas:
    def focus_set(self):
        pass


class TestZoomPan(unittest.TestCase):
    def setUp(self):
        self.drawn = 0
        self.items = set()
        self.v = ZoomPan(_Canvas(), self._redraw, size=lambda: (200, 100),
                         on_item=lambda x, y: (x, y) in self.items)

    def _redraw(self):
        self.drawn += 1

    def test_constants_as_the_routing_schema(self):
        self.assertEqual((ZOOM_MIN, ZOOM_MAX, ZOOM_STEP), (1.0, 8.0, 1.25))

    def test_zoom_keeps_the_point(self):
        pos = {'a': (150.0, 30.0)}
        self.v.zoom_by(2.0, at=(150, 30))
        self.assertEqual(self.v.apply(pos, 200, 100), {'a': (150.0, 30.0)})
        self.v.zoom_by(100)
        self.assertEqual(self.v.zoom, ZOOM_MAX)
        self.v.zoom_by(0.0001)
        self.assertEqual(self.v.zoom, ZOOM_MIN)

    def test_move_at_100_percent_and_fit(self):
        self.v.press(ev(10, 10))
        self.v.drag(ev(30, 5))
        self.v.release()
        self.assertEqual((self.v.zoom, self.v.pan), (1.0, (20.0, -5.0)))
        self.assertEqual(self.v.apply({'a': (100.0, 50.0)}, 200, 100), {'a': (120.0, 45.0)})
        self.v.double(ev(10, 10))
        self.assertEqual((self.v.zoom, self.v.pan), (1.0, (0.0, 0.0)))

    def test_counter_check_items(self):
        self.items.add((10, 10))
        self.v.press(ev(10, 10))
        self.v.drag(ev(30, 5))
        self.assertEqual(self.v.pan, (0.0, 0.0))
        self.v.zoom_by(2.0)
        self.v.double(ev(10, 10))
        self.assertEqual(self.v.zoom, 2.0)

    def test_wheel(self):
        self.assertEqual(self.v.wheel(ev(100, 50, num=4, delta=0)), 'break')
        self.assertEqual(self.v.zoom, 1.25)
        self.v.wheel(ev(100, 50, num=0, delta=-120))
        self.assertEqual(self.v.zoom, 1.0)


class TestKeys(unittest.TestCase):
    def test_keys_bound_and_break(self):
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        canvas = tk.Canvas(root, width=200, height=100)
        v = ZoomPan(canvas, lambda: None)
        v.bind()
        from gui.gui_classes import zoom_pan
        for seq in zoom_pan.ZOOM_IN_KEYS + zoom_pan.ZOOM_OUT_KEYS + zoom_pan.FIT_KEYS + tuple(zoom_pan.ARROWS):
            self.assertIn('break', canvas.bind(seq), seq)       # 'break': the window's <Key> does not see it
        self.assertEqual(v._key(v.zoom_by, ZOOM_STEP), 'break')
        self.assertEqual(v.zoom, ZOOM_STEP)
        v._key(v.pan_by, 40, 0)
        v._key(v.fit)
        self.assertEqual((v.zoom, v.pan), (1.0, (0.0, 0.0)))
        self.assertEqual(canvas.bind('<KeyPress-a>'), '')        # counter check: other keys stay free


if __name__ == '__main__':
    unittest.main()
