import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28 (DURCHSICHT_FT) and S6: file transfer windows - queue of the right connection, TX wait, kept selection,
accept bar."""
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from ax25.ax25_ft import ft_ask, ft_status
from gui.ft import guiFileTX, guiFT_Manager
from gui.ft.guiFileTX import FileSend, queue_files
from gui.ft.guiFT_Manager import FileTransferManager, sync_tree


class TestFileSend(unittest.TestCase):
    def test_file_goes_to_the_queue_of_its_own_connection(self):
        conn_a, conn_b = SimpleNamespace(ft_queue=[]), SimpleNamespace(ft_queue=[])
        made = []

        def new(path):
            ft = SimpleNamespace(e=False, connection=conn_a, ft_init=lambda: True, path=path)
            made.append(ft)
            return ft
        closed = []
        # a file that exists: OK checks each listed file again (R47 F2)
        win = SimpleNamespace(conn=conn_a, _files={'i1': (__file__, 10)}, _new_file_obj=new,
                              destroy_win=lambda: closed.append(1), FileOBJ=None,
                              _root_win=SimpleNamespace(get_conn=lambda: conn_b))    # channel switched meanwhile
        FileSend._ok_btn_cmd(win)
        self.assertEqual((conn_a.ft_queue, conn_b.ft_queue, closed), (made, [], [1]))
        self.assertEqual(queue_files(conn_a, made), 0)          # twice: queued once
        self.assertEqual(conn_a.ft_queue, made)

    def test_link_gone_keeps_the_dialog(self):
        """ CLEANUP>FILETRANSFER-3: the connection went while the dialog was open - a message, the dialog and its
            files stay (before: it closed without a word) """
        made, closed, shown = [], [], []
        win = SimpleNamespace(conn=None, _files={'i1': ('a.txt', 10)}, FileOBJ=None, _msg='msg',
                              _new_file_obj=lambda p: made.append(SimpleNamespace(e=False, ft_init=lambda: True))
                              or made[-1],
                              _getTabStr=lambda key: f'<{key}>', destroy_win=lambda: closed.append(1))
        real = guiFileTX.show_state
        guiFileTX.show_state = lambda label, state, text: shown.append((label, state, text))
        try:
            FileSend._ok_btn_cmd(win)
        finally:
            guiFileTX.show_state = real
        self.assertEqual(closed, [])
        self.assertEqual(shown, [('msg', 'down', '<ft_send_link_gone>')])
        self.assertEqual(win._files, {'i1': ('a.txt', 10)})

    def test_broken_file_not_queued(self):
        conn = SimpleNamespace(ft_queue=[])
        self.assertEqual(queue_files(conn, [SimpleNamespace(e=True), None]), 0)
        self.assertEqual(queue_files(None, [SimpleNamespace(e=False)]), 0)

    def test_connection_of_an_external_program(self):
        # TNC emulation (conn.app_bind): the program owns the link, PoPT queues no files there
        conn = SimpleNamespace(ft_queue=[], app_bind=object())
        self.assertEqual(queue_files(conn, [SimpleNamespace(e=False)]), 0)
        self.assertEqual(conn.ft_queue, [])

    def test_file_size(self):
        self.assertEqual(guiFileTX.file_size(__file__) > 0, True)
        self.assertIsNone(guiFileTX.file_size('/nonexistent/x'))
        self.assertIsNone(guiFileTX.file_size('/'))


class TestDeleteUpload(unittest.TestCase):
    """ CLEANUP>FILETRANSFER-3 NIT: a delete that fails says why (before: nothing, the row just stayed) """
    def win(self, sel=('MD1ABC/a.bin',)):
        calls = dict(state=[], refresh=[], sel_cleared=[])
        tree = SimpleNamespace(selection=lambda: sel, selection_set=lambda v: calls['sel_cleared'].append(v))
        w = SimpleNamespace(_tree_share=tree, _upl_state='upl', _getTabStr=lambda key: f'<{key}>{{}}{{}}',
                            _refresh_share=lambda keep_msg=False: calls['refresh'].append(keep_msg))
        return w, calls

    def run_delete(self, result):
        w, calls = self.win()
        mgr = guiFT_Manager
        saved = (mgr.messagebox.askyesno, mgr.share_upload.discard, mgr.show_state)
        mgr.messagebox.askyesno = lambda *a, **kw: True
        mgr.share_upload.discard = lambda call, name: result
        mgr.show_state = lambda label, state, text: calls['state'].append((label, state, text))
        try:
            FileTransferManager._delete_upload(w)
        finally:
            mgr.messagebox.askyesno, mgr.share_upload.discard, mgr.show_state = saved
        return calls

    def test_failure_shows_the_reason(self):
        calls = self.run_delete((False, 'Upload changed'))
        self.assertEqual(calls['state'], [('upl', 'down', '<ft_upl_del_fail>a.bin<ft_rsn_upl_changed>{}{}')])
        self.assertEqual(calls['refresh'], [True])              # the message stays over the refresh

    def test_success_as_before(self):
        calls = self.run_delete((True, ''))
        self.assertEqual((calls['state'], calls['refresh']), ([], [False]))

    def test_reasons_are_translated(self):
        get = lambda key: f'<{key}>'
        self.assertEqual(ft_status.reason_text('No such upload', get), '<ft_rsn_upl_changed>')
        self.assertEqual(ft_status.reason_text('Cannot store file', get), '<ft_rsn_store>')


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
    def test_selection_kept_over_rebuild(self):
        tree = ttk.Treeview(self.tk, columns=('a', 'b'), show='headings')
        sync_tree(tree, {'1': ('x', 'a.txt'), '2': ('x', 'b.txt')})
        tree.selection_set('2')
        sync_tree(tree, {'1': ('x', 'a.txt'), '2': ('y', 'b.txt'), '3': ('x', 'c.txt')})     # every second
        self.assertEqual(tree.selection(), ('2',))
        self.assertEqual(tree.item('2', 'values'), ('y', 'b.txt'))
        sync_tree(tree, {'1': ('x', 'a.txt')})                  # finished: row and selection go
        self.assertEqual((tree.get_children(), tree.selection()), (('1',), ()))

    def test_tx_wait_typed_text(self):
        obj = SimpleNamespace(param_wait=5)
        # the window hands the value to the port thread (request_wait); applied at once here
        obj.request_wait = lambda seconds: setattr(obj, 'param_wait', max(0, int(seconds)))
        var = tk.StringVar(self.tk)
        # rows hold plain values (R22c NIT-1): the window looks the transfer up for the command
        # (R47 F4: the box applies to the transfer it was filled for, _wait_key)
        conns = {1: SimpleNamespace(ft_obj=obj, ft_queue=[])}
        win = SimpleNamespace(_tx_wait_var=var, _wait_key=id(obj), _connections=lambda: conns,
                              _rows={str(id(obj)): {'key': id(obj), 'wait': 5}})
        var.set('20')
        FileTransferManager._tx_wait_combox_cmd(win)
        self.assertEqual(obj.param_wait, 20)
        win._rows[str(id(obj))]['wait'] = obj.param_wait        # the next refresh
        var.set('x')
        FileTransferManager._tx_wait_combox_cmd(win)            # no ValueError; the old value comes back
        self.assertEqual((obj.param_wait, var.get()), (20, '20'))


class TestAskBar(TkCase):
    def setUp(self):
        super().setUp()
        ft_ask.clear()
        self.addCleanup(ft_ask.clear)

    def test_bar_counts_as_front_end_and_answers(self):
        from gui.ft.guiFT_AskBar import AskBar
        frame = ttk.Frame(self.tk)
        frame.pack()
        answered = []
        bar = AskBar(frame, on_answer=lambda ask, choice: answered.append(choice))
        bar.pack(fill='x')
        self.assertTrue(ft_ask.available())
        self.assertFalse(bar.refresh(1))
        self.assertEqual(bar.winfo_manager(), '')               # hidden
        req = ft_ask.request('MD1ABC', True, 'a.txt', 10, 'AutoBin', 1, 0, 60)
        self.assertTrue(bar.refresh(1))
        self.assertEqual(bar.winfo_manager(), 'pack')
        self.assertFalse(bar.refresh(2))                        # other channel: hidden again
        self.assertTrue(bar.refresh(1))
        bar._answer('accept')
        self.assertEqual(answered, ['accept'])
        self.assertEqual((req.decision, req.remember), (True, None))
        bar.destroy()
        self.assertFalse(ft_ask.available())

    def test_node_call_cannot_be_remembered(self):
        from gui.ft.guiFT_AskBar import AskBar
        bar = AskBar(self.tk)
        ft_ask.request('MD2ABC', False, 'a.txt', 10, 'Yapp', 3, 0, 60)
        bar.refresh(3)
        self.assertEqual(str(bar._btns['always'].cget('state')), 'disabled')
        self.assertEqual(str(bar._btns['never'].cget('state')), 'disabled')
        self.assertEqual(str(bar._btns['accept'].cget('state')), 'normal')
        bar.destroy()
        self.assertFalse(ft_ask.available())


if __name__ == '__main__':
    unittest.main()
