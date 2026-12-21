"""PRIO 67 stage 1: base menu on every table, keyboard, object menus (DEV-GUI)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk
from tkinter import ttk

from gui.gui_classes import guiCL_row_menu as rm
from gui.gui_classes.guiCL_object_menu import ObjectMenu
from gui.gui_classes.row_menu_model import BASE_ENTRIES, object_lines, resolve, with_base


class TestModel(unittest.TestCase):
    def test_with_base_appends_after_owner_entries(self):
        own = [('copy', 'rm_copy_call', 'call')]
        self.assertEqual(with_base(own), own + list(BASE_ENTRIES))

    def test_with_base_no_second_copy_rows(self):
        out = with_base([('copy_rows', 'mine')])
        self.assertEqual([e[0] for e in out].count('copy_rows'), 1)
        self.assertIn(('copy_cell', 'rm_copy_cell'), out)

    def test_copy_cell_uses_column_under_mouse(self):
        lines = resolve([('copy_cell', 'k')], {'a': 'MD1ABC', 'b': '10093', '#col': 'b'}, str)
        self.assertEqual(lines, [('copy', 'k', True, '10093')])

    def test_copy_cell_empty_is_grey(self):
        lines = resolve([('copy_cell', 'k')], {'a': '-', '#col': 'a'}, str)
        self.assertFalse(lines[0][2])

    def test_base_menu_starts_without_separator(self):
        lines = resolve(with_base([]), {'a': 'x', '#col': 'a'}, str, [['x']])
        self.assertEqual([ln[0] for ln in lines], ['copy', 'copy'])

    def test_object_lines(self):
        done = []
        lines = object_lines([('sep',), ('action', 'open', lambda: done.append(1)), ('sep',), ('sep',),
                              ('copy', 'copy', ''), ('cascade', 'sub', [('action', 'x', None)]),
                              ('action', 'off', print, False), ('sep',)], str.upper)
        self.assertEqual([(k, lab, en) for k, lab, en, _p in lines],
                         [('action', 'OPEN', True), ('sep', '', False), ('copy', 'COPY', False),
                          ('cascade', 'SUB', True), ('action', 'OFF', False)])
        self.assertFalse(lines[3][3][0][2])          # an action without callback is grey in the sub menu

    def test_object_lines_unknown_kind(self):
        with self.assertRaises(ValueError):
            object_lines([('delete', 'x', print)], str)


class TestTk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('no display')
        cls.root.withdraw()
        rm.install(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.top = tk.Toplevel(self.root)
        self.top.geometry('400x200+0+0')

    def tearDown(self):
        self.top.destroy()

    def _tree(self):
        tree = ttk.Treeview(self.top, columns=('call', 'port'), show='headings')
        tree.heading('call', text='Call')
        tree.heading('port', text='Port')
        tree.column('call', width=150)
        tree.column('port', width=150)
        tree.pack(fill='both', expand=True)
        tree.insert('', 'end', iid='r1', values=('MD1ABC', '10093'))
        tree.insert('', 'end', iid='r2', values=('MD1DEF', '10094'))
        self.top.update()
        return tree

    def test_install_binds_class_once(self):
        before = self.root.bind_class('Treeview', '<Button-3>')
        rm.install(self.root)
        self.assertTrue(before)
        self.assertEqual(self.root.bind_class('Treeview', '<Button-3>'), before)

    def test_plain_tree_gets_base_menu(self):
        tree = self._tree()
        menu = rm.menu_of(tree)
        self.assertIsNotNone(menu)
        self.assertFalse(menu.bound)
        x = tree.bbox('r1', 'port')[0] + 5
        self.assertEqual(menu.column_at(x), 'port')
        lines = menu.lines('r1', menu.column_at(x))
        self.assertEqual([(lab, text) for _k, lab, _e, text in lines],
                         [(rm._tr('rm_copy_cell'), '10093'), (rm._tr('rm_copy_rows'), 'MD1ABC\t10093')])

    def test_selection_unchanged_and_rows_of_selection(self):
        tree = self._tree()
        tree.selection_set(('r1', 'r2'))
        lines = rm.menu_of(tree).lines('r2')
        self.assertEqual(lines[-1][3], 'MD1ABC\t10093\nMD1DEF\t10094')
        self.assertEqual(tree.selection(), ('r1', 'r2'))

    def test_owner_entries_first(self):
        tree = self._tree()
        menu = rm.RowMenu(tree, [('copy', 'rm_copy_call', 'call')], str)
        self.assertTrue(menu.bound)
        self.assertIs(rm.menu_of(tree), menu)
        self.assertEqual([lab for _k, lab, _e, _p in menu.lines('r1', 'port')],
                         ['rm_copy_call', '', 'rm_copy_cell', 'rm_copy_rows'])      # '' = separator

    def test_switch_off_and_own_binding(self):
        tree = self._tree()
        rm.no_row_menu(tree)
        self.assertIsNone(rm.menu_of(tree))
        other = self._tree()
        other.bind('<Button-3>', lambda _e: 'break')
        self.assertIsNone(rm.menu_of(other))

    def test_key_row(self):
        tree = self._tree()
        menu = rm.menu_of(tree)
        self.assertEqual(menu.key_row(), 'r1')
        tree.focus('r2')
        self.assertEqual(menu.key_row(), 'r2')
        tree.delete('r1', 'r2')
        self.assertIsNone(menu.popup_key())

    def test_window_shift_f10_wins(self):
        tree = self._tree()
        self.top.bind('<Shift-F10>', lambda _e: None)
        event = tk.Event()
        event.widget, event.keysym = tree, 'F10'
        self.assertIsNone(rm._class_key(event))

    def test_object_menu_build_and_copy(self):
        frame = ttk.Frame(self.top)
        calls = []
        menu = ObjectMenu(frame, lambda target: [('action', 'go', lambda: calls.append(target)),
                                                 ('copy', 'copy', 'MD1ABC'),
                                                 ('cascade', 'sub', [('action', 'F1', lambda: calls.append('F1'))])],
                          str, bind=False)
        built = menu.build('box')
        self.assertEqual(built.index('end'), 2)
        built.invoke(0)
        built.invoke(1)
        self.assertEqual(calls, ['box'])
        self.assertEqual(frame.clipboard_get(), 'MD1ABC')
        menu.build('box')                   # a second build replaces the sub menu, it does not pile up
        self.assertEqual(len([w for w in built.winfo_children()]), 1)
        self.assertEqual(frame.bind('<Button-3>'), '')

    def test_object_menu_binds_widget(self):
        text = tk.Text(self.top)
        ObjectMenu(text, lambda _t: [('action', 'x', print)], str)
        self.assertTrue(text.bind('<Button-3>'))


if __name__ == '__main__':
    unittest.main()
