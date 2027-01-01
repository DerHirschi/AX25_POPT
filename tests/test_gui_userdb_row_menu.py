"""
PRIO 67 stage 2 (N5): the right-click menus of the user DB window and its overview only open, show and copy -
no "delete selected" any more. Deleting is the button with its question, also for several selected entries.
Invented calls MD<n>xxx only.
"""
import os
import unittest
from unittest import mock

import tkinter as tk
from tkinter import ttk

import gui.UserDB.guiUserDB as gudb
import gui.UserDB.guiUserDBoverview as gov

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SourceTest(unittest.TestCase):

    def test_no_delete_in_menus(self):
        for rel in ('gui/UserDB/guiUserDB.py', 'gui/UserDB/guiUserDBoverview.py'):
            with open(os.path.join(HERE, rel), encoding='utf-8') as f:
                src = f.read()
            with self.subTest(rel=rel):
                self.assertNotIn('delete_selected', src)
                self.assertNotIn('ContextMenu', src)
                self.assertNotIn('_del_menu_cmd', src)


class MenuTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('no display')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _owner(self, columns):
        owner = mock.Mock()
        owner._getTabStr = lambda key: key
        owner._root_win = mock.Mock()
        owner._tree = ttk.Treeview(self.root, columns=columns, show='headings')
        self.addCleanup(owner._tree.destroy)
        return owner

    @staticmethod
    def _labels(menu, iid, col):
        return [(label, enabled, payload) for kind, label, enabled, payload in menu.lines(iid, col)
                if kind != 'sep']

    def test_userdb_window(self):
        owner = self._owner(('call',))
        iid = owner._tree.insert('', tk.END, values=('MD1ABC-7',))
        gudb.UserDB._init_RClick_menu(owner)
        lines = self._labels(owner._row_menu, iid, 'call')
        keys = [ln[0] for ln in lines]
        self.assertEqual(keys[0], 'sm_menu')
        self.assertTrue(all('del' not in k for k in keys))
        callback, value = lines[0][2]
        callback(value)
        owner._root_win.toplevel_manager.open_station_monitor.assert_called_once_with('MD1ABC-7')
        self.assertEqual(owner._tree.selection(), ())              # a right click does not select

    def test_overview(self):
        owner = self._owner(('uDB_call', 'uDB_sysop'))
        iid = owner._tree.insert('', tk.END, values=('MD2XYZ', 'Otto'))
        gov.UserDBtreeview._init_RClick_menu(owner)
        lines = self._labels(owner._row_menu, iid, 'uDB_sysop')
        keys = [ln[0] for ln in lines]
        self.assertEqual(keys[:2], ['rm_open_userdb', 'sm_menu'])
        self.assertIn('cm_connect', keys)                           # PRIO 149 stage 2: connect, route behind
        self.assertIn('cm_show_route', keys)
        self.assertTrue(all('del' not in k for k in keys))
        callback, value = lines[0][2]                               # the row under the mouse, not the selection
        callback(value)
        owner._root_win.toplevel_manager.open_user_db_win.assert_called_once_with(ent_key='MD2XYZ')


class DeleteButtonTest(unittest.TestCase):

    def _win(self, selected, current='MD1ABC'):
        win = mock.Mock()
        win._selected = list(selected)
        win._tree_keys = lambda: list(selected)         # R47 U1: the delete reads the tree selection live
        win.current_ent = mock.Mock(call_str=current) if current else None
        win._getTabStr = lambda key: key + ' {}'
        win._del_selected = lambda: gudb.UserDB._del_selected(win)
        win._send_delete = lambda calls: gudb.UserDB._send_delete(win, calls)     # R81: the answer is followed
        win._tree_rows = lambda: list(selected)
        return win

    def test_several_selected_one_question(self):
        win = self._win(['MD1ABC', 'MD2XYZ', 'MD3QQQ'])
        with mock.patch.object(gudb, 'AskMsg', return_value=True) as ask:
            gudb.UserDB._del_btn_cmd(win)
        ask.assert_called_once()
        self.assertIn('3', ask.call_args.kwargs['titel'])
        # Fern-S2 order 7: one command userdb.entry_delete with every selected call
        win._user_db.call.assert_called_once()
        self.assertEqual((win._user_db.call.call_args.args[0], win._user_db.call.call_args.kwargs['calls']),
                         ('entry_delete', ['MD1ABC', 'MD2XYZ', 'MD3QQQ']))

    def test_several_selected_answer_no(self):
        win = self._win(['MD1ABC', 'MD2XYZ'])
        with mock.patch.object(gudb, 'AskMsg', return_value=False):
            gudb.UserDB._del_btn_cmd(win)
        win._user_db.call.assert_not_called()

    def test_one_entry_as_before(self):
        win = self._win(['MD1ABC'])
        with mock.patch.object(gudb, 'AskMsg', return_value=True) as ask:
            gudb.UserDB._del_btn_cmd(win)
        self.assertIn('MD1ABC', ask.call_args.kwargs['titel'])
        win._user_db.call.assert_called_once()
        self.assertEqual((win._user_db.call.call_args.args[0], win._user_db.call.call_args.kwargs['calls']),
                         ('entry_delete', ['MD1ABC']))


if __name__ == '__main__':
    unittest.main()
