import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""RM1: right-click menus on table rows - Tk-free model, Tk helper (selection unchanged, clipboard),
monitor filter 'only this call', user DB fallback to the call without SSID."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.gui_classes import row_menu_model as rm
from gui.gui_classes.guiCL_row_menu import RowMenu, open_userdb
from gui.guiMain.mon_filter_model import only_call_config, default_config, MonitorFilter
from cfg.string_tab import STR_TABLE

TR = {'c': 'Copy call', 'r': 'Copy rows', 'u': 'Open', 'v': 'Copy via'}.get


class TestModel(unittest.TestCase):
    def test_resolve(self):
        cb = mock.Mock()
        entries = (('sep',), ('copy', 'c', 'call'), ('copy', 'v', 'via'), ('sep',), ('sep',),
                   ('copy_rows', 'r'), ('action', 'u', cb, 'call'), ('sep',))
        lines = rm.resolve(entries, {'call': 'MD1TES-2', 'via': ''}, TR, [['MD1TES-2', '']])
        self.assertEqual([(k, lbl, en) for k, lbl, en, _p in lines],
                         [('copy', 'Copy call', True), ('copy', 'Copy via', False), ('sep', '', False),
                          ('copy', 'Copy rows', True), ('action', 'Open', True)])
        self.assertEqual(lines[0][3], 'MD1TES-2')
        self.assertEqual(lines[3][3], 'MD1TES-2\t')
        self.assertEqual(lines[4][3], (cb, 'MD1TES-2'))

    def test_empty_values(self):
        for v in ('', '-', '--', None, '  ', 'None'):
            self.assertTrue(rm.is_empty(v), v)
        self.assertFalse(rm.is_empty(0))
        lines = rm.resolve((('action', 'u', mock.Mock(), 'call'),), {'call': '-'}, TR)
        self.assertFalse(lines[0][2])

    def test_transform_and_condition(self):
        self.assertEqual(rm.call_from_shown('ALIAS:MD1TES-7 *'), 'MD1TES-7')
        self.assertEqual(rm.call_from_shown(''), '')
        lines = rm.resolve((('copy', 'c', 'node', rm.call_from_shown),
                            ('action', 'u', mock.Mock(), '#iid', lambda v: v['#iid'] == 'A')),
                           {'node': 'X:MD1TES', '#iid': 'B'}, TR)
        self.assertEqual(lines[0][3], 'MD1TES')
        self.assertFalse(lines[1][2])

    def test_texts(self):
        self.assertEqual(rm.rows_text([['a', 1], ['b', None]]), 'a\t1\nb\t')
        self.assertEqual(rm.base_call('md1tes-12*'), 'MD1TES')
        with self.assertRaises(ValueError):
            rm.resolve((('send', 'x'),), {}, TR)


class TestFilter(unittest.TestCase):
    def test_only_call_keeps_other_parts(self):
        cfg = default_config()
        cfg['ctl'] = {'mode': 'hide', 'types': ['S']}
        new = only_call_config(cfg, 'md1tes-2*')
        self.assertTrue(new['enabled'])
        self.assertEqual(new['calls'], {'mode': 'show', 'patterns': ['MD1TES-2'], 'fields': ['from', 'to', 'via']})
        self.assertEqual(new['ctl'], {'mode': 'hide', 'types': ['S']})
        self.assertTrue(MonitorFilter(new).active)
        self.assertEqual(only_call_config(cfg, ''), only_call_config(cfg, '  '))


