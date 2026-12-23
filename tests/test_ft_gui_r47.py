import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R47 (KOORDINATION>FILETRANSFER-36, from GUI>KOORDINATION-243): send dialog and FT manager.

F1 the link goes while the send dialog is open: OK put the files into the queue of the dead link, the dialog
   closed without a word
F2 an empty file, or one deleted after it was listed: wrong message 'connection gone', or dropped without a word
F3 FT manager, history: the selection went with every transfer end (rebuild, row id = position)
F4 a typed send pause went, on FocusOut by a click on another row, to the transfer of that other row
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.ft import guiFileTX, guiFT_Manager
from gui.ft.guiFileTX import FileSend, link_alive, queue_files
from gui.ft.guiFT_Manager import FileTransferManager, hist_iids, sync_tree_ordered


def live_conn(**kw):
    """ a connection as the dialog holds it: state 5 (ready) unless given """
    base = dict(ft_queue=[], l3_state_id=5)
    base.update(kw)
    return SimpleNamespace(**base)


class Shown:
    """ guiFileTX.show_state replaced: collects (state, text) """
    def __init__(self):
        self.calls = []
        self._patch = mock.patch.object(guiFileTX, 'show_state',
                                        lambda label, state, text: self.calls.append((state, text)))

    def __enter__(self):
        self._patch.__enter__()
        return self

    def __exit__(self, *exc):
        return self._patch.__exit__(*exc)


def send_win(conn, paths):
    made, closed = [], []

    def new(path):
        ft = SimpleNamespace(e=False, ft_init=lambda: True, path=path)
        made.append(ft)
        return ft
    win = SimpleNamespace(conn=conn, _files={f'i{n}': (p, 1) for n, p in enumerate(paths)}, FileOBJ=None,
                          _msg='msg', _new_file_obj=new, _getTabStr=lambda key: f'<{key}>',
                          destroy_win=lambda: closed.append(1))
    win._bad_files = lambda: FileSend._bad_files(win)
    return win, made, closed


class TmpDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ft_r47_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def file(self, name, data=b'data'):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as fh:
            fh.write(data)
        return path


# ==================================================================== F1
class TestLinkAlive(unittest.TestCase):
    def test_ready_link(self):
        for state in (2, 3, 5, 6, 7, 8, 9, 10, 11):
            self.assertTrue(link_alive(live_conn(l3_state_id=state)), state)

    def test_gone_or_going(self):
        for state in (0, 1, 4):         # end, free, release
            self.assertFalse(link_alive(live_conn(l3_state_id=state)), state)
        self.assertFalse(link_alive(live_conn(_await_disco=True)))
        self.assertFalse(link_alive(live_conn(_cleaned_up=True)))
        self.assertFalse(link_alive(live_conn(is_disco=lambda: True)))      # NET/ROM L4 session
        self.assertTrue(link_alive(live_conn(is_disco=lambda: False)))
        self.assertFalse(link_alive(None))
        self.assertFalse(link_alive(live_conn(app_bind=object())))

    def test_no_files_into_the_queue_of_a_dead_link(self):
        conn = live_conn(l3_state_id=0)         # end_connection emptied the queue; nothing reads it any more
        self.assertEqual(queue_files(conn, [SimpleNamespace(e=False)]), 0)
        self.assertEqual(conn.ft_queue, [])


class TestOkAfterLinkLoss(TmpDir):
    def test_message_dialog_stays_nothing_built(self):
        path = self.file('a.txt')
        conn = live_conn(l3_state_id=0)
        win, made, closed = send_win(conn, [path])
        with Shown() as shown:
            FileSend._ok_btn_cmd(win)
        self.assertEqual(shown.calls, [('down', '<ft_send_link_gone>')])
        self.assertEqual((made, closed, conn.ft_queue), ([], [], []))
        self.assertEqual(len(win._files), 1)

    def test_link_ready_as_before(self):
        path = self.file('a.txt')
        conn = live_conn()
        win, made, closed = send_win(conn, [path])
        FileSend._ok_btn_cmd(win)
        self.assertEqual((conn.ft_queue, closed), (made, [1]))


