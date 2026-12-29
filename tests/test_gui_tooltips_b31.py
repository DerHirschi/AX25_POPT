"""B31 (Lücken-Audit Gruppe B, user 29.12.: before the release): two tips had their own Toplevel without the PRIO 152
round - the status lights of the PRP admin window (gui/prp/admin/status_lights.py) and the bars of the security graph
(gui/security/widgets.py StackedBars). A lost <Leave> (tab switch, Alt-Tab, window withdrawn) let them stay over the
form. Now both are the shared Tooltip (the light) and the new AreaTip (areas of a widget); the round hides them when
their reason is gone. Counter-checks: no own Toplevel left in the two files, the round really hides."""
import inspect
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.gui_classes import guiCL_tooltip as tt


class TestSource(unittest.TestCase):
    def test_no_own_tip_window_left(self):
        from gui.prp.admin import status_lights
        from gui.security import widgets
        for module in (status_lights, widgets):
            with self.subTest(module=module.__name__):
                src = inspect.getsource(module)
                self.assertNotIn('Toplevel(', src)
                self.assertNotIn('overrideredirect', src)
        self.assertTrue(issubclass(status_lights._Tip, tt.Tooltip))
        self.assertTrue(issubclass(tt.AreaTip, tt.Tooltip))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self._destroy)
        self.root.geometry('500x300+0+0')

    def _destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def gone_after_round(self, tip, pointer):
        """ the tip is open; the pointer moves to pointer without <Leave>: the round hides it """
        self.assertTrue(tip.is_shown())
        with mock.patch.object(tip, '_pointer_xy', return_value=pointer):
            tip._watch()
        self.assertFalse(tip.is_shown())


class TestStatusLights(_Tk):
    def lights(self):
        from gui.prp.admin.status_lights import StatusLights
        fonts = SimpleNamespace(body=tkfont.nametofont('TkDefaultFont'), small=tkfont.nametofont('TkSmallCaptionFont'))
        lights = StatusLights(self.root, fonts)
        lights.pack()
        self.root.update()
        return lights

    def test_text_set_shown_and_hidden_by_the_round(self):
        lights = self.lights()
        name = next(iter(lights._lights))
        lights.set(name, 'ready', tip='Verbunden mit MD2XYZ')
        tip = lights._lights[name].tip
        self.assertEqual(tip.text, 'Verbunden mit MD2XYZ')
        tip._show()
        self.assertEqual(tip._label.cget('text'), 'Verbunden mit MD2XYZ')
        lights.set(name, 'ready', tip='Getrennt')
        self.assertEqual(tip._label.cget('text'), 'Getrennt')          # an open tip shows the new text
        self.gone_after_round(tip, (-100, -100))

    def test_hidden_when_the_window_goes(self):
        lights = self.lights()
        name = next(iter(lights._lights))
        lights.set(name, 'air', tip='Sendet')
        tip = lights._lights[name].tip
        tip._show()
        self.root.withdraw()
        self.root.update()
        tip._watch()
        self.assertFalse(tip.is_shown())

    def test_no_text_no_tip(self):
        lights = self.lights()
        tip = lights._lights[next(iter(lights._lights))].tip
        tip._show()
        self.assertFalse(tip.is_shown())


class TestAreaTip(_Tk):
    def test_area_text_moves_and_the_round(self):
        canvas = tk.Canvas(self.root, width=300, height=100)
        canvas.pack()
        self.root.update()
        tip = tt.AreaTip(canvas, lambda x, y: x // 100 if y < 50 else None, lambda key: f'bar {key}', delay=0)
        tip._motion(SimpleNamespace(x=150, y=10))
        self.assertEqual(tip.text, 'bar 1')
        tip._show()
        self.assertEqual(tip._label.cget('text'), 'bar 1')
        tip._motion(SimpleNamespace(x=250, y=10))
        self.assertFalse(tip.is_shown())                              # another bar: the old tip goes
        self.assertEqual(tip.text, 'bar 2')
        tip._motion(SimpleNamespace(x=250, y=80))
        self.assertEqual(tip.text, '')                                # outside every area
        tip._motion(SimpleNamespace(x=50, y=10))
        tip._show()
        self.gone_after_round(tip, (canvas.winfo_rootx() + 600, canvas.winfo_rooty() + 10))

    def test_security_bars(self):
        from gui.security.widgets import StackedBars
        bars = StackedBars(self.root, tooltip=lambda b: f"t={b['t']}")
        bars.pack(fill='x')
        bars.set_data([{'t': n, 'groups': {}, 'bans': 0, 'current': False} for n in range(6)])
        self.root.update()
        width, _h, slot = bars._geometry()
        x = int(bars.PAD_L + slot * 2.5)
        self.assertEqual(bars._bar_at(x, 10), 2)
        self.assertIsNone(bars._bar_at(bars.PAD_L - 5, 10))
        self.assertIsNone(bars._bar_at(int(bars.PAD_L + slot * 7), 10))
        bars._tip._motion(SimpleNamespace(x=x, y=10))
        self.assertEqual(bars._tip.text, 't=2')
        bars._tip._show()
        self.assertTrue(bars._tip.is_shown())
        self.gone_after_round(bars._tip, (-100, -100))


if __name__ == '__main__':
    unittest.main()
