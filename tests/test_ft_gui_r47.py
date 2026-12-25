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

from core.ui_port.ft_port import link_alive
from gui.ft import guiFileTX, guiFT_Manager
from gui.ft.guiFileTX import FileSend
from gui.ft.guiFT_Manager import FileTransferManager, hist_iids, sync_tree_ordered

try:
    from tests.ft_facade_fake import Facade
except ImportError:
    from ft_facade_fake import Facade


def live_conn(**kw):
    """ a connection as the core holds it: state 5 (ready) unless given """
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


class Core:
    """ the facade as the dialog sees it (gui/guiMain/ui_access): ft_offer answers, ft.send calls collected """
    def __init__(self, alive=True, usable=True):
        self.offer = dict(ch_id=3, peer='MD1ABC', direct=True, usable=usable, alive=alive,
                          auto_protocol='AutoBin', why='ft_proto_auto_why_bin', baud=1200, protocols=['AutoBin'])
        self.sent = []
        self._patches = [mock.patch.object(guiFileTX.ui_access, 'core_call_then', self.call_then),
                         mock.patch.object(guiFileTX.ui_access, 'core_query', self.query)]

    def query(self, owner, name, **args):
        assert name == 'ft_offer', name
        return dict(self.offer) if self.offer else None

    def call_then(self, owner, name, done, **args):
        self.sent.append((name, args, done))
        return len(self.sent)

    def __enter__(self):
        for p in self._patches:
            p.__enter__()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.__exit__(*exc)


def send_win(core, paths):
    closed = []
    win = SimpleNamespace(ch_id=3, offer=dict(core.offer) if core.offer else None, _main_win='main', _job=0,
                          _files={f'i{n}': (p, 1) for n, p in enumerate(paths)}, _msg='msg',
                          _getTabStr=lambda key: f'<{key}>', destroy_win=lambda: closed.append(1),
                          chosen_protocol=lambda: 'AutoBin', _get_wait=lambda: 0, _change_settings=lambda: None)
    for name in ('_bad_files', '_alive', '_usable', '_ask_offer', '_sent'):
        setattr(win, name, getattr(FileSend, name).__get__(win))
    return win, closed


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
    """ the check itself lives in the core now (core/ui_port/ft_port.link_alive, ft_offer 'alive') """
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


class TestOkAfterLinkLoss(TmpDir):
    def test_message_dialog_stays_nothing_sent(self):
        path = self.file('a.txt')
        with Core(alive=False) as core, Shown() as shown:
            win, closed = send_win(core, [path])
            FileSend._ok_btn_cmd(win)
        self.assertEqual(shown.calls, [('down', '<ft_send_link_gone>')])
        self.assertEqual((core.sent, closed), ([], []))
        self.assertEqual(len(win._files), 1)

    def test_link_ready_as_before(self):
        path = self.file('a.txt')
        with Core() as core:
            win, closed = send_win(core, [path])
            FileSend._ok_btn_cmd(win)
            FileSend._ok_btn_cmd(win)                       # a second OK while the answer is on the way: nothing
            self.assertEqual(len(core.sent), 1)
            name, args, done = core.sent[0]
            self.assertEqual((name, args), ('ft.send', dict(ch_id=3, paths=[path], protocol='AutoBin', zip=False,
                                                            tx_wait=0)))
            self.assertEqual(closed, [])                    # open until the core has queued them
            done(True, '')
        self.assertEqual((closed, win._files, win._job), ([1], {}, 0))

    def test_core_refuses_dialog_stays(self):
        path = self.file('a.txt')
        with Core() as core, Shown() as shown:
            win, closed = send_win(core, [path])
            FileSend._ok_btn_cmd(win)
            core.sent[0][2](False, 'ft_send_files_bad: a.txt')
            FileSend._ok_btn_cmd(win)
            core.sent[1][2](False, 'disk on fire')
        self.assertEqual(shown.calls, [('down', '<ft_send_files_bad>'), ('down', '<ft_send_failed>')])
        self.assertEqual((closed, len(win._files), win._job), ([], 1, 0))
        self.assertEqual(guiFileTX.error_key('ft_send_zip_error: x: y'), ('ft_send_zip_error', 'x: y'))

    def test_no_core(self):
        path = self.file('a.txt')
        with Core() as core, Shown() as shown, \
                mock.patch.object(guiFileTX.ui_access, 'core_call_then', lambda *a, **kw: 0):
            win, closed = send_win(core, [path])
            FileSend._ok_btn_cmd(win)
        self.assertEqual((shown.calls, closed, win._job), ([('down', '<ft_send_no_conn>')], [], 0))