class TestLinkWatch(unittest.TestCase):
    def win(self, conn):
        calls = SimpleNamespace(after=[], btn=[], settings=0)
        win = SimpleNamespace(conn=conn, _msg='msg', _getTabStr=lambda key: f'<{key}>', _watch_id='x',
                              _add_btn=SimpleNamespace(configure=lambda **kw: calls.btn.append(kw)),
                              after=lambda ms, fn: calls.after.append(ms) or 'next')
        win._change_settings = lambda: setattr(calls, 'settings', calls.settings + 1)
        win._watch_link = lambda: None              # the timer callback (only handed to after here)
        return win, calls

    def test_link_goes_while_open(self):
        conn = live_conn()
        win, calls = self.win(conn)
        with Shown() as shown:
            FileSend._watch_link(win)                   # still there: look again
            self.assertEqual((shown.calls, calls.after, win._watch_id), ([], [guiFileTX.LINK_WATCH_MS], 'next'))
            conn.l3_state_id = 0
            FileSend._watch_link(win)                   # gone: message, add off, OK state again, no new timer
        self.assertEqual(shown.calls, [('down', '<ft_send_link_gone>')])
        self.assertEqual((calls.btn, calls.settings, len(calls.after), win._watch_id),
                         ([{'state': 'disabled'}], 1, 1, None))


# ==================================================================== F2
class TestEmptyOrVanishedFile(TmpDir):
    def add_win(self):
        rows = []
        win = SimpleNamespace(_files={}, _msg='msg', _getTabStr=lambda key: f'<{key}>',
                              _tree=SimpleNamespace(insert=lambda *a, **kw: rows.append(kw) or f'i{len(rows)}'))
        return win, rows

    def test_empty_file_not_listed(self):
        win, rows = self.add_win()
        with Shown() as shown:
            FileSend.add_file(win, self.file('leer.txt', b''))
        self.assertEqual(shown.calls, [('down', '<ft_send_empty>')])
        self.assertEqual((rows, win._files), ([], {}))

    def test_file_listed_as_before(self):
        win, rows = self.add_win()
        with Shown() as shown:
            FileSend.add_file(win, self.file('a.txt'))
        self.assertEqual((shown.calls, len(rows), len(win._files)), ([], 1, 1))

    def check_bad(self, paths, bad_names):
        conn = live_conn()
        win, made, closed = send_win(conn, paths)
        with Shown() as shown:
            FileSend._ok_btn_cmd(win)
        self.assertEqual(shown.calls, [('down', '<ft_send_files_bad>')])
        self.assertEqual((made, closed, conn.ft_queue), ([], [], []))
        self.assertEqual(win._bad_files(), bad_names)

    def test_deleted_after_listing(self):
        path = self.file('weg.txt')
        os.remove(path)
        self.check_bad([path], ['weg.txt'])

    def test_emptied_after_listing(self):
        self.check_bad([self.file('a.txt', b'')], ['a.txt'])

    def test_one_of_several_gone_nothing_sent(self):
        # before: the good file went, the deleted one was dropped without a word
        good, gone = self.file('gut.txt'), self.file('weg.txt')
        os.remove(gone)
        self.check_bad([good, gone], ['weg.txt'])

    def test_message_text_names_the_files(self):
        from cfg.string_tab_ft import _DE_EN
        for lang in (0, 1):
            self.assertIn('{}', _DE_EN['ft_send_files_bad'][lang])
            self.assertIn('{}', _DE_EN['ft_send_empty'][lang])


# ==================================================================== F3 / F4 (Tk)
class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()

    def tearDown(self):
        self.tk.destroy()


def entry(t, name, call='MD1ABC', direction='RX'):
    return dict(time=t, start=t, dir=direction, call=call, direct=True, name=name, proto='YAPP', size=10,
                bytes=10, result='DONE', reason='', port_id=0, ch=1, path='')


