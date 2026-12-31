""" Box mail list (DEV-GUI): side tab and reading window. R62b (BBS-146): the lists come from the core's hub
(core/boxmail/hub.py) over the facade; here the seam BoxMailView.SOURCE asks a real hub directly (HubSource), the
hub is fed as the RX/TX path does it (boxmail_tap, then the core tick). The QSO window feeds nothing. """
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from cfg.string_tab import STR_TABLE
from core.boxmail import hub as hub_mod
from core.boxmail.store import BoxMailStore
from cfg.popt_config import POPT_CFG
from gui.boxmail import hook, model
from gui.gui_classes import guiCL_fit
from gui_fake_client import FakeUiClient
from test_boxmail_core import ROWS, popt_list, popt_read

TR = lambda k: STR_TABLE[k][1] if k in STR_TABLE else k  # noqa: E731 - English


class FakeConn:
    def __init__(self, own='MD1USR', box='MD1BBS', ch=1):
        self.my_call_str, self.to_call_str, self.ch_index = own, box, ch
        self.user_db_ent = NS(Encoding='CP437')
        self.sent = []

    def send_data(self, data, gui_echo=True, file_trans=False, use_prp=False):
        self.sent.append(data)

    def fill_entry(self, entry):
        """ stands in for the QSO window's ConnView (A12: an entry with its station wins) - the real one """
        from gui.guiMain.frames.guiMain_QsoFrame import ConnView
        ConnView.fill_entry(self, entry)


class ConnClient(FakeUiClient):
    """ Fern-GUI S2: the view reaches the channel only through the UiClient - rows and the command chan.send are
        made from the test's FakeConn objects, the command does what the core's chan.send does """

    def __init__(self, conns):
        super().__init__()
        self._conns = conns

    def snapshot_version(self, name):
        return 0                                    # no cached snapshot: the test changes conns between reads

    def query(self, name, /, **args):
        self.queries.append((name, args))
        if name == 'channels':
            return {ch: {'ch_id': ch, 'my_call': c.my_call_str, 'to_call': c.to_call_str}
                    for ch, c in self._conns.items()}
        if name == 'channel_detail':
            conn = self._conns.get(args['ch_id'])
            ent = getattr(conn, 'user_db_ent', None)
            return {'userdb': {'encoding': ent.Encoding} if ent else None} if conn else None
        return super().query(name, **args)

    def call(self, name, /, **args):
        job = super().call(name, **args)
        if name == 'chan.send':
            self._conns[args['ch_id']].send_data(args['text'].replace('\n', '\r').encode(args['encoding'], 'ignore'),
                                                 use_prp=args['use_prp'])
        return job


