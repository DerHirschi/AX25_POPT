import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""U7-6 (KOORDINATION>USERDB-52): user DB window, tab "Stations" - frame "Learned link parameters", read only. The
records are read in a worker thread and shown by the Tk thread; without a store or with a DB error it says "not
available", with nothing learned it says so (and that learning is off, when it is). Fits in every language, both
window sizes and clam/alt/classic with +10 % fonts (P99: with the reception line and its time course shown). Calls invented (MD<n>xxx), temp data dir, no tiles."""
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain  # noqa: F401
from UserDB import peer_params as pp
from tests import test_gui_userdb_mh_fit as fx

NOW = int(time.time())


def record(call, port, sw='MD-Node 1.0 mit langer Versionsangabe', rx=True):
    rec = pp.empty_record(call, port, now=NOW - 86400)
    rec['links'] = 12
    for i in range(8):
        rec['samples']['t1'].append([4.0 + i * 0.25, 1.0, NOW - 600 + i, i])
        rec['samples']['resp'].append([0.4, 0.5, NOW - 500 + i, i])
        rec['samples']['t3'].append([180.0, 1.0, NOW - 400 + i, i])
        rec['samples']['n2'].append([10, 1.0, NOW - 300 + i, i])
    if rx:          # P99: reception samples of a Dire Wolf port - the fit tests then see the reception line too
        for i in range(12):
            rec['samples']['rx_level'].append([40 + (i * 7) % 30, 1.0, NOW - 7200 + i * 600, 0])
            rec['samples']['rx_fec'].append([1 if i % 4 == 0 else 0, 1.0, NOW - 7200 + i * 600, 0])
    rec.update(maxframe_min=4, paclen_min=236, modulo=8, dama=False, sw=sw, last_seen=NOW)
    return pp.normalize(rec)


class _Store:
    def __init__(self, records=None, error=None):
        self.records, self.error, self.calls = records or {}, error, []

    def get_all_ports(self, call):
        self.calls.append(call)
        if self.error:
            raise self.error
        return list(self.records.get(call, []))


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


class _Base(TmpDataDirMixin, unittest.TestCase):
    LANG = 1

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        self.lang = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=self.LANG)
        for patcher in (mock.patch.object(mv, 'shared_cache', lambda: fx._NoTiles()), self.lang):
            patcher.start()
            self.addCleanup(patcher.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        fx.fill_userdb(self.udb, 6)
        self.call = sorted(e.call_str for e in self.udb.db.values() if e.call_str != 'ALL')[0]
        self.store = _Store({self.call: [record(self.call, 1), record(self.call, 0)]})
        self.rw = fx.root_win(self.root, self.udb, fx.make_mh(3))
        self.rw.facade_core.get_peer_params = lambda: self.store

    def open(self):
        from gui.UserDB.guiUserDB import UserDB
        win = UserDB(self.rw, ent_key=self.call)
        self.addCleanup(fx.TestUserDBAndMHFit._close, win)
        return win

    def wait(self, frame, seconds=3.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.rw.ui_collector.drain()                    # the answer of the slow query (worker thread)
            self.root.update()
            if frame._tree.get_children() or frame._empty_var.get():
                return
            time.sleep(0.02)


class TestFrame(_Base):
    def test_rows_ports_and_info(self):
        win = self.open()
        frame = win._peer_params_frame
        self.wait(frame)
        self.assertEqual([self.call], self.store.calls[-1:])
        self.assertEqual(('0', '1'), tuple(frame._port_box.cget('values')))
        self.assertEqual('0', frame._port_var.get())
        rows = [frame._tree.item(i)['values'] for i in frame._tree.get_children()]
        self.assertEqual(['T1', 'Response time', 'T3', 'N2', 'MaxFrame', 'Paclen'], [r[0] for r in rows])
        self.assertEqual('at least 236', rows[5][1])
        self.assertIn('links 12', frame._info_var.get())
        self.assertEqual('', frame._empty_var.get())
        self.assertIn(frame, list(walk(win)))
        self.assertEqual(frame.cget('text'), 'Learned link parameters')

    def test_no_store_or_error(self):
        self.rw.facade_core.get_peer_params = lambda: None
        frame = self.open()._peer_params_frame
        self.wait(frame)
        self.assertEqual('Not available (no database).', frame._empty_var.get())
        self.assertFalse(frame._tree.get_children())
        self.store = _Store(error=RuntimeError('db gone'))
        self.rw.facade_core.get_peer_params = lambda: self.store
        with self.assertLogs('PoPT', 'WARNING'):
            frame.show(self.call)
            self.wait(frame)
        self.assertEqual('Not available (no database).', frame._empty_var.get())

    def test_nothing_learned_and_learning_off(self):
        self.store.records = {}
        frame = self.open()._peer_params_frame
        self.wait(frame)
        self.assertEqual('Nothing learned yet.', frame._empty_var.get())
        frame._learning_on = lambda: False
        frame.show(self.call)
        self.wait(frame)
        self.assertIn('switched off', frame._empty_var.get())

    def test_newer_selection_wins(self):
        frame = self.open()._peer_params_frame
        self.wait(frame)
        frame._token += 1                                  # a newer selection is under way
        frame._answer(frame._token - 1, [])                # the old answer arrives now
        self.assertEqual(6, len(frame._tree.get_children()))   # untouched


class TestNetSeen(_Base):
    def test_line_from_the_slow_query(self):
        """ R56: 'seen in the net' comes from the slow query userdb.net_seen ('---' until it answers) """
        with mock.patch('core.net_inventory.seen.net_seen_line', return_value='MD5XYZ 2 h') as line:
            win = self.open()
            end = time.monotonic() + 3.0
            while win._net_seen_var.get() != 'MD5XYZ 2 h' and time.monotonic() < end:
                self.rw.ui_collector.drain()
                self.root.update()
                time.sleep(0.02)
        self.assertEqual('MD5XYZ 2 h', win._net_seen_var.get())
        self.assertEqual(self.call, line.call_args[0][1])
        win._net_seen_var.set('x')
        win.current_ent = None                              # the entry changed before the answer came
        win._show_net_seen(self.call)
        self.assertEqual('---', win._net_seen_var.get())


class TestFit(_Base):
    LANG = 3

    def _fit(self, win, theme=''):
        from gui.gui_classes import guiCL_fit
        frame = win._peer_params_frame          # P99 c: the worst case - both hints with the button shown
        if frame._rec is not None:
            frame._own[frame._rec.get('port')] = {'fx25tx': 0, 'il2ptx': -1}
            frame._live = {'rx_il2p': {'n': 5}}
            frame._show_hint()
            win.update_idletasks()
        bad = [(theme, guiCL_fit.fit_line('userdb', r)) for r in guiCL_fit.fit_report(win)]
        bad += [(theme, 'scroll', r['where']) for r in guiCL_fit.scroll_report(win) if r['scrolls']]
        return bad + self._columns_shown(win, theme)

    def _columns_shown(self, win, theme):
        """ the fit check lets a Treeview shrink (a list may scroll); here every column must be in sight, in both
            window sizes, on the tab Stations """
        from gui.gui_classes import guiCL_fit
        frame = win._peer_params_frame
        notebook = next(w for w in walk(win) if isinstance(w, ttk.Notebook))
        page = next(t for t in notebook.tabs() if str(frame.master) == t)
        notebook.select(page)
        bad = []
        old = win.geometry()
        for width, height in guiCL_fit.SIZES:
            win.geometry(f'{width}x{height}')
            win.update()
            need = sum(int(frame._tree.column(c, 'width')) for c in frame._tree['columns'])
            if frame._tree.winfo_width() + 2 < need:
                bad.append((theme, f'{width}x{height}', 'columns', need, frame._tree.winfo_width()))
            if frame.winfo_rooty() + frame.winfo_height() > win.winfo_rooty() + win.winfo_height():
                bad.append((theme, f'{width}x{height}', 'frame below the window'))
        win.geometry(old)
        return bad

    def test_every_language(self):
        bad = []
        for lang in LANG_IND.values():
            # a context per language: the patch started in the loop was never stopped (only the one of setUp
            # had a cleanup), the GUI language stayed Spanish for every later test of the run (R44 full run)
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                win = self.open()
                self.wait(win._peer_params_frame)
                bad += [(lang,) + b for b in self._fit(win)]
                fx.TestUserDBAndMHFit._close(win)
        self.assertEqual([], bad)

    def test_themes_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {}
        for font in guiCL_fit.NAMED_FONTS:
            try:
                sizes[font] = tkfont.Font(root=self.root, name=font, exists=True).cget('size')
            except tk.TclError:
                continue
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in [t for t in __import__('fit_themes').ready(style) if t != 'default']:      # TESTWACHE-174: + aw
                style.theme_use(theme)
                win = self.open()
                self.wait(win._peer_params_frame)
                bad += self._fit(win, theme)
                fx.TestUserDBAndMHFit._close(win)
        finally:
            style.theme_use(theme0)
            for font, size in sizes.items():
                tkfont.Font(root=self.root, name=font, exists=True).configure(size=size)
        self.assertEqual([], bad)


if __name__ == '__main__':
    unittest.main()
