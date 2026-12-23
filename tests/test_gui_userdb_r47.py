import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R47 PRIO 28 (KOORDINATION>GUI-141/142): user DB window.

    U1 the window shows entry C after lift('C') (from the main window) while the tree still had A and B
       selected: Delete deleted A and B. Now the tree follows the shown entry, Delete hits only C, and the
       edits of the entry shown before are kept.
    U2 a number field with text ('12a', empty) raised ValueError on every tree click; the stored value stays.
    U3 the filter field rebuilt the tree on every key (arrows too) and lost the selection.
    U4 an error while building left a window nobody closes (map threads ran on).
Calls invented (MD<n>xxx), temp data dir.
"""
import tkinter as tk
import unittest
from unittest import mock

from tests import test_gui_userdb_look as look


class TestUserDBR47(look._Base):
    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def rows(self, win):
        return {str(win._tree.item(i, 'values')[0]): i for i in win._tree.get_children()}

    def pick(self, win, *calls):
        rows = self.rows(win)
        win._tree.selection_set([rows[c] for c in calls])
        self.root.update()

    def delete(self, win):
        from gui.UserDB import guiUserDB as gudb
        with mock.patch.object(gudb, 'AskMsg', return_value=True):
            win._del_btn_cmd()
        return set(self.udb.db.keys())

    def test_u1_lift_other_entry_then_delete(self):
        win = self.make()
        self.pick(win, 'MD0AAX', 'MD1ABX')
        self.assertEqual(win.current_ent.call_str, 'MD1ABX')
        win._name_var.set('Neu')                        # unsaved edit of the entry shown so far
        win.lift('MD2ACX')
        self.root.update()
        self.assertEqual(win.current_ent.call_str, 'MD2ACX')
        self.assertEqual(win._tree_keys(), ['MD2ACX'], 'the tree still shows the old selection')
        self.assertEqual(self.udb.db['MD1ABX'].Name, 'Neu', 'the edit of the entry shown before was lost')
        left = self.delete(win)
        self.assertNotIn('MD2ACX', left)
        self.assertIn('MD0AAX', left, 'delete hit an entry the window did not show')
        self.assertIn('MD1ABX', left, 'delete hit an entry the window did not show')

    def test_u1_lift_entry_hidden_by_filter(self):
        win = self.make()
        win._filter_var.set('MD0')
        win._update_tree()
        self.pick(win, 'MD0AAX', 'MD0AKX')
        win.lift('MD2ACX')                              # not shown by the filter: no row to select
        self.root.update()
        self.assertEqual(win._tree_keys(), [])
        self.assertEqual(win.current_ent.call_str, 'MD2ACX', 'the form was cleared')
        left = self.delete(win)
        self.assertNotIn('MD2ACX', left)
        self.assertTrue({'MD0AAX', 'MD0AKX'} <= left)

    def test_u1_several_selected_in_tree_still_one_question(self):
        win = self.make()
        self.pick(win, 'MD0AAX', 'MD1ABX')
        left = self.delete(win)
        self.assertFalse({'MD0AAX', 'MD1ABX'} & left)

    def test_u2_bad_number_keeps_value(self):
        win = self.make()
        self.pick(win, 'MD0AAX')
        old = self.udb.db['MD0AAX'].pac_len
        win._pac_len_var.set('12a')
        win._fake_attempts_var.set('')
        self.pick(win, 'MD1ABX')                        # no ValueError, the click goes through
        self.assertEqual(win.current_ent.call_str, 'MD1ABX')
        self.assertEqual(self.udb.db['MD0AAX'].pac_len, old)
        self.assertIsInstance(self.udb.db['MD0AAX'].sys_pw_parm[0], int)

    def test_u3_filter_keys_without_change_keep_tree(self):
        win = self.make()
        self.pick(win, 'MD1ABX')
        before = win._tree.get_children()
        win._update_tree(event=object())                # e.g. an arrow key: same filter text
        self.assertEqual(win._tree.get_children(), before)
        win._filter_var.set('MD1')
        win._update_tree(event=object())
        self.root.update()
        self.assertEqual(win._tree_keys(), ['MD1ABX'], 'the selection was lost on a filter change')

    def test_u4_failed_build_closes_window(self):
        from gui.UserDB import guiUserDB as gudb
        made = []
        real = gudb.SafeTkinterMapView

        def map_then_fail(*args, **kwargs):
            made.append(real(*args, **kwargs))
            raise RuntimeError('build failed after the map')
        with mock.patch.object(gudb, 'SafeTkinterMapView', side_effect=map_then_fail):
            with self.assertRaises(RuntimeError):
                gudb.UserDB(self.rw)
        self.root.update()
        tops = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(tops, [], 'a half built window stayed')


if __name__ == '__main__':
    unittest.main()