class TestLinkWatch(unittest.TestCase):
    def win(self, core):
        calls = SimpleNamespace(after=[], btn=[], settings=0)
        win, _closed = send_win(core, [])
        win._watch_id = 'x'
        win._add_btn = SimpleNamespace(configure=lambda **kw: calls.btn.append(kw))
        win.after = lambda ms, fn: calls.after.append(ms) or 'next'
        win._change_settings = lambda: setattr(calls, 'settings', calls.settings + 1)
        win._watch_link = lambda: None              # the timer callback (only handed to after here)
        return win, calls

    def test_link_goes_while_open(self):
        with Core() as core, Shown() as shown:
            win, calls = self.win(core)
            FileSend._watch_link(win)                   # still there: look again
            self.assertEqual((shown.calls, calls.after, win._watch_id), ([], [guiFileTX.LINK_WATCH_MS], 'next'))
            core.offer['alive'] = False
            FileSend._watch_link(win)                   # gone: message, add off, OK state again, no new timer
        self.assertEqual(shown.calls, [('down', '<ft_send_link_gone>')])
        self.assertEqual((calls.btn, calls.settings, len(calls.after), win._watch_id),
                         ([{'state': 'disabled'}], 1, 1, None))

    def test_connection_gone_from_the_core(self):
        with Core() as core, Shown() as shown:
            win, calls = self.win(core)
            core.offer = None                           # the channel has no connection any more
            FileSend._watch_link(win)
        self.assertEqual((shown.calls, win.offer['alive'], win._watch_id), ([('down', '<ft_send_link_gone>')],
                                                                            False, None))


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
        with Core() as core, Shown() as shown:
            win, closed = send_win(core, paths)
            FileSend._ok_btn_cmd(win)
        self.assertEqual(shown.calls, [('down', '<ft_send_files_bad>')])
        self.assertEqual((core.sent, closed), ([], []))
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
        win._owner = 'main'
        win._query = lambda query, /, **args: FileTransferManager._query(win, query, **args)
        return win, tree

    def refresh(self, win, entries):
        """ the history as the core answers it (query ft.history) """
        from ax25.ax25_ft import ft_history
        with Facade(), mock.patch.object(ft_history, 'entries', return_value=entries):
            FileTransferManager._refresh_history(win)

    def test_unreadable_history_is_a_reason(self):
        from ax25.ax25_ft import ft_history
        with Facade() as facade, mock.patch.object(ft_history, 'entries', side_effect=OSError('disk')):
            got = facade.core_query('main', 'ft.history')
        self.assertEqual((got['ok'], got['reason'], tuple(got['entries'])), (False, 'ft_hist_unreadable', ()))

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
        win = SimpleNamespace(_tx_wait_var=var, _wait_key=id(self.ft_a), _owner='main',
                              _rows={str(id(self.ft_a)): self.row_a, str(id(self.ft_b)): self.row_b},
                              _selected_row=lambda: selected[0])
        win._call = lambda command, done=None, /, **args: FileTransferManager._call(win, command, done, **args)
        var.set('60')                       # typed for A
        selected[0] = self.row_b            # click on row B: the selection changes first ...
        with Facade(self.conns):
            FileTransferManager._tx_wait_combox_cmd(win)    # ... then FocusOut of the box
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
