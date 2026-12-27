import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28 (DURCHSICHT_FT) and S6: file transfer windows - queue of the right connection, TX wait, kept selection,
accept bar."""
import tkinter as tk
import unittest
from unittest import mock
from tkinter import ttk
from types import SimpleNamespace

from ax25.ax25_ft import ft_ask, ft_status
from gui.ft import guiFileTX, guiFT_Manager
from gui.ft.guiFileTX import FileSend
from gui.ft.guiFT_Manager import FileTransferManager, sync_tree

try:
    from tests.ft_facade_fake import Facade
except ImportError:
    from ft_facade_fake import Facade


class TestFileSend(unittest.TestCase):
    def test_files_go_to_the_channel_of_the_window(self):
        """ PRIO 28: ft.send names the channel the window was opened for, not the one shown now """
        sent, closed = [], []
        win = SimpleNamespace(ch_id=2, offer=dict(usable=True, alive=True), _job=0, _files={'i1': (__file__, 10)},
                              _main_win=SimpleNamespace(channel_index=5), destroy_win=lambda: closed.append(1),
                              chosen_protocol=lambda: 'Yapp', _get_wait=lambda: 30, _change_settings=lambda: None)
        win._alive = lambda: FileSend._alive(win)
        win._usable = lambda: FileSend._usable(win)
        win._sent = lambda ok, error='': FileSend._sent(win, ok, error)
        real = guiFileTX.ui_access.core_call_then
        guiFileTX.ui_access.core_call_then = lambda owner, name, done, **args: sent.append((name, args, done)) or 7
        try:
            FileSend._ok_btn_cmd(win)
        finally:
            guiFileTX.ui_access.core_call_then = real
        self.assertEqual([(n, a) for n, a, _d in sent],
                         [('ft.send', dict(ch_id=2, paths=[__file__], protocol='Yapp', zip=False, tx_wait=30))])
        self.assertEqual((win._job, closed), (7, []))
        sent[0][2](True)
        self.assertEqual((win._job, closed), (0, [1]))

    def test_no_connection_nothing_sent(self):
        """ CLEANUP>FILETRANSFER-3: no link (ft_offer None) - a message, the dialog and its files stay """
        closed, shown = [], []
        win = SimpleNamespace(offer=None, _job=0, _files={'i1': ('a.txt', 10)}, _msg='msg',
                              _getTabStr=lambda key: f'<{key}>', destroy_win=lambda: closed.append(1))
        win._alive = lambda: FileSend._alive(win)
        win._usable = lambda: FileSend._usable(win)
        real = guiFileTX.show_state
        guiFileTX.show_state = lambda label, state, text: shown.append((label, state, text))
        try:
            FileSend._ok_btn_cmd(win)
        finally:
            guiFileTX.show_state = real
        self.assertEqual(closed, [])
        self.assertEqual(shown, [('msg', 'down', '<ft_send_link_gone>')])
        self.assertEqual(win._files, {'i1': ('a.txt', 10)})

    def test_connection_of_an_external_program(self):
        # TNC emulation (app_bind): the core says usable False - the dialog sends nothing there
        win = SimpleNamespace(offer=dict(usable=False, alive=True))
        self.assertFalse(FileSend._usable(win))
        win._usable = lambda: FileSend._usable(win)
        self.assertFalse(FileSend._alive(win))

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
                            _share_view=SimpleNamespace(get=lambda: 'quar'),       # R73 L1: the quarantine view
                            _refresh_share=lambda keep_msg=False: calls['refresh'].append(keep_msg))
        return w, calls

    def run_delete(self, result, sel_call='MD1ABC'):
        """ the window's delete through the facade (ft.upload_discard -> share_upload.discard) """
        from ax25.ax25_ft import share_upload
        w, calls = self.win()
        w._tree_share.selection = lambda: [f'{sel_call}/a.bin']
        w._call = lambda command, done=None, /, **args: FileTransferManager._call(w, command, done, **args)
        w._discarded = lambda name, ok, error='': FileTransferManager._discarded(w, name, ok, error)
        w._owner = 'main'
        got = []
        mgr = guiFT_Manager
        with Facade() as facade, mock.patch.object(mgr.messagebox, 'askyesno', lambda *a, **kw: True), \
                mock.patch.object(share_upload, 'discard', lambda call, name: got.append((call, name)) or result), \
                mock.patch.object(mgr, 'show_state', lambda label, state, text: calls['state'].append(
                    (label, state, text))):
            FileTransferManager._delete_upload(w)
        calls['discard'] = got
        calls['facade'] = facade.calls
        return calls

    def test_failure_shows_the_reason(self):
        calls = self.run_delete((False, 'Upload changed'))
        self.assertEqual(calls['state'], [('upl', 'down', '<ft_upl_del_fail>a.bin<ft_rsn_upl_changed>{}{}')])
        self.assertEqual(calls['refresh'], [True])              # the message stays over the refresh

    def test_success_as_before(self):
        calls = self.run_delete((True, ''))
        self.assertEqual((calls['state'], calls['refresh']), ([], [False]))
        self.assertEqual(calls['discard'], [('MD1ABC', 'a.bin')])

    def test_bad_call_never_reaches_the_disk(self):
        """ ft.upload_discard checks call and name before share_upload.discard (traversal) """
        calls = self.run_delete((True, ''), sel_call='../MD1')
        self.assertEqual(calls['discard'], [])
        self.assertFalse(calls['facade'][0][2])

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
        win = SimpleNamespace(_tx_wait_var=var, _wait_key=id(obj), _owner='main',
                              _rows={str(id(obj)): {'key': id(obj), 'wait': 5}})
        win._call = lambda command, done=None, /, **args: FileTransferManager._call(win, command, done, **args)
        with Facade(conns) as facade:
            var.set('20')
            FileTransferManager._tx_wait_combox_cmd(win)        # ft.wait in the core
            self.assertEqual(obj.param_wait, 20)
            win._rows[str(id(obj))]['wait'] = obj.param_wait    # the next refresh
            var.set('x')
            FileTransferManager._tx_wait_combox_cmd(win)        # no ValueError; the old value comes back
            self.assertEqual((obj.param_wait, var.get()), (20, '20'))
            var.set('99999')
            FileTransferManager._tx_wait_combox_cmd(win)        # limited to the core's range
            self.assertEqual(obj.param_wait, 3600)
            conns.clear()                                       # the transfer ended meanwhile
            var.set('7')
            FileTransferManager._tx_wait_combox_cmd(win)
        self.assertEqual(obj.param_wait, 3600)
        self.assertEqual(facade.calls[-1][2:], (False, 'ft_no_transfer'))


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
        self.facade = Facade().__enter__()
        self.addCleanup(self.facade.__exit__)
        bar = AskBar(frame, owner='main', on_answer=lambda ask, choice: answered.append(choice))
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

    def test_bar_says_it_is_there_again_within_the_lease(self):
        """ the bar renews ft.ask_available(True) with its own id every HEARTBEAT_S (inside the core's lease), never
            after it is gone (SECURITY>FILETRANSFER-20 K2) """
        from gui.ft import guiFT_AskBar
        self.assertLess(guiFT_AskBar.HEARTBEAT_S, ft_ask.FRONT_LEASE_S / 2)
        clock = [500.0]
        with Facade() as facade, mock.patch.object(guiFT_AskBar.time, 'monotonic', lambda: clock[0]):
            bar = guiFT_AskBar.AskBar(self.tk, owner='main')
            said = lambda: [c for c in facade.calls if c[0] == 'ft.ask_available']
            self.assertEqual(len(said()), 1)
            front = said()[0][1]['front']
            bar.refresh(1)
            self.assertEqual(len(said()), 1)                    # not yet
            clock[0] += guiFT_AskBar.HEARTBEAT_S
            bar.refresh(1)
            self.assertEqual(said()[-1][1], {'flag': True, 'front': front})
            self.assertEqual(len(said()), 2)
            bar.destroy()
            self.assertEqual(said()[-1][1], {'flag': False, 'front': front})
            clock[0] += guiFT_AskBar.HEARTBEAT_S
            bar.hide()                                          # a late call after destroy
            self.assertEqual(len(said()), 3)
            other = guiFT_AskBar.AskBar(self.tk, owner='main')
            self.assertNotEqual(said()[-1][1]['front'], front)  # each bar its own id
            other.destroy()

    def test_node_call_cannot_be_remembered(self):
        from gui.ft.guiFT_AskBar import AskBar
        with Facade():
            self._node_call()

    def _node_call(self):
        from gui.ft.guiFT_AskBar import AskBar
        bar = AskBar(self.tk, owner='main')
        ft_ask.request('MD2ABC', False, 'a.txt', 10, 'Yapp', 3, 0, 60)
        bar.refresh(3)
        self.assertEqual(str(bar._btns['always'].cget('state')), 'disabled')
        self.assertEqual(str(bar._btns['never'].cget('state')), 'disabled')
        self.assertEqual(str(bar._btns['accept'].cget('state')), 'normal')
        bar.destroy()
        self.assertFalse(ft_ask.available())

    def test_remember_needs_admin(self):
        """ 'always' / 'never' write the FT config: ft.answer_remember (admin); an operator may only accept / deny """
        ft_ask.set_available(True)
        self.addCleanup(ft_ask.set_available, False)
        req = ft_ask.request('MD1ABC', True, 'a.txt', 10, 'AutoBin', 1, 0, 60)
        with Facade(role='operator') as facade:
            self.assertFalse(facade.run('ft.answer', {'ask_id': req.ask_id, 'choice': 'always'})[0])
            self.assertFalse(facade.run('ft.answer_remember', {'ask_id': req.ask_id, 'choice': 'always'})[0])
            self.assertIsNone(req.decision)
            self.assertTrue(facade.run('ft.answer', {'ask_id': req.ask_id, 'choice': 'deny'})[0])
        self.assertEqual((req.decision, req.remember), (False, None))


if __name__ == '__main__':
    unittest.main()