class TestHistorySelection(TkCase):
    def win(self):
        tree = ttk.Treeview(self.tk, columns=guiFT_Manager.HIST_COLS, show='headings')
        buttons = []
        win = SimpleNamespace(_tree_hist=tree, _hist={}, _hist_sig=None, _getTabStr=lambda key: key,
                              _hist_msg=SimpleNamespace(configure=lambda **kw: None),
                              _hist_buttons=lambda: buttons.append(1))
        win._hist_row = lambda: FileTransferManager._hist_row(win)
        return win, tree

    def refresh(self, win, entries):
        with mock.patch.object(guiFT_Manager.ft_history, 'entries', return_value=entries):
            FileTransferManager._refresh_history(win)

    def test_selection_stays_when_a_transfer_ends(self):
        win, tree = self.win()
        old = [entry(200.5, 'b.txt'), entry(100.25, 'a.txt')]          # newest first
        self.refresh(win, old)
        tree.selection_set(tree.get_children()[1])                      # a.txt
        self.assertEqual(win._hist_row()['name'], 'a.txt')
        self.refresh(win, [entry(300.0, 'c.txt')] + old)                # a transfer ended
        self.assertEqual(win._hist_row()['name'], 'a.txt')
        self.assertEqual([tree.set(i, 'file') for i in tree.get_children()], ['c.txt', 'b.txt', 'a.txt'])

    def test_selected_entry_pruned(self):
        win, tree = self.win()
        old = [entry(200.5, 'b.txt'), entry(100.25, 'a.txt')]
        self.refresh(win, old)
        tree.selection_set(tree.get_children()[1])
        self.refresh(win, [entry(300.0, 'c.txt'), old[0]])              # a.txt fell out of the history
        self.assertIsNone(win._hist_row())
        self.assertEqual([tree.set(i, 'file') for i in tree.get_children()], ['c.txt', 'b.txt'])

    def test_ids_stable_and_unique(self):
        same = entry(1.0, 'x.txt')
        a = hist_iids([same, dict(same)])
        self.assertEqual(len(set(a)), 2)
        self.assertEqual(hist_iids([entry(9.0, 'y.txt'), same, dict(same)])[1:], a)

    def test_ordered_sync(self):
        tree = ttk.Treeview(self.tk, columns=('a',), show='headings')
        sync_tree_ordered(tree, {'1': ('x',), '2': ('y',)})
        tree.selection_set('2')
        sync_tree_ordered(tree, {'3': ('z',), '2': ('y2',), '1': ('x',)})
        self.assertEqual(tree.get_children(), ('3', '2', '1'))
        self.assertEqual((tree.selection(), tree.item('2', 'values')), (('2',), ('y2',)))


class TestSendPauseTarget(TkCase):
    def setUp(self):
        super().setUp()
        self.ft_a = SimpleNamespace(param_wait=5, got=[])
        self.ft_b = SimpleNamespace(param_wait=7, got=[])
        for ft in (self.ft_a, self.ft_b):
            ft.request_wait = ft.got.append
        self.conns = {1: SimpleNamespace(ft_obj=self.ft_a, ft_queue=[]),
                      2: SimpleNamespace(ft_obj=self.ft_b, ft_queue=[])}
        self.row_a = {'key': id(self.ft_a), 'wait': 5, 'dir': 'TX'}
        self.row_b = {'key': id(self.ft_b), 'wait': 7, 'dir': 'TX'}

    def test_focus_out_after_click_on_another_row(self):
        var = tk.StringVar(self.tk, value='5')
        selected = [self.row_a]
        win = SimpleNamespace(_tx_wait_var=var, _wait_key=id(self.ft_a), _connections=lambda: self.conns,
                              _rows={str(id(self.ft_a)): self.row_a, str(id(self.ft_b)): self.row_b},
                              _selected_row=lambda: selected[0],
                              _selected_ft=lambda: (self.ft_a if selected[0] is self.row_a else self.ft_b))
        var.set('60')                       # typed for A
        selected[0] = self.row_b            # click on row B: the selection changes first ...
        FileTransferManager._tx_wait_combox_cmd(win)        # ... then FocusOut of the box
        self.assertEqual((self.ft_a.got, self.ft_b.got), ([60], []))

    def test_box_follows_the_row_only_when_not_typed_into(self):
        spin = ttk.Spinbox(self.tk)
        other = ttk.Entry(self.tk)
        var = tk.StringVar(self.tk)
        cfg = SimpleNamespace(configure=lambda **kw: None)
        box = SimpleNamespace(winfo_manager=lambda: 'pack', pack=lambda **kw: None, pack_forget=lambda: None)
        focus = [other]
        win = SimpleNamespace(_abort_btn=cfg, _pause_btn=cfg, _spin=spin, _wait_box=box, _tx_wait_var=var,
                              _getTabStr=lambda key: key, focus_get=lambda: focus[0], _wait_key=None)
        row_a = dict(self.row_a, can_abort=True, can_pause=True, state='ft_st_run')
        row_b = dict(self.row_b, can_abort=True, can_pause=True, state='ft_st_run')
        FileTransferManager._set_controls(win, row_a)
        self.assertEqual((var.get(), win._wait_key), ('5', id(self.ft_a)))
        focus[0] = spin                     # typing in the box
        var.set('60')
        FileTransferManager._set_controls(win, row_b)
        self.assertEqual((var.get(), win._wait_key), ('60', id(self.ft_a)))
        focus[0] = other                    # applied, focus elsewhere: the box shows B
        FileTransferManager._set_controls(win, row_b)
        self.assertEqual((var.get(), win._wait_key), ('7', id(self.ft_b)))
        rx = dict(row_b, dir='RX')
        FileTransferManager._set_controls(win, rx)
        self.assertIsNone(win._wait_key)


if __name__ == '__main__':
    unittest.main()