class HubSource:
    """ BoxMailView.SOURCE for the tests: the facade's answers from a real hub, at once """
    known = ()

    def __init__(self, hub):
        self._hub = hub

    def __call__(self, _gui_root):
        return self

    def boxes(self, done):
        done(True, '', [[o, b] for o, b in self.known])

    def rows(self, own, box, done):
        rows, unstored = self._hub.rows(own, box)
        done(True, '', {'rows': {str(n): r for n, r in rows.items()}, 'unstored': unstored})

    def read(self, own, box, nr, done):
        done(True, '', {'text': self._hub.read(own, box, nr), 'cut': False})

    def delete(self, own, box, nr, done):
        done(True, '', self._hub.delete(own, box, nr))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self._stores = {}
        self.hub = hub_mod.BoxMailHub(enabled=lambda: True, store_for=self._store)
        hub_mod.attach(None, self.hub)
        self.addCleanup(hub_mod.detach)
        self.source = HubSource(self.hub)
        self.conn = FakeConn()
        self.conns = {}
        # Fern-GUI S2: the page reads the snapshots and sends with chan.send - the core's own code over self.conns
        from gui_fake_client import CoreRowsClient
        self.root_ns = NS(channel_index=1, ui_client=CoreRowsClient(lambda: self.conns, run_commands=True))

    def _store(self, own):
        if own not in self._stores:
            self._stores[own] = BoxMailStore(os.path.join(self.dir, own, 'boxmail')) if own == 'MD1USR' else None
        return self._stores[own]

    def feed(self, conn, kind, data):
        """ the core: the connection's RX/TX path, then the core tick """
        hub_mod.boxmail_tap(conn, kind, data)
        hub_mod.tick()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestHook(_Base):
    def test_core_decodes_with_station_encoding(self):
        self.feed(self.conn, 'RX', popt_list(ROWS).encode('CP437'))
        self.assertEqual(sorted(self._store('MD1USR').rows('MD1BBS')), [11, 12, 123456])

    def test_tap_never_raises(self):
        bad = NS(user_db_ent=None)               # no calls, no channel: logged, QSO output goes on
        hub_mod.boxmail_tap(bad, 'RX', b'x\r')

    def test_core_tick_settles_with_tab_hidden(self):
        self.feed(self.conn, 'TX', b'R 12\r')
        self.feed(self.conn, 'RX', popt_read(12).encode())
        self.hub.observer._clock = lambda: 1e12
        hub_mod.tick()
        self.assertTrue(self._store('MD1USR').rows('MD1BBS')[12]['complete'])

    def test_not_bytes_ignored(self):
        self.feed(self.conn, 'RX', 'text')
        self.assertEqual(self._store('MD1USR').rows('MD1BBS'), {})

    def test_gui_feed_and_tick_do_nothing(self):
        hook.feed(self.root_ns, self.conn, 'RX', popt_list(ROWS).encode('CP437'))
        hook.tick(self.root_ns)
        hub_mod.tick()
        self.assertEqual(self._store('MD1USR').rows('MD1BBS'), {})

    def test_switch_missing_means_on(self):
        with mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', return_value=None):
            self.assertTrue(hook.is_enabled())
        with mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', return_value=False):
            self.assertFalse(hook.is_enabled())

    def test_spooler_feeds_nothing(self):
        """ R62b: the QSO window passes RX/TX on as before, the box mail list is the core's (one writer) """
        from gui.guiMain.frames import guiMain_QsoFrame as qf
        frame = qf.QsoFrame.__new__(qf.QsoFrame)
        frame._gui_root = self.root_ns
        calls = []
        frame._update_qso_rx = lambda conn, data: calls.append(('rx', data))
        frame._update_qso_tx = lambda conn, data: calls.append(('tx', data))
        # Fern-GUI S2: entries of the QSO stream (core/ui_port/streams.py) for the channel of the connection
        frame.conn_view = lambda ch_id, uid: self.conn
        frame.spool_entries(self.conn.ch_index, [{'dir': 'TX', 'uid': 'u1', 'raw': b'R 12\r'.hex()},
                                                 {'dir': 'RX', 'uid': 'u1', 'raw': popt_list(ROWS).encode().hex()}])
        hub_mod.tick()
        self.assertEqual([c[0] for c in calls], ['tx', 'rx'])
        self.assertEqual(self._store('MD1USR').rows('MD1BBS'), {})


class TestModel(unittest.TestCase):
    def test_can_read(self):
        self.assertEqual(model.can_read(None, ('A', 'B'), ('A', 'B')), 'bxm_why_select')
        self.assertEqual(model.can_read(1, ('A', 'B'), ('', '')), 'bxm_why_no_conn')
        self.assertEqual(model.can_read(1, ('A', 'B'), ('A', 'C')), 'bxm_why_other_box')
        self.assertEqual(model.can_read(1, ('A', 'B'), ('A', 'B')), '')
        self.assertEqual(model.read_command(7), 'R 7\r')

    def test_table_rows(self):
        rows = {1: {'flag': 'B', 'frm': 'X', 'title': 't'},
                2: {'flag': 'PN', 'frm': 'Y', 'title': 'u', 'stored': True, 'complete': True},
                3: {'flag': 'P', 'stored': True, 'complete': False}}
        out = model.table_rows(rows)
        self.assertEqual([nr for nr, _v in out], [3, 2, 1])
        self.assertEqual(out[1][1][1], 'PN ✓')
        self.assertEqual(out[0][1][1], 'P …')
        self.assertEqual([nr for nr, _v in model.table_rows(rows, only_local=True)], [3, 2])
        self.assertEqual([nr for nr, _v in model.table_rows(rows, only_new=True)], [2])

    def test_known_boxes(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, 'MD1USR', 'boxmail', 'MD1BBS'))
            open(os.path.join(d, 'MD1USR', 'boxmail', 'MD1BBS', 'index.json'), 'w').close()
            os.makedirs(os.path.join(d, 'MD2USR'))
            os.makedirs(os.path.join(d, '.x', 'boxmail', 'MD1BBS'))
            self.assertEqual(hub_mod.known_boxes(d), [('MD1USR', 'MD1BBS')])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_texts_exist(self):
        import ast
        import inspect
        from gui.boxmail import view
        src = inspect.getsource(view) + inspect.getsource(model)
        keys = {n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant)
                and isinstance(n.value, str) and n.value.startswith('bxm_')}
        self.assertGreater(len(keys), 20)
        for key in keys | {'bxm_side_tab'}:
            self.assertIn(key, STR_TABLE, key)
            self.assertEqual(len(STR_TABLE[key]), 11, key)


