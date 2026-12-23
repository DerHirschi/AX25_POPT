import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 67 (KOORDINATION 22.12.): DAMA window - 'station monitor' and 'open in user DB' on the call of every
table (the masters in the slave view); copy from the base menu; nothing sends (N5). """
import unittest
from types import SimpleNamespace

import tkinter as tk
from tkinter import ttk

import tk_main_thread_gc  # noqa: F401  (Tk freed in the main thread)
from gui.dama import window as w


class TestDamaMenus(unittest.TestCase):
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

    def test_call_entries_on_all_tables(self):
        top = tk.Toplevel(self.root)
        try:
            opened = []
            root_win = SimpleNamespace(toplevel_manager=SimpleNamespace(
                open_user_db_win=lambda ent_key: opened.append(('udb', ent_key)),
                open_station_monitor=lambda call: opened.append(('sm', call))))

            def tree(cols):
                return SimpleNamespace(tree=ttk.Treeview(top, columns=cols, show='headings'))
            fake = SimpleNamespace(tr=lambda k: k, slave_tab=tree(w.SLAVE_COLS), master_tab=tree(w.MASTER_COLS))
            fake.event_tree = ttk.Treeview(top, columns=w.EVENT_COLS, show='headings')
            menus = w.DamaDiagWin._call_menus(fake, root_win)
            self.assertEqual(len(menus), 3)
            slave = fake.slave_tab.tree
            slave.insert('', 'end', iid='m1', values=('MD9DIG-1', '3 s', '5', 'x', 'yes', ''))
            lines = menus[0].lines('m1', 'dd_c_why')
            self.assertEqual([lab for _k, lab, _e, _p in lines][:2], ['sm_menu', 'rm_open_userdb'])
            self.assertIn('rm_copy_cell', [lab for _k, lab, _e, _p in lines])
            for _kind, _lab, _en, (callback, value) in lines[:2]:
                callback(value)
            self.assertEqual(opened, [('sm', 'MD9DIG-1'), ('udb', 'MD9DIG-1')])
            self.assertTrue(all(kind in ('copy', 'action', 'sep') for kind, *_r in lines))
        finally:
            top.destroy()


if __name__ == '__main__':
    unittest.main()
