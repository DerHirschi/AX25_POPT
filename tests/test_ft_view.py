import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""S6: Tk-free view model of the file transfer windows (gui/ft/ft_view.py) and a smoke test of the windows."""
import datetime
import os
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import ft_ask, ft_status
from gui.ft import ft_view

try:
    from tests.ft_facade_fake import Facade
except ImportError:
    from ft_facade_fake import Facade


def conn(ch=1, call='MD1ABC', incoming=True, didadit=False, queue=(), running=None):
    return SimpleNamespace(ch_index=ch, to_call_str=call, to_call_str_add=call, is_link_remote=False,
                           cli_remote=incoming, port_id=0, port_name='P0', ft_queue=list(queue), ft_obj=running,
                           cli=SimpleNamespace(stat_identifier=SimpleNamespace(didadit=didadit)))


def ft(name='a.txt', direction='TX', started=True, done=False, pause=False, size=1000, sent=250):
    obj = SimpleNamespace(param_filename=f'/x/{name}', dir=direction, param_protocol='AutoBin',
                          raw_data_len=size, time_start=1.0 if started else 0, done=done, pause=pause,
                          param_wait=5, ask_req=None, _init_pending=False, ri_spec=None, e=False, class_protocol=None,
                          abort=False,
                          get_ft_can_pause=lambda: True, get_ft_active_status=lambda: not done)
    obj.get_ft_infos = lambda: (sent / size * 100, size, sent, datetime.timedelta(seconds=10),
                                datetime.timedelta(seconds=30), 200)
    return obj


class TestFormat(unittest.TestCase):
    def test_fmt_secs(self):
        self.assertEqual([ft_view.fmt_secs(v) for v in (0, 59, 61, 3661, None, -1, 'x')],
                         ['0:00', '0:59', '1:01', '1:01:01', '--:--', '--:--', '--:--'])

    def test_progress_bar(self):
        self.assertEqual(ft_view.progress_bar(50, 4), '▮▮▯▯  50.0 %')
        self.assertEqual(ft_view.progress_bar(250, 2), '▮▮ 100.0 %')
        self.assertEqual(ft_view.progress_bar('x', 2), '▯▯   0.0 %')

    def test_estimate(self):
        self.assertEqual(ft_view.estimate_seconds(900, 1200), 10)       # 7200 bits / 720 usable baud
        self.assertIsNone(ft_view.estimate_seconds(900, 0))
        self.assertIsNone(ft_view.estimate_seconds(None, 1200))


GET_DE = lambda key: __import__('fnc.str_fnc', fromlist=['get_strTab']).get_strTab(key, 0)     # noqa: E731


class TestStatusModule(unittest.TestCase):
    """ F5.3 E3 / R58: the formats live in ax25/ax25_ft/ft_fmt.py (pure); ft_status and ft_view re-export them,
        the status part with core state (rows, questions) is reached only through the facade """

    def test_same_objects(self):
        from ax25.ax25_ft import ft_fmt
        for name in ('history_rows', 'reason_text', 'fmt_size', 'fmt_secs', 'progress_bar', 'can_show', 'can_allow',
                     'REASON_KEYS', 'REASON_PREFIX_KEYS'):
            self.assertIs(getattr(ft_view, name), getattr(ft_fmt, name), name)
            self.assertIs(getattr(ft_status, name), getattr(ft_fmt, name), name)
        for name in ('active_rows', 'find_ft', 'pending_ask', 'answer', 'peer', 'auto_protocol', 'download_dir'):
            self.assertFalse(hasattr(ft_view, name), name)

    def test_no_tk_no_gui(self):
        import subprocess
        import sys
        code = ("import sys; sys.modules['tkinter'] = None; import ax25.ax25_ft.ft_status; "
                "bad = sorted(m for m in sys.modules if m == 'gui' or m.startswith('gui.')); print(bad); "
                "sys.exit(1 if bad else 0)")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = subprocess.run([sys.executable, '-c', code], cwd=root, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, POPT_LOG_LEVEL='CRITICAL'))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr[-2000:])


class TestSizeAndReason(unittest.TestCase):
    """ GUI>FILETRANSFER-2 SOLL-1 and SOLL-3 """

    def test_fmt_size(self):
        self.assertEqual(ft_view.fmt_size(812), '812 B')
        self.assertEqual(ft_view.fmt_size(12800), '12.50 KiB')
        self.assertEqual(ft_view.fmt_size(9120000), '8.70 MiB')
        self.assertEqual(ft_view.fmt_size(1024 * 1024), '1.00 MiB')             # from 1 MiB on: MiB
        self.assertEqual(ft_view.fmt_size(None), '0 B')
        self.assertEqual(ft_view.fmt_size('x'), '0 B')
        self.assertTrue(ft_view.fmt_size(2048, GET_DE).endswith(' KiB'))

    def test_reason_translated(self):
        from ax25.ax25_ft import ft_rx_guard as g
        for raw in (g.REASON_DENIED, g.REASON_SIZE, g.REASON_SPACE, g.REASON_STORE, g.REASON_HEADER,
                    g.REASON_BATCH, 'not accepted', 'MD5 of the received file differs', 'gzip data damaged',
                    'cannot read the partial file: [Errno 5] x'):
            text = ft_view.reason_text(raw, GET_DE)
            self.assertNotEqual(text, raw, raw)
            self.assertFalse(text.startswith('ft_'), raw)                       # a key that exists
        self.assertEqual(ft_view.reason_text('File too large', GET_DE), 'Datei zu groß')
        self.assertEqual(ft_view.reason_text('local: Timeout', GET_DE),
                         'hier abgebrochen: keine Antwort')
        self.assertEqual(ft_view.reason_text('local', GET_DE), 'hier abgebrochen')
        self.assertEqual(ft_view.reason_text('peer: Disk voll', GET_DE), 'Gegenstelle: Disk voll')  # peer text
        self.assertEqual(ft_view.reason_text('Platte voll', GET_DE), 'Platte voll')
        self.assertEqual(ft_view.reason_text('', GET_DE), '')

    def test_every_reason_key_has_a_text(self):
        from cfg.string_tab_ft import STR_TABLE_FT
        keys = set(ft_view.REASON_KEYS.values()) | set(ft_view.REASON_PREFIX_KEYS.values()) | \
            {'ft_rsn_local', 'ft_rsn_peer', 'ft_unit_b', 'ft_unit_kib', 'ft_unit_mib'}
        self.assertEqual(sorted(k for k in keys if k not in STR_TABLE_FT), [])


class TestActiveRows(unittest.TestCase):
    def setUp(self):
        ft_ask.clear()
        self.addCleanup(ft_ask.clear)

    def test_running_first_then_queue(self):
        run, queued = ft('run.bin'), ft('next.bin', started=False)
        rows = ft_status.active_rows({1: conn(running=run, queue=[queued])})
        self.assertEqual([(r['name'], r['state']) for r in rows], [('run.bin', 'ft_st_run'),
                                                                   ('next.bin', 'ft_st_wait')])
        self.assertEqual((rows[0]['done'], rows[0]['size'], rows[0]['rest']), (250, 1000, '0:30'))
        self.assertTrue(rows[0]['bar'].endswith('25.0 %'))
        self.assertEqual((rows[1]['bar'], rows[1]['rest']), ('', ''))
        self.assertEqual(rows[0]['key'], id(run))
        # R22c NIT-1: plain values only; a command finds the transfer again by its key
        self.assertNotIn('ft', rows[0])
        connections = {1: conn(running=run, queue=[queued])}
        self.assertIs(ft_status.find_ft(connections, id(queued)), queued)
        self.assertIsNone(ft_status.find_ft(connections, 12345))
        self.assertIsNone(ft_status.find_ft(None, id(run)))

    def test_rx_target_name(self):
        rx = ft('ann.bin', direction='RX')
        rx.class_protocol = SimpleNamespace(file=SimpleNamespace(name='ann_1.bin'))
        rows = ft_status.active_rows({1: conn(running=rx)})
        self.assertEqual(rows[0]['target'], 'ann_1.bin')
        self.assertEqual(ft_status.active_rows({1: conn(running=ft())})[0]['target'], '')

    def test_pause_done_and_ri_placeholder(self):
        rows = ft_status.active_rows({1: conn(running=ft(pause=True)), 2: conn(ch=2, running=ft(done=True))})
        self.assertEqual([r['state'] for r in rows], ['ft_st_pause', 'ft_st_DONE'])
        ri = ft()
        ri.ri_spec = 'X.TXT'
        self.assertEqual(ft_status.active_rows({1: conn(running=ri)}), [])

    def test_open_question_on_the_row(self):
        rx = ft('in.bin', direction='RX', started=False)
        req = ft_ask.set_available(True) or ft_ask.request('MD1ABC', True, 'in.bin', 10, 'AutoBin', 4, 0, 60)
        self.addCleanup(ft_ask.set_available, False)
        rx.ask_req = req
        rows = ft_status.active_rows({4: conn(ch=4, running=rx)})
        self.assertEqual(rows[0]['state'], 'ft_st_ask')
        self.assertEqual(rows[0]['ask']['ask_id'], req.ask_id)
        self.assertEqual(ft_status.pending_ask(4)['name'], 'in.bin')
        self.assertIsNone(ft_status.pending_ask(5))
        with mock.patch.object(ft_ask, 'remember_call') as remember:      # never the real deny list
            self.assertTrue(ft_status.answer(req.ask_id, 'never'))
        remember.assert_called_once_with('MD1ABC', False)
        self.assertEqual((req.decision, req.remember), (False, 'deny'))
        self.assertIsNone(ft_status.pending_ask(4))

    def test_broken_getters(self):
        bad = ft()
        bad.get_ft_infos = lambda: 1 / 0
        bad.get_ft_can_pause = None
        row = ft_status.active_rows({1: conn(running=bad)})[0]
        self.assertEqual((row['pct'], row['can_pause']), (0.0, False))


class TestHistoryAndSend(unittest.TestCase):
    def test_history_rows_and_buttons(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            path = fh.name
        self.addCleanup(os.unlink, path)
        entries = [dict(time=0, dir='RX', call='MD1ABC', direct=True, name='a', proto='Yapp', size=3,
                        result='REFUSED', reason='size'),
                   dict(time=0, dir='RX', call='MD2ABC', direct=False, name='b', proto='Yapp', size=3,
                        result='REFUSED'),
                   dict(time=0, dir='RX', call='MD3ABC', direct=True, name='c', proto='Bin', size=3,
                        result='DONE', path=path)]
        rows = ft_view.history_rows(entries)
        self.assertEqual([r['result'] for r in rows], ['ft_st_REFUSED', 'ft_st_REFUSED', 'ft_st_DONE'])
        self.assertEqual([ft_view.can_allow(r) for r in rows], [True, False, False])
        self.assertEqual([ft_view.can_show(r) for r in rows], [False, False, True])
        self.assertFalse(ft_view.can_allow(None))

    def test_auto_protocol(self):
        from core.ui_port.ft_port import auto_protocol      # the core decides it now (ft_offer, R58)
        self.assertEqual(auto_protocol(conn(didadit=True))[0], 'DIDADIT')
        self.assertEqual(auto_protocol(conn())[0], 'AutoBin')
        self.assertEqual(auto_protocol(None)[0], 'AutoBin')

    def test_open_folder_refuses_missing(self):
        self.assertFalse(ft_view.open_folder(''))
        self.assertFalse(ft_view.open_folder('/nonexistent/dir'))


class TestWindowsSmoke(unittest.TestCase):
    """ both windows build with a fake main window (no PoPT start) and refresh without error """

    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        ft_ask.clear()
        run = ft('big.bin')
        self.conn = conn(running=run, queue=[ft('next.txt', started=False)])
        opened = []
        self.tm = SimpleNamespace(open_window=opened.append, open_settings_window=opened.append,
                                  settings_win=None, FileSend_win=None)
        self.root = SimpleNamespace(main_win=self.tk, toplevel_manager=self.tm, style=None,
                                    get_conn=lambda: self.conn, channel_index=1)

    def tearDown(self):
        ft_ask.clear()
        self.tk.destroy()

    def test_manager(self):
        from gui.ft.guiFT_Manager import FileTransferManager
        facade = Facade({1: self.conn}).__enter__()          # the real ft_port queries against these connections
        self.addCleanup(facade.__exit__)
        win = FileTransferManager(self.root)
        self.assertIs(self.tm.settings_win, win)
        self.assertEqual(len(win._tree_act.get_children()), 2)
        first = win._tree_act.get_children()[0]
        win._tree_act.selection_set(first)
        win._show_details()
        self.assertEqual(str(win._abort_btn.cget('state')), 'normal')
        for page in (win._page_hist, win._page_share, win._page_active):
            win._tabs.select(page)
            win._refresh(force=True)
        self.assertEqual(win._tree_act.selection(), (first,))
        # commands look the transfer up now (NIT-1)
        got = []
        self.conn.ft_obj.request_pause = lambda: got.append('pause')
        self.conn.ft_obj.request_abort = lambda: got.append('abort')
        win._pause_btn_cmd()
        win._abort_btn_cmd()
        self.assertEqual(got, ['pause', 'abort'])
        # KANN-1: no send pause while a receive is selected; back in front of the buttons for a send
        row = dict(can_abort=True, can_pause=True, dir='RX', state='ft_st_run', wait=0)
        win._set_controls(row)
        self.assertEqual(win._wait_box.winfo_manager(), '')
        win._set_controls(row)                                  # stays hidden
        self.assertEqual(win._wait_box.winfo_manager(), '')
        win._set_controls(dict(row, dir='TX'))
        self.assertEqual(win._wait_box.master.pack_slaves()[:2], [win._wait_box, win._pause_btn])
        win._set_controls(dict(row, dir='RX'))
        win._set_controls(None)                                 # nothing selected: shown (disabled)
        self.assertEqual(win._wait_box.winfo_manager(), 'pack')
        self.assertEqual(str(win._spin.cget('state')), 'disabled')
        # SOLL-2: no fixed column narrower than its widest text
        from tkinter import font as tkfont
        fnt = tkfont.Font(root=win, name='TkDefaultFont', exists=True)
        for col, key in (('result', 'ft_st_REFUSED'), ('proto', None), ('dir', 'ft_dir_RX')):
            text = win._getTabStr(key) if key else 'DIDADIT'
            self.assertGreaterEqual(int(win._tree_hist.column(col, 'width')), fnt.measure(text), col)
        win.destroy_win()
        self.assertFalse(ft_ask.available())

    def test_row_tip_follows_the_row(self):
        from tkinter import ttk
        from gui.ft.ft_rowtip import RowTip
        tree = ttk.Treeview(self.tk, columns=('file',), show='headings')
        texts = {'a': '/x/a.bin', 'b': '/y/b.bin'}
        tip = RowTip(tree, texts.get)
        where = {'region': 'cell', 'row': 'a'}
        tree.identify_region = lambda x, y: where['region']        # not mapped: answer like Tk would
        tree.identify_row = lambda y: where['row']
        event = SimpleNamespace(x=5, y=7)
        tip._motion(event)
        self.assertEqual((tip.row, tip.text), ('a', '/x/a.bin'))
        self.assertIsNotNone(tip._after)                           # the tip is on its way
        where['row'] = 'b'
        tip._motion(event)
        self.assertEqual(tip.text, '/y/b.bin')
        where['region'] = 'heading'
        tip._motion(event)
        self.assertIsNone(tip.row)
        self.assertIsNone(tip._after)
        self.assertEqual(tip.text, '')
        tree.destroy()

    def offer(self):
        """ the facade of the main window: ft_offer of channel 1 as the core answers it, ft.send collected """
        from gui.ft import guiFileTX
        self.sent = []
        answer = dict(ch_id=1, peer='MD1ABC', direct=True, usable=True, alive=True, auto_protocol='AutoBin',
                      why='ft_proto_auto_why_bin', baud=1200, protocols=['AutoBin', 'Yapp'])
        for target, fake in (('core_query', lambda owner, name, **args: dict(answer) if args == {'ch_id': 1} else None),
                             ('core_call_then', lambda owner, name, done, **args: self.sent.append(
                                 (name, args, done)) or len(self.sent))):
            patch = mock.patch.object(guiFileTX.ui_access, target, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_send_dialog(self):
        from gui.ft.guiFileTX import FileSend
        self.offer()
        win = FileSend(self.root)
        self.assertEqual(win.title(), win._getTabStr('ft_send_title').format('MD1ABC', 1))
        self.assertIs(self.tm.FileSend_win, win)
        self.assertEqual(str(win._ok_btn.cget('state')), 'disabled')
        win.add_file(__file__)
        win.add_file(__file__)                                  # once
        win.add_file('/nonexistent/x')
        win._change_settings()
        self.assertEqual(len(win._files), 1)
        self.assertEqual(str(win._ok_btn.cget('state')), 'normal')
        self.assertEqual(win.chosen_protocol(), 'AutoBin')
        win.protocol_var.set('Yapp')
        self.assertEqual(win.chosen_protocol(), 'Yapp')
        # SOLL-3: one size format; SOLL-2: the buttons keep their text width in a narrow window
        iid = win._tree.get_children()[0]
        self.assertTrue(win._tree.item(iid, 'values')[1].endswith('KiB'))
        # KANN-3: only the name in the list, the whole path as the row's tooltip
        self.assertEqual(win._tree.item(iid, 'values')[0], os.path.basename(__file__))
        self.assertEqual(win.path_of(iid), __file__)
        self.assertEqual(win.path_of('nope'), '')
        self.assertIsNone(win._row_tip.row)
        win._row_tip._row = iid
        self.assertEqual(win._row_tip.text, __file__)
        win._row_tip._left()
        self.assertEqual(win._row_tip.text, '')
        # the button column is packed before the list: pack gives it its full width first (no window is mapped
        # here - mapping one made a later Tk test crash on ws, Python 3.11)
        files = win._tree.master
        self.assertIs(files.pack_slaves()[0], win._add_btn.master)
        self.assertEqual(win._add_btn.master.pack_info()['side'], 'right')
        win.destroy_win()
        self.assertIsNone(self.tm.FileSend_win)

    def test_send_dialog_zip(self):
        """ F5.5: 'pack as ZIP' is off when the window opens; on: ft.send with zip, the core packs one archive """
        from gui.ft import guiFileTX
        self.offer()
        win = guiFileTX.FileSend(self.root)
        self.assertFalse(win.zip_var.get())
        other = os.path.join(os.path.dirname(__file__), 'ft_loopback.py')
        win.add_file(__file__)
        win.add_file(other)
        win.zip_var.set(True)
        win._change_settings()
        self.assertIn('test_ft_view_2.zip', win._estimate.cget('text'))
        with mock.patch.object(guiFileTX.ft_zip, 'ZIP_MAX_FILES', 1):
            win._ok_btn_cmd()                               # limit: message, nothing sent, window stays
        self.assertEqual(self.sent, [])
        self.assertIn('more than 1 files', win._msg.cget('text'))
        win._ok_btn_cmd()
        self.assertEqual([(n, a) for n, a, _d in self.sent],
                         [('ft.send', dict(ch_id=1, paths=[__file__, other], protocol='AutoBin', zip=True,
                                           tx_wait=0))])
        self.assertEqual(str(win._ok_btn.cget('state')), 'disabled')      # until the core answered
        self.sent[0][2](True, '')
        self.assertIsNone(self.tm.FileSend_win)

if __name__ == '__main__':
    unittest.main()