class TestTk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.tree = ttk.Treeview(self.root, columns=('call', 'via', 'ip'), displaycolumns=('call', 'via'))
        for i, (call, via) in enumerate((('MD1TES', 'TEST01'), ('MD2XYZ-1', ''), ('MD3ABC', 'TEST02'))):
            self.tree.insert('', 'end', iid=f'r{i}', values=(call, via, '10.0.0.x'))
        self.opened = []
        self.menu = RowMenu(self.tree, (('copy', 'c', 'call'), ('copy', 'v', 'via'), ('copy_rows', 'r'),
                                        ('sep',), ('action', 'u', self.opened.append, 'call')), TR)

    def tearDown(self):
        self.root.destroy()

    def test_selection_unchanged_and_single_row(self):
        self.tree.selection_set('r2')
        menu = self.menu.build('r0')
        self.assertEqual(self.tree.selection(), ('r2',))
        self.assertEqual(menu.entrycget(0, 'label'), 'Copy call')
        menu.invoke(0)
        self.assertEqual(self.root.clipboard_get(), 'MD1TES')
        menu.invoke(2)
        self.assertEqual(self.root.clipboard_get(), 'MD1TES\tTEST01')        # shown columns only (no ip)
        menu.invoke(4)
        self.assertEqual(self.opened, ['MD1TES'])
        self.assertEqual(self.tree.selection(), ('r2',))

    def test_rows_of_multi_selection(self):
        self.tree.selection_set(('r2', 'r0'))
        lines = self.menu.lines('r2')
        self.assertEqual(lines[2][3], 'MD1TES\tTEST01\nMD3ABC\tTEST02')      # in table order
        self.assertFalse(self.menu.lines('r1')[1][2])                       # empty via: disabled
        self.assertEqual(self.menu.lines('r1')[2][3], 'MD2XYZ-1\t')          # row not selected: only itself

    def test_popup_needs_a_row(self):
        ev = SimpleNamespace(y=10000, x_root=0, y_root=0)
        self.assertIsNone(self.menu._popup(ev))

    def test_open_userdb(self):
        tm = mock.Mock()
        open_userdb(SimpleNamespace(toplevel_manager=tm), ' md1tes-2* ')
        tm.open_user_db_win.assert_called_once_with(ent_key='MD1TES-2')
        open_userdb(SimpleNamespace(toplevel_manager=tm), '')
        self.assertEqual(tm.open_user_db_win.call_count, 1)


class TestUserDbFallback(unittest.TestCase):
    def test_select_without_ssid(self):
        from gui.UserDB.guiUserDB import UserDB
        ent = object()
        db = {'MD1XYZ': ent}            # Fern-S2 order 7: the window asks the facade (keys, get_entry)
        fake = SimpleNamespace(_user_db=SimpleNamespace(keys=lambda: list(db), get_entry=db.get), current_ent=None,
                               _set_var_to_ent=mock.Mock(), _show_unknown_call=mock.Mock())
        fake._clean_ent = lambda: setattr(fake, 'current_ent', None)       # P149: a call without entry
        UserDB._select_entry_fm_key(fake, 'MD1XYZ-2')
        self.assertIs(fake.current_ent, ent)
        fake.current_ent = None
        UserDB._select_entry_fm_key(fake, 'MD9XXX-1')
        self.assertIsNone(fake.current_ent)


class TestSideFrameActions(unittest.TestCase):
    def test_goto_channel(self):
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame as Side
        root = mock.Mock()
        fake = SimpleNamespace(_root_class=root)
        Side._rm_goto_channel(fake, '3')
        root.switch_channel.assert_called_once_with(3)
        for bad in ('', '0', 'x', None):
            Side._rm_goto_channel(fake, bad)
        self.assertEqual(root.switch_channel.call_count, 1)
        kind, label, cb, col, _known = Side._rm_userdb(SimpleNamespace(_root_class=root), 'call')     # P149: + known
        self.assertEqual((kind, label, col), ('action', 'rm_open_userdb', 'call'))
        cb('MD1TES')
        root.toplevel_manager.open_user_db_win.assert_called_once_with(ent_key='MD1TES')


class TestStrings(unittest.TestCase):
    def test_rm_texts(self):
        keys = [k for k in STR_TABLE if k.startswith('rm_')]
        self.assertGreaterEqual(len(keys), 14)
        for key in keys:
            self.assertEqual(len(STR_TABLE[key]), 11, key)
            self.assertTrue(all(STR_TABLE[key]), key)


if __name__ == '__main__':
    unittest.main()