class TestView(_Base):
    def setUp(self):
        super().setUp()
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.withdraw()
        from gui.boxmail.view import BoxMailView
        self.kb = mock.patch.object(BoxMailView, 'SOURCE', self.source)
        self.kb.start()
        self.view = BoxMailView(self.tk, self.root_ns, TR)
        self.view.pack(fill='both', expand=True)

    def tearDown(self):
        self.kb.stop()
        self.tk.destroy()
        super().tearDown()

    def test_switch_keep_the_list(self):
        """ KOORDINATION>GUI-107: the switch gui_parm_boxmail_on on the page, saved at once """
        saved = []
        with mock.patch.object(POPT_CFG, 'load_guiPARM_main', return_value={'x': 1}), \
                mock.patch.object(POPT_CFG, 'set_CFG_by_key', side_effect=lambda *a: saved.append(a)), \
                mock.patch.object(POPT_CFG, 'save_guiPARM_main', side_effect=AssertionError('direct')):
            self.view._on.set(False)
            self.view._on_switch()
        # through the config mirror (GUI area gui_main_parm, Fern-GUI S2), not POPT_CFG.save_guiPARM_main
        self.assertEqual(saved, [('gui_main_parm', {'x': 1, 'gui_parm_boxmail_on': False})])
        self.assertEqual(self.view._on_box.cget('text'), TR('bxm_switch'))

    def _tick(self):
        self.view._next_list = 0.0                  # the test does not wait POLL_S
        self.view.tasker()
        self.tk.update_idletasks()

    def test_unstored_list_is_said(self):
        """ gap audit R42 L30: no room for the box folder - the page says it, not only the log """
        from core.boxmail.store import MAX_BOXES
        self.conns[1] = self.conn
        self.feed(self.conn, 'RX', popt_list(ROWS).encode('CP437'))
        self._tick()
        self.assertNotIn(TR('bxm_unstored').format(MAX_BOXES), self.view._state.cget('text'))
        with mock.patch.object(BoxMailStore, 'is_unstored', lambda _s, box: box == 'MD1BBS'):
            self._tick()
        text = self.view._state.cget('text')
        self.assertIn(TR('bxm_count').format(3), text)
        self.assertIn(TR('bxm_unstored').format(MAX_BOXES), text)

    def test_list_and_read(self):
        self.conns[1] = self.conn
        self.feed(self.conn, 'RX', popt_list(ROWS).encode('CP437'))
        self._tick()
        self.assertEqual(self.view._tree.get_children(), ('123456', '12', '11'))
        self.assertEqual(self.view._box_var.get(), model.box_label('MD1USR', 'MD1BBS'))
        self.assertIn('disabled', self.view._btn_read.state())
        self.view._tree.selection_set('12')
        self.view._update_buttons()
        self.assertNotIn('disabled', self.view._btn_read.state())
        self.assertIn('disabled', self.view._btn_open.state())
        self.view._on_double()                                   # not local: sends R 12 at once
        self.assertEqual(self.conn.sent, [b'R 12\r'])
        self.feed(self.conn, 'TX', self.conn.sent[0])  # TX echo, as the spooler gives it
        self.feed(self.conn, 'RX', popt_read(12).encode('CP437'))
        self.hub.observer._clock = lambda: 1e12        # end marker settled
        hub_mod.tick()
        self._tick()
        self.assertEqual(self.view._tree.selection(), ('12',))
        self.assertIn('✓', self.view._tree.item('12', 'values')[1])
        self.view._on_double()                                   # local now: opens, sends nothing
        self.assertEqual(len(self.conn.sent), 1)
        win = self.view._read_win
        self.assertTrue(win.winfo_exists())
        self.assertIn('second line', win._text.get('1.0', 'end'))
        self.assertIn('12', win.title())

    def test_unknown_station_encoding_sends_utf8(self):
        self.conns[1] = self.conn
        self.conn.user_db_ent = NS(Encoding='EBCDIC-NONE')
        self.feed(self.conn, 'RX', popt_list(ROWS).encode())
        self._tick()
        self.view._tree.selection_set('12')
        self.view._update_buttons()
        self.view._read()
        self.assertEqual(self.conn.sent, [b'R 12\r'])
        self.assertEqual(self.root_ns.ui_client.calls[-1][1]['encoding'], 'UTF-8')

    def test_other_box_does_not_send(self):
        self.conns[1] = self.conn
        self.feed(self.conn, 'RX', popt_list(ROWS).encode())
        self._tick()
        self.conns[1] = FakeConn(box='MD2BBS')
        self.view._box = ('MD1USR', 'MD1BBS')                    # user keeps the old box chosen
        self.view._seen_conn = model.conn_box(self.conns[1])
        self.view._refresh()
        self.view._tree.selection_set('12')
        self.view._update_buttons()
        self.view._read()
        self.assertEqual(self.conns[1].sent, [])
        self.assertEqual(self.view._why, 'bxm_why_other_box')

    def test_delete_local(self):
        self.conns[1] = self.conn
        store = self._store('MD1USR')
        store.save_msg('MD1BBS', 5, 'a\nb\nc', True)
        self._tick()
        self.view._tree.selection_set('5')
        with mock.patch('gui.boxmail.view.messagebox.askyesno', return_value=True):
            self.view._delete()
        self.assertEqual(store.read_msg('MD1BBS', 5), '')

    def test_hint_while_nothing_seen(self):
        """ KOORDINATION>GUI-97: connected to a box, no list yet -> the tab says what to do, not '0 entries' """
        self.conns[1] = self.conn
        self._tick()
        self.assertIn('MD1BBS', self.view._state.cget('text'))
        self.assertIn('L, LM', self.view._state.cget('text'))
        self.feed(self.conn, 'RX', popt_list(ROWS).encode('CP437'))
        self._tick()
        self.assertEqual(self.view._state.cget('text'), TR('bxm_count').format(3))

    def test_fits_side_width(self):
        """ side tab width (Monitor pages are 300 px): the main frame does not scroll, only the table """
        self.tk.deiconify()
        self.tk.geometry('300x420')
        self.conns[1] = self.conn
        self.feed(self.conn, 'RX', popt_list(ROWS).encode())
        self._tick()
        self.tk.update()
        self.assertEqual(guiCL_fit.overflow(self.tk), [], guiCL_fit.overflow(self.tk))
        # narrow: the switch on a line of its own unless it fits beside the filters (a narrower font: Windows fit)
        self.assertEqual(self.view.switch_inline, self.switch_fits())
        self.assertEqual(self.view.buttons_wrapped, self.view._buttons_width() > self.view.winfo_width())

    def switch_fits(self) -> bool:
        view = self.view
        return view._flt.winfo_reqwidth() + 12 + view._on_box.winfo_reqwidth() <= view.winfo_width()

    def test_buttons_wrap_when_narrow_fit(self):
        """ KOORDINATION>BBS-268: 'Delete' goes to a second row when the three buttons do not fit, and back """
        self.tk.deiconify()
        self.tk.geometry('900x420')
        self.tk.update()
        narrow = max(120, self.view._buttons_width() - 10)     # just too narrow in every font
        self.tk.geometry(f'{narrow}x420')
        self.tk.update()
        self.assertTrue(self.view.buttons_wrapped)
        self.assertEqual(self.view._btn_del.grid_info()['row'], 1)
        # the button row fits (the table's columns at 240 px are the table's own scroll, not this test's)
        self.assertEqual([o for o in guiCL_fit.overflow(self.tk) if str(self.view._btns) in o[0]], [])
        self.assertLessEqual(self.view._btns.winfo_reqwidth(), self.view.winfo_width())
        self.tk.geometry('900x420')
        self.tk.update()
        self.assertFalse(self.view.buttons_wrapped)
        self.assertEqual(self.view._btn_del.grid_info()['row'], 0)

    def test_switch_inline_when_wide(self):
        """ R65: wide (upper side frame at 1280x720, ~900 x 178 px) the switch sits in the filter row: one line
            less, every widget still shown, nothing cut; narrow again it goes back below (counter check) """
        self.tk.deiconify()
        self.tk.geometry('900x178')
        self.tk.update()
        self.assertTrue(self.view.switch_inline)
        self.assertEqual(self.view._on_box.grid_info()['row'], 2)
        self.assertTrue(self.view._on_box.winfo_ismapped())
        self.assertEqual(guiCL_fit.overflow(self.tk), [], guiCL_fit.overflow(self.tk))
        self.tk.geometry('240x420')            # narrow for every font (the Windows fit's Selawik too)
        self.tk.update()
        self.assertFalse(self.view.switch_inline)
        self.assertEqual(self.view._on_box.grid_info()['row'], 5)


if __name__ == '__main__':
    unittest.main()
