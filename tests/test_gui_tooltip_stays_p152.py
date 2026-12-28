"""
PRIO 152 (user 28.12.): tooltips stayed on screen with the mouse elsewhere and covered the form.
gui/gui_classes/guiCL_tooltip.Tooltip - a test per cause:
(1) a click into a field gave a focus tip 0.9 s later, shown as long as the field kept the focus;
(2) a widget that became invisible without <Leave> (tab switch, withdrawn window) kept its tip;
(3) a lost <Leave> (composite ttk widgets, pointer gone fast) / (4) the pointer over another window (Alt-Tab);
(5) a focus tip stayed while the mouse moved on.
The pointer is faked (_pointer_xy), the round (_watch) is called directly: no waiting, the real mouse never moves.
"""
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock


class TestTipGoesWithItsReason(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from gui.gui_classes import guiCL_tooltip as gt
        self.gt = gt
        self.win = tk.Toplevel(self.root)
        self.win.geometry('+40+40')
        self.entry = ttk.Entry(self.win)
        self.entry.pack(padx=20, pady=20)
        self.other = ttk.Entry(self.win)
        self.other.pack()
        self.win.update()
        self.pointer = self.inside()

    def tearDown(self):
        self.win.destroy()

    def inside(self):
        e = self.entry
        return e.winfo_rootx() + e.winfo_width() // 2, e.winfo_rooty() + e.winfo_height() // 2

    def tip_of(self, **kw):
        tip = self.gt.Tooltip(self.entry, 'help', **kw)
        tip._pointer_xy = lambda: self.pointer
        # the window of this application under the pointer (a test window may lie behind others on a desktop)
        patch = mock.patch.object(self.entry, 'winfo_containing', lambda x, y: self.entry)
        patch.start()
        self.addCleanup(patch.stop)
        return tip

    def shown_by_hover(self):
        tip = self.tip_of()
        tip._schedule()
        tip._show()
        self.assertTrue(tip.is_shown())
        return tip

    def shown_by_focus(self):
        tip = self.tip_of()
        tip._schedule_focus()
        tip._show()
        self.assertTrue(tip.is_shown())
        return tip

    # (1)
    def test_click_gives_no_focus_tip(self):
        tip = self.tip_of()
        tip._pressed()                      # <ButtonPress> on the field ...
        tip._schedule_focus()               # ... then its <FocusIn>
        self.assertIsNone(tip._after)

    def test_keyboard_focus_still_gives_a_tip(self):
        tip = self.tip_of()
        tip._pressed_at = time.monotonic() - 5     # a click long ago: the focus came by Tab
        tip._schedule_focus()
        self.assertIsNotNone(tip._after)
        tip._cancel()

    # (2)
    def test_widget_hidden_without_leave(self):
        tip = self.shown_by_hover()
        self.entry.pack_forget()
        self.win.update()
        tip._watch()
        self.assertFalse(tip.is_shown())

    def test_window_withdrawn(self):
        tip = self.shown_by_hover()
        self.win.withdraw()
        self.win.update()
        tip._watch()
        self.assertFalse(tip.is_shown())

    # (3)
    def test_pointer_gone_without_leave(self):
        tip = self.shown_by_hover()
        tip._watch()
        self.assertTrue(tip.is_shown())     # the pointer still there: the tip stays
        self.pointer = (self.entry.winfo_rootx() + 400, self.entry.winfo_rooty() + 300)
        tip._watch()
        self.assertFalse(tip.is_shown())

    def test_round_runs_while_shown_and_stops_when_hidden(self):
        tip = self.shown_by_hover()
        self.assertIsNotNone(tip._watch_after)
        tip.hide()
        self.assertIsNone(tip._watch_after)

    # (4)
    def test_pointer_over_another_window(self):
        tip = self.shown_by_hover()
        with mock.patch.object(self.entry, 'winfo_containing', return_value=None):
            tip._watch()
        self.assertFalse(tip.is_shown())

    # (5)
    def test_focus_tip_goes_when_the_mouse_moves(self):
        with mock.patch.object(self.entry, 'focus_get', return_value=self.entry):
            tip = self.shown_by_focus()
            tip._watch()
            self.assertTrue(tip.is_shown())     # focus kept, mouse still: stays
            self.pointer = (self.pointer[0] + 40, self.pointer[1])
            tip._watch()
        self.assertFalse(tip.is_shown())

    def test_focus_tip_goes_with_the_focus(self):
        with mock.patch.object(self.entry, 'focus_get', return_value=self.other):
            tip = self.shown_by_focus()
            tip._watch()
        self.assertFalse(tip.is_shown())

    def test_every_tip_of_popt_has_the_round(self):
        from gui.ft.ft_rowtip import RowTip
        from gui.netmap.canvas import CanvasTip
        from gui.routing.common import HeadingTooltip
        from gui.schema.canvas import BoxTip
        for cls in (self.gt.HeadingTip, self.gt.CellTip, self.gt.TabTip, RowTip, CanvasTip, HeadingTooltip, BoxTip):
            with self.subTest(cls=cls.__name__):
                self.assertTrue(issubclass(cls, self.gt.Tooltip))
                self.assertIs(cls._watch, self.gt.Tooltip._watch)


if __name__ == '__main__':
    unittest.main()
