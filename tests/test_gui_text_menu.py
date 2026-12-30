"""KOORDINATION>GUI-92 round 1: Cut/Copy/Paste/Select all on every text field and entry line
(gui/gui_classes/text_menu_model.py, guiCL_text_menu.py) and the fixes in the old ContextMenu."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from gui.gui_classes import text_menu_model as tm
from tests.display_ok import display_ok


class TestModel(unittest.TestCase):
    def _actions(self, ents):
        return [(e[0], e[2]) if e else None for e in ents]

    def test_editable_field(self):
        ents = tm.entries(editable=True, has_selection=True, can_paste=False)
        self.assertEqual(self._actions(ents), [('cut', True), ('copy', True), ('paste', False), None,
                                               ('select_all', True)])
        self.assertEqual(ents[0][3], 'Ctrl+X')
        self.assertEqual(tm.entries(True, False, True, aqua=True)[2][3], 'Cmd+V')

    def test_read_only_field_only_copies(self):
        ents = tm.entries(editable=False, has_selection=False, can_paste=True, has_text=False)
        self.assertEqual(self._actions(ents), [('copy', False), None, ('select_all', False)])

    def test_label_keys_exist(self):
        from cfg.string_tab import STR_TABLE
        for key in tm.LABEL_KEYS.values():
            self.assertIn(key, STR_TABLE)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestTk(unittest.TestCase):
    def setUp(self):
        from gui.gui_classes import guiCL_text_menu as m
        from gui.gui_classes.guiCL_row_menu import mouse_buttons
        self.m = m
        self.root = tk.Tk()
        m.install(self.root)
        # GUI-2-167 (Mac): aqua shows Cmd+ on purpose, its right button is mouse_buttons()[0] (Tk 8.6: Button-2)
        self.aqua = self.root.tk.call('tk', 'windowingsystem') == 'aqua'
        self.right = mouse_buttons(self.root)[0]

    def acc(self, action):
        return tm.accelerator(action, self.aqua)

    def tearDown(self):
        self.root.destroy()

    def _labels(self, menu):
        ret = []
        for i in range(menu.index('end') + 1):
            if menu.type(i) == 'command':
                ret.append((menu.entrycget(i, 'accelerator'), menu.entrycget(i, 'state')))
        return ret

    def test_entry_menu_and_actions(self):
        ent = ttk.Entry(self.root)
        ent.pack()
        ent.insert(0, 'MD2XYZ')
        self.root.update()
        self.root.clipboard_clear()
        menu = self.m.build(ent)
        self.assertEqual(self._labels(menu), [(self.acc(tm.CUT), 'disabled'), (self.acc(tm.COPY), 'disabled'),
                                              (self.acc(tm.PASTE), 'disabled'), (self.acc(tm.SELECT_ALL), 'normal')])
        self.m.run(ent, tm.SELECT_ALL)
        self.assertTrue(ent.selection_present())
        self.m.run(ent, tm.COPY)
        self.assertEqual(self.root.clipboard_get(), 'MD2XYZ')
        self.assertEqual(self._labels(self.m.build(ent))[2], (self.acc(tm.PASTE), 'normal'))
        self.m.run(ent, tm.CUT)
        self.assertEqual(ent.get(), '')
        self.m.run(ent, tm.PASTE)
        self.assertEqual(ent.get(), 'MD2XYZ')

    def test_disabled_text_copies(self):
        txt = tk.Text(self.root)
        txt.pack()
        txt.insert('1.0', 'Monitor line')
        txt.configure(state='disabled')
        self.m.run(txt, tm.SELECT_ALL)
        menu = self.m.build(txt)
        self.assertEqual(self._labels(menu), [(self.acc(tm.COPY), 'normal'), (self.acc(tm.SELECT_ALL), 'normal')])
        self.m.run(txt, tm.COPY)
        self.assertEqual(self.root.clipboard_get(), 'Monitor line')

    def test_ctrl_a_selects_the_focused_field(self):
        txt = tk.Text(self.root)
        txt.pack()
        txt.insert('1.0', 'line 1\nline 2')
        hits = []
        self.root.bind('<Control-a>', lambda e: hits.append(1))         # like the main window
        txt.focus_force()
        self.root.update()
        txt.event_generate('<Command-a>' if self.aqua else '<Control-a>')     # aqua: Cmd+A (Ctrl+A: line start)
        self.root.update()
        self.assertEqual(txt.get(tk.SEL_FIRST, tk.SEL_LAST), 'line 1\nline 2')
        self.assertEqual(hits, [])                                       # the field took it

    def test_own_menu_wins(self):
        from gui.gui_classes.guiRightClick_Menu import ContextMenu
        txt = tk.Text(self.root)
        self.assertFalse(self.m.own_menu(txt))
        ContextMenu(txt)
        self.assertTrue(self.m.own_menu(txt))
        ev = SimpleNamespace(widget=txt, x_root=0, y_root=0)
        self.assertIsNone(self.m._popup(ev))
        self.assertIsNone(getattr(txt, self.m._MENU_ATTR, None))         # no second menu built

    def test_one_menu_per_widget(self):
        ent = tk.Entry(self.root)
        first = self.m.build(ent)
        self.m.build(ent)
        self.assertFalse(first.winfo_exists())

    def test_install_once(self):
        self.m.install(self.root)
        script = self.root.bind_class('Text', self.right)
        self.assertEqual(script.count('_popup'), 1)                     # bound once


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestOldContextMenu(unittest.TestCase):
    """The three faults of the old menu (round 1 of GUI-92)."""

    def setUp(self):
        self.root = tk.Tk()

    def tearDown(self):
        self.root.destroy()

    def test_no_root_bindings_no_menu_bar_lock_add(self):
        from gui.gui_classes.guiRightClick_Menu import ContextMenu
        from gui.gui_classes.guiCL_row_menu import mouse_buttons
        right = mouse_buttons(self.root)[0]                              # GUI-2-167: the right button of this Tk
        bar = tk.Menu(self.root)
        bar.add_command(label='File')
        self.root.configure(menu=bar)
        self.root.bind('<Button-1>', lambda e: None)
        self.root.bind('<FocusOut>', lambda e: None)
        txt = tk.Text(self.root)
        txt.bind(right, lambda e: None)                                 # a binding of the window itself
        menu = ContextMenu(txt)
        menu.add_item('x', lambda: None)
        before = txt.bind(right)
        self.assertIn('\n', before.strip())                              # added, not replaced
        menu._menu.tk_popup = lambda x, y: self.assertEqual(bar.entrycget(0, 'state'), 'normal')
        menu._show(SimpleNamespace(x_root=0, y_root=0))
        menu._menu.invoke(0)
        self.assertTrue(self.root.bind('<Button-1>'))                   # left alone
        self.assertTrue(self.root.bind('<FocusOut>'))
        self.assertEqual(bar.entrycget(0, 'state'), 'normal')
        self.assertFalse(menu.is_menu_active)


if __name__ == '__main__':
    unittest.main()
