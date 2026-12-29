import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R81 user find (KOORDINATION>USERDB-129): after Delete in the User-DB window the row stayed in the list, selected,
while the form already showed another entry. Now the list and the form follow the answer: deleted - the row goes,
the neighbour is chosen and shown on both sides; refused - a message, nothing taken away; a step-up asked for is
answered by the dialog and the delete sent again. Calls invented (MD<n>xxx), temp data dir.
"""
import unittest
from unittest import mock

from tests import test_gui_userdb_look as look


class TestDeleteR81(look._Base):
    def make(self):
        from gui.UserDB.guiUserDB import UserDB
        return self.open(lambda: UserDB(self.rw))

    def rows(self, win):
        return [str(win._tree.item(i, 'values')[0]) for i in win._tree.get_children()]

    def chosen(self, win):
        return [str(win._tree.item(i, 'values')[0]) for i in win._tree.selection()]

    def pick(self, win, *calls):
        ids = {str(win._tree.item(i, 'values')[0]): i for i in win._tree.get_children()}
        win._tree.selection_set([ids[c] for c in calls])
        self.root.update()

    def delete(self, win):
        from gui.UserDB import guiUserDB as gudb
        with mock.patch.object(gudb, 'AskMsg', return_value=True), \
                mock.patch.object(gudb, 'WarningMsg') as warn:
            win._del_btn_cmd()
            self.rw.ui_collector.drain()            # the job_done of the command (the main window's round)
            self.root.update()
        return warn

    def test_row_goes_neighbour_on_both_sides(self):
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[1])
        self.delete(win)
        self.root.update()
        self.assertNotIn(rows[1], self.rows(win), 'the deleted row stayed in the list')
        self.assertNotIn(rows[1], self.udb.db)
        self.assertEqual(self.chosen(win), [rows[2]])
        self.assertEqual(win.current_ent.call_str, rows[2], 'list and form differ')
        self.assertEqual(win._call_label_var.get(), rows[2])

    def test_last_row_takes_the_one_before(self):
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[-1])
        self.delete(win)
        self.assertEqual(self.chosen(win), [rows[-2]])
        self.assertEqual(win.current_ent.call_str, rows[-2])

    def test_several_rows_neighbour_after_the_last(self):
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[0], rows[1])
        self.delete(win)
        self.assertFalse({rows[0], rows[1]} & set(self.rows(win)))
        self.assertEqual(win.current_ent.call_str, rows[2])

    def test_refused_says_so_and_keeps_all(self):
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[1])
        with mock.patch.object(win._user_db, 'call', side_effect=lambda _n, done, **_a: done(False, 'rights') or 1):
            warn = self.delete(win)
        warn.assert_called_once()
        self.assertIn('rights', warn.call_args.args[1])
        self.assertEqual(self.rows(win), rows)
        self.assertIn(rows[1], self.udb.db)
        self.assertEqual(win.current_ent.call_str, rows[1], 'the form was cleared although nothing was deleted')

    def test_not_sent_says_so(self):
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[1])
        with mock.patch.object(win._user_db, 'call', return_value=0):
            warn = self.delete(win)
        warn.assert_called_once()
        self.assertEqual(self.rows(win), rows)

    def test_step_up_cancelled_is_a_refusal(self):
        """ core_call_then's dialog cancelled: done(False, ...) - said, nothing taken away """
        win = self.make()
        rows = self.rows(win)
        self.pick(win, rows[1])
        with mock.patch.object(win._user_db, 'call',
                               side_effect=lambda _n, done, **_a: done(False, 'step-up: no password given') or -1):
            warn = self.delete(win)
        self.assertIn('step-up', warn.call_args.args[1])
        self.assertEqual(self.rows(win), rows)

    def test_new_entry_in_the_list_at_once(self):
        """ the kept call list is dropped after entry_new too: the next list read waits for the new one """
        from gui.UserDB.userdb_access import LIST_CHANGED
        self.assertEqual(set(LIST_CHANGED), {'userdb.entry_delete', 'userdb.entry_new'})
        win = self.make()
        win._user_db.call('entry_new', None, call='MD7NEW')
        self.rw.ui_collector.drain()
        win._update_tree()
        self.assertIn('MD7NEW', self.rows(win))

if __name__ == '__main__':
    unittest.main()
