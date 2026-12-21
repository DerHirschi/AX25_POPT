"""PRIO 40: shared tooltip and '?' help button (gui/gui_classes/guiCL_tooltip.py, tooltip_model.py)."""
import tkinter as tk
from tkinter import ttk
import unittest

from gui.gui_classes import tooltip_model as tm

REF = {
    'obs_init': {'short': ('Startwert der Lebensdauer.', 'Initial obsolescence count.'),
                 'long': ('Wie oft ein Eintrag ohne neue Meldung bleibt.', 'How often an entry survives.'),
                 'range': (1, 255), 'default': 6},
    'interval': {'short': ('Abstand der Rundsendungen.', 'Broadcast interval.'), 'unit': 's',
                 'range': (60.0, 3600.0), 'default': 1800},
    'plain': {'short': 'Only text'},
}


class TestTooltipModel(unittest.TestCase):
    def test_position_below_and_clamped(self):
        self.assertEqual(tm.tip_position(100, 100, 20, 200, 40, 1920, 1080), (112, 124))
        x, _y = tm.tip_position(1900, 100, 20, 200, 40, 1920, 1080)          # right edge
        self.assertEqual(x, 1920 - 200 - tm.MARGIN)
        _x, y = tm.tip_position(100, 1050, 20, 200, 40, 1920, 1080)          # no room below -> above
        self.assertEqual(y, 1050 - 40 - tm.OFFSET_Y)
        self.assertEqual(tm.tip_position(-50, -50, 0, 10, 10, 100, 100), (tm.MARGIN, tm.MARGIN))

    def test_pick_language(self):
        self.assertEqual(tm.pick(('Hallo', 'Hello'), 'DE'), 'Hallo')
        self.assertEqual(tm.pick(('Hallo', 'Hello'), 'FR'), 'Hello')         # other languages: EN
        self.assertEqual(tm.pick(('Hallo', ''), 'EN'), 'Hallo')
        self.assertEqual(tm.pick('plain', 'DE'), 'plain')
        self.assertEqual(tm.pick(None, 'DE'), '')

    def test_help_texts(self):
        short, long_text = tm.help_texts(REF, 'obs_init', 'DE')
        self.assertEqual(short, 'Startwert der Lebensdauer.')
        self.assertEqual(long_text, 'Wie oft ein Eintrag ohne neue Meldung bleibt.\n\nBereich 1–255 · Vorgabe 6')
        short, long_text = tm.help_texts(REF, 'interval', 'EN')
        self.assertEqual(long_text, 'Broadcast interval.\n\nRange 60–3600 s · Default 1800 s')
        self.assertEqual(tm.help_texts(REF, 'plain', 'DE'), ('Only text', 'Only text'))
        self.assertEqual(tm.help_texts(REF, 'missing', 'DE'), ('', ''))
        self.assertEqual(tm.help_texts(None, 'x', 'DE'), ('', ''))


class TestTooltipWidgets(unittest.TestCase):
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
        self.entry.pack()
        self.win.update()

    def tearDown(self):
        self.win.destroy()

    def test_show_hide_and_live_text(self):
        tip = self.gt.Tooltip(self.entry, 'first', delay=1)
        tip._show()
        self.assertTrue(tip.is_shown())
        tip.set_text('second')
        self.assertEqual(tip._label.cget('text'), 'second')
        tip._hide()
        self.assertFalse(tip.is_shown())

    def test_callable_and_empty_text(self):
        value = ['']
        tip = self.gt.Tooltip(self.entry, lambda: value[0])
        tip._show()
        self.assertFalse(tip.is_shown())                    # nothing to say: no window
        value[0] = 'now'
        tip._show()
        self.assertTrue(tip.is_shown())
        tip.hide()

    def test_keyboard_focus_schedules_and_escape_hides(self):
        tip = self.gt.Tooltip(self.entry, 'help')
        tip._schedule_focus()
        self.assertIsNotNone(tip._after)
        tip._show()
        tip._hide(None)                                      # what <Escape> / <FocusOut> call
        self.assertFalse(tip.is_shown())
        self.assertIsNone(tip._after)

    def test_widget_destroyed_closes_tip(self):
        tip = self.gt.Tooltip(self.entry, 'help')
        tip._show()
        tip_win = tip._tip
        self.entry.destroy()
        self.win.update()
        self.assertFalse(tip.is_shown())
        self.assertFalse(tip_win.winfo_exists())

    def test_help_button_one_window_and_close(self):
        btn = self.gt.HelpButton(self.win, 'long help', title='Hilfe', tip='short')
        btn.pack()
        btn.invoke()
        self.assertTrue(btn.is_open())
        first = btn._win
        btn.open()                                           # second open: same window
        self.assertIs(btn._win, first)
        btn.invoke()                                         # toggle closes
        self.assertFalse(btn.is_open())
        btn.open()
        btn.destroy()                                        # closing the owner closes the help
        self.assertFalse(btn.is_open())

    def test_attach_help(self):
        bar = ttk.Frame(self.win)
        bar.pack()
        tip, btn = self.gt.attach_help(self.entry, REF, 'obs_init', 'DE', help_parent=bar)
        self.assertEqual(tip.text, 'Startwert der Lebensdauer.')
        self.assertIn('Vorgabe 6', btn.help_text)
        tip, btn = self.gt.attach_help(self.entry, REF, 'plain', 'DE', help_parent=bar)
        self.assertIsNotNone(tip)
        self.assertIsNone(btn)                               # nothing more than the tooltip
        self.assertEqual(self.gt.attach_help(self.entry, REF, 'missing', 'DE'), (None, None))

    def test_attach_texts(self):
        bar = ttk.Frame(self.win)
        bar.pack()
        tip, btn = self.gt.attach_texts(self.entry, 'kurz', 'lang und ausführlich', help_parent=bar)
        self.assertEqual((tip.text, btn.help_text), ('kurz', 'lang und ausführlich'))
        self.assertEqual(self.gt.attach_texts(self.entry, '', ''), (None, None))

    def test_heading_tip_follows_the_column(self):
        from types import SimpleNamespace
        tree = ttk.Treeview(self.win, columns=('a', 'b'), show='headings', height=2)
        for col in ('a', 'b'):
            tree.heading(col, text=col.upper())
            tree.column(col, width=80)
        tree.pack()
        self.win.update()
        tip = self.gt.HeadingTip(tree, lambda col: {'a': 'help A'}.get(col, ''), delay=1)
        tip._motion(SimpleNamespace(x=20, y=5))                  # heading of column a
        self.assertEqual(tip.text, 'help A')
        self.assertIsNotNone(tip._after)
        tip._show()
        self.assertTrue(tip.is_shown())
        tip._motion(SimpleNamespace(x=120, y=5))                 # column b: other text, here none
        self.assertFalse(tip.is_shown())
        self.assertEqual(tip.text, '')
        tip._motion(SimpleNamespace(x=20, y=40))                 # body, not the heading
        self.assertIsNone(tip._col)

    def test_routing_common_uses_the_shared_tooltip(self):
        from gui.routing import common
        self.assertIs(common.Tooltip, self.gt.Tooltip)


if __name__ == '__main__':
    unittest.main()
