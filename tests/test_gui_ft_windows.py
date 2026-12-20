import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28 (DURCHSICHT_FT): file transfer windows - queue of the right connection, TX wait, kept selection."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from gui.ft.guiFileTX import FileSend
from gui.ft.guiFT_Manager import FileTransferManager


class TestFileSend(unittest.TestCase):
    def test_file_goes_to_the_queue_of_its_own_connection(self):
        conn_a, conn_b = SimpleNamespace(ft_queue=[]), SimpleNamespace(ft_queue=[])
        ft_obj = SimpleNamespace(e=False, connection=conn_a)
        closed = []
        win = SimpleNamespace(FileOBJ=ft_obj, _change_settings=lambda: None, destroy_win=lambda: closed.append(1),
                              _root_win=SimpleNamespace(get_conn=lambda: conn_b))    # channel switched meanwhile
        FileSend._ok_btn_cmd(win)
        self.assertEqual((conn_a.ft_queue, conn_b.ft_queue, closed), ([ft_obj], [], [1]))
        FileSend._ok_btn_cmd(win)                               # twice: queued once
        self.assertEqual(conn_a.ft_queue, [ft_obj])


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()

    def tearDown(self):
        self.tk.destroy()


class TestFTManager(TkCase):
    def fake(self, objs):
        tree = ttk.Treeview(self.tk, columns=list(range(8)))
        win = SimpleNamespace(_treeview=tree, _ft_obj_list=[], _selected_ft_obj=None,
                              _get_all_ft_query=lambda: {1: objs}, _tx_wait_var=tk.StringVar(self.tk))
        return win, tree

    @staticmethod
    def ft(name):
        return SimpleNamespace(param_filename=f'data/{name}', raw_data_len=1024, dir='TX', param_protocol='Text',
                               get_ft_info_status=lambda: 'run', get_ft_info_percentage=lambda: 10, param_wait=5)

    def test_selection_kept_over_rebuild(self):
        objs = [self.ft('a.txt'), self.ft('b.txt')]
        win, tree = self.fake(objs)
        FileTransferManager._populate_query_list(win)
        win._selected_ft_obj = objs[1]
        FileTransferManager._populate_query_list(win)           # every 3 s
        self.assertEqual([tree.set(i, 2) for i in tree.selection()], ['b.txt'])

    def test_tx_wait_typed_text(self):
        obj = self.ft('a.txt')
        win, _tree = self.fake([obj])
        win._selected_ft_obj = obj
        # the window hands the value to the port thread (request_wait, feature/filetransfer); applied at once here
        obj.request_wait = lambda seconds: setattr(obj, 'param_wait', max(0, int(seconds)))
        win._tx_wait_var.set('20')
        FileTransferManager._tx_wait_combox_cmd(win)
        self.assertEqual(obj.param_wait, 20)
        win._tx_wait_var.set('x')
        FileTransferManager._tx_wait_combox_cmd(win)            # no ValueError; the old value comes back
        self.assertEqual((obj.param_wait, win._tx_wait_var.get()), (20, '20'))


if __name__ == '__main__':
    unittest.main()
