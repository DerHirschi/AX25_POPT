import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 67 stage 2 (DEV-GUI windows): port group stations (TX entries + copy), converse window (user DB and
station monitor on the call). Nothing sends, disconnects or deletes (N5). """
import unittest
from types import SimpleNamespace

import tkinter as tk

import tk_main_thread_gc  # noqa: F401  (Tk freed in the main thread)
from gui.gui_classes import guiCL_row_menu as rm


def tr(key):
    return key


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

    def tearDown(self):
        self.top.destroy()

    def _labels(self, menu):
        end = menu.index(tk.END)
        return [menu.type(i) == 'separator' and '-' or menu.entrycget(i, 'label')
                for i in range(0 if end is None else end + 1)]

    def test_port_group_stations_tx_then_copy(self):
        from gui.portgroup.tab_stations import StationsTab
        set_tx = []
        form = SimpleNamespace(cfg=lambda gid: {'station_tx': {'MD1ABC': 2}}, senders=lambda gid: [1, 2])
        win = SimpleNamespace(tr=lambda k: {'pg_always_over': 'over {}'}.get(k, k), gid='g1', form=form,
                              set_station_tx=lambda c, p: set_tx.append((c, p)))
        tab = StationsTab(self.top, win)
        tab.pack()
        tab.table.tree.insert('', 'end', iid='MD1ABC', values=('MD1ABC', '1 2', '1', '2', 'fix', 'x', '', ''))
        menu = tab.build('MD1ABC', 'tx_port')
        self.assertEqual(self._labels(menu), ['over 1', 'over 2', 'pg_release', '-', 'rm_copy_cell', 'rm_copy_rows'])
        menu.invoke(4)
        self.assertEqual(self.root.clipboard_get(), '2')
        menu.invoke(0)
        self.assertEqual(set_tx, [('MD1ABC', 1)])
        # the class binding finds the base RowMenu (keyboard: copy entries); the mouse binding stops it ('break')
        import inspect
        self.assertEqual(inspect.getsource(StationsTab._popup).count("return 'break'"), 2)

    def test_port_group_row_without_tx_entries_still_copies(self):
        from gui.portgroup.tab_stations import StationsTab
        win = SimpleNamespace(tr=tr, gid=None, form=None, set_station_tx=None)
        tab = StationsTab(self.top, win)
        tab.table.tree.insert('', 'end', iid='MD2ABC', values=('MD2ABC', '1', '1', '1', '', '', '', ''))
        self.assertEqual(self._labels(tab.build('MD2ABC', 'call')), ['rm_copy_cell', 'rm_copy_rows'])

    def test_converse_call_menus(self):
        from tkinter import ttk
        from gui.converse_win import window as cw
        opened = []
        root_win = SimpleNamespace(toplevel_manager=SimpleNamespace(
            open_user_db_win=lambda ent_key: opened.append(('udb', ent_key)),
            open_station_monitor=lambda call: opened.append(('sm', call))))

        def frame(cols):
            f = ttk.Frame(self.top)
            f.tree = ttk.Treeview(f, columns=cols, show='headings')
            f.tree.pack()
            return f
        fake = SimpleNamespace(_root_win=root_win, _tr=tr, _links=frame(('cv_name', 'cv_call')),
                               _users=frame(('cv_call', 'cw_col_nick')))
        menus = cw.ConverseWin._call_menus(fake)
        self.assertEqual(len(menus), 2)
        fake._users.tree.insert('', 'end', iid='u1', values=('md1abc', 'Max'))
        lines = menus[1].lines('u1', 'cw_col_nick')
        labels = [lab for _k, lab, _e, _p in lines]
        self.assertEqual(labels[:2], ['rm_open_userdb', 'sm_menu'])
        self.assertIn('rm_copy_cell', labels)
        for kind, _lab, _en, payload in lines[:2]:
            payload[0](payload[1])
        self.assertEqual(opened, [('udb', 'MD1ABC'), ('sm', 'MD1ABC')])


if __name__ == '__main__':
    unittest.main()
