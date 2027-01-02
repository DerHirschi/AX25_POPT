import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R83-2 D7 (KOORDINATION>CORE, P176 TestValuesRoleViewer1.test_window_PortStat): the statistics window without a
statistics source (a remote viewer / operator: GCV-31, no hub, model None) - the buttons of its bar read
self.model.<method> in their lambda BEFORE _call checked the model: 'NoneType' object has no attribute 'back'
(Tk callback exception). Now _call gets the method's name. Every button, radio button and the compare box of the
window, without a model: no callback exception; with a model the names still reach it. Counter-check: red on the
code before (the lambdas). Geometry-free, under xvfb.
"""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain import ui_access


class TestNoModel(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        p = mock.patch.object(ui_access, '_MAIN_CLIENT', [NS(query_names=frozenset({'channels'}))])
        p.start()
        self.addCleanup(p.stop)

    def open(self):
        from gui.plots.statistic import window as sw
        rw = NS(main_win=self.root, toplevel_manager=NS(), get_ui_client=lambda: None, ui_client=None)
        with mock.patch.object(sw, 'get_facade_hub', lambda r: None):
            win = sw.StatWindow(rw)
        self.addCleanup(win.destroy_win)
        return win

    def widgets(self, widget):
        for child in widget.winfo_children():
            yield child
            yield from self.widgets(child)

    def test_every_control_without_model(self):
        win = self.open()
        self.assertIsNone(win.model)
        buttons = [w for w in self.widgets(win) if isinstance(w, (ttk.Button, ttk.Radiobutton, ttk.Checkbutton))]
        self.assertGreaterEqual(len(buttons), 10)       # 5 periods, earlier, later, back, reload, resolutions
        for widget in buttons:
            widget.state(['!disabled'])
            widget.invoke()
            self.root.update()
        boxes = [w for w in self.widgets(win) if isinstance(w, ttk.Combobox)]
        self.assertTrue(boxes)
        for box in boxes:
            box.event_generate('<<ComboboxSelected>>')
            self.root.update()
        self.assertEqual([], [repr(e) for e in self.errors])

    def test_names_reach_the_model(self):
        win = self.open()
        win.model = mock.MagicMock()
        win._back_btn.invoke()
        win._earlier_btn.invoke()
        win._later_btn.invoke()
        self.root.update()
        win.model.back.assert_called_once_with()
        self.assertEqual([c.args for c in win.model.shift.call_args_list], [(-1,), (1,)])
        self.assertEqual([], [repr(e) for e in self.errors])


if __name__ == '__main__':
    unittest.main()
