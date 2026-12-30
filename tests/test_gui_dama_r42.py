"""PRIO 46 rest (R42, DEV-GUI-2, sketch DEV-GUI-2/berichte/SKIZZE_PRIO46_REST.md): DAMA window with the button
'Port settings …' (port page, the port's tab and its inner tab 'EAX.25 / DAMA'), empty state with a hint, the MH row
menu entry 'DAMA diagnosis …' on rows with a DAMA mark, the texts in all eleven languages and the window without cut
widgets at 1280x720 / 1536x810, also with 10 % wider fonts. Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from dama_facade_fake import dama_facade
from cfg.string_tab_dama import STR_TABLE_DAMA, _DE_EN, _TR_DAMA
from gui.dama import model as m
from gui.dama import window as w
from gui.gui_classes.row_menu_model import resolve
from tests.test_gui_dama_model import Clock, master_snapshot, slave_snapshot
from tests.display_ok import display_ok


class TestModel(unittest.TestCase):

    def test_mh_row_port(self):
        self.assertEqual(m.mh_row_port({'mh_port': '2 VHF'}), 2)
        self.assertEqual(m.mh_row_port({'mh_port': '10'}), 10)
        self.assertIsNone(m.mh_row_port({'mh_port': ''}))
        self.assertIsNone(m.mh_row_port({'mh_port': 'VHF 2'}))
        self.assertIsNone(m.mh_row_port({}))
        self.assertIsNone(m.mh_row_port(None))

    def test_mh_row_has_dama(self):
        for proto in ('DAMA-M', 'EAX DAMA-M', 'DAMA-M●', 'DAMA-S', 'EAX DAMA-S?'):
            self.assertTrue(m.mh_row_has_dama({'mh_port': '1 HF', 'mh_proto': proto}), proto)
        for proto in ('', 'EAX', None):
            self.assertFalse(m.mh_row_has_dama({'mh_port': '1 HF', 'mh_proto': proto}), proto)
        self.assertFalse(m.mh_row_has_dama({'mh_port': '', 'mh_proto': 'DAMA-M'}))     # no port: nothing to show

    def test_column_width(self):
        self.assertEqual(m.column_width(80, 'abc', lambda t: 10), 80)
        self.assertEqual(m.column_width(80, 'x' * 20, lambda t: 100), 116)

        def broken(_text):
            raise tk.TclError('font deleted')
        self.assertEqual(m.column_width(80, 'abc', broken), 80)


class TestStrings(unittest.TestCase):

    def test_every_key_in_eleven_languages(self):
        self.assertEqual(set(_TR_DAMA), set(_DE_EN))
        for key, texts in STR_TABLE_DAMA.items():
            self.assertEqual(len(texts), len(LANG_IND), key)
            for lang, text in enumerate(texts):
                self.assertTrue(text.strip(), (key, lang))
                self.assertEqual(text.count('{}'), _DE_EN[key][1].count('{}'), (key, lang))

    def test_translated_not_english(self):
        """ the window was English in nine languages until R42: the main texts differ from EN now """
        for key in ('dd_ports', 'dd_no_ports', 'dd_no_ports_hint', 'dd_port_settings', 'dd_close', 'dd_tab_events'):
            en = STR_TABLE_DAMA[key][1]
            for lang in range(2, len(LANG_IND)):
                self.assertNotEqual(STR_TABLE_DAMA[key][lang], en, (key, lang))

    def test_mh_tip_says_dama_s_is_no_proof(self):
        self.assertIn('5', STR_TABLE_DAMA['dd_mh_tip'][0])
        self.assertIn('no proof', STR_TABLE_DAMA['dd_mh_tip'][1])


class TestMhMenuEntry(unittest.TestCase):

    def lines(self, values, opened):
        root_win = SimpleNamespace()
        with mock.patch.object(w, 'open_dama_diag', lambda rw, port_id: opened.append((rw, port_id))):
            entry = w.mh_menu_entry(root_win)
            out = resolve([entry], values, lambda k: k)
            if out and out[0][2]:
                callback, value = out[0][3]
                callback(value)
        return root_win, out

    def test_enabled_on_dama_rows_opens_window_on_the_port(self):
        opened = []
        root_win, out = self.lines({'mh_call': 'MD1ABC', 'mh_port': '3 VHF', 'mh_proto': 'DAMA-M'}, opened)
        self.assertEqual([(kind, label, enabled) for kind, label, enabled, _p in out],
                         [('action', 'dd_mh_menu', True)])
        self.assertEqual(opened, [(root_win, 3)])

    def test_greyed_out_without_dama(self):
        opened = []
        _rw, out = self.lines({'mh_call': 'MD1ABC', 'mh_port': '3 VHF', 'mh_proto': 'EAX'}, opened)
        self.assertFalse(out[0][2])
        self.assertEqual(opened, [])


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Port:
    def __init__(self, name, slave=None, master=None):
        self.portname, self.slave, self.master = name, slave, master

    def dama_snapshot(self):
        return self.slave

    def dama_master_snapshot(self):
        return self.master


class _Base(unittest.TestCase):
    LANG = 1

    def setUp(self):
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.LANG)
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, ports):
        self.mh = SimpleNamespace(MH_db={}, proto_flags=lambda ent: dict(dama_master=True))
        self.ui = dama_facade(lambda: ports, lambda: self.mh)
        self.manager = SimpleNamespace(dama_diag_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager,
                                        get_ui_client=lambda: self.ui)
        win = w.DamaDiagWin(self.root_win)
        self.manager.dama_diag_win = win

        def close():
            try:
                win.destroy_win()
            except tk.TclError:
                pass
        self.addCleanup(close)
        self.tk_root.update_idletasks()
        return win


class FakePortPage:
    """ the port page of the settings window: a notebook of port tabs, each with inner tabs """

    def __init__(self, parent, port_ids):
        self._tabControl = ttk.Notebook(parent)
        self._tab_list = {}
        for port_id in port_ids:
            frame = ttk.Frame(self._tabControl)
            self._tabControl.add(frame, text=f'Port {port_id}')
            inner = ttk.Notebook(frame)
            pages = {key: ttk.Frame(inner) for key in ('pset_grp_conn', 'pset_grp_ax25', m.PORT_SETTINGS_PAGE)}
            for key, page in pages.items():
                inner.add(page, text=key)
            self._tab_list[port_id] = SimpleNamespace(tab=frame, _inner_nb=inner, _inner_pages=pages)


class TestWindow(_Base):

    def setUp(self):
        super().setUp()
        clock = Clock()
        self.ports = {0: Port('VHF', slave=slave_snapshot(clock)), 1: Port('HF'),
                      2: Port('NODE', master=master_snapshot(clock))}

    def test_button_and_columns(self):
        win = self.make(self.ports)
        self.assertEqual(win.settings_btn.cget('text'), STR_TABLE_DAMA['dd_port_settings'][1])
        for col in w.MASTER_COLS:
            self.assertGreaterEqual(int(win.master_tab.tree.column(col, 'width')),
                                    tkfont.nametofont('TkHeadingFont').measure(STR_TABLE_DAMA[col][1]), col)

    def test_show_port(self):
        win = self.make(self.ports)
        self.assertEqual(win.port_id, 0)
        win.show_port(2)
        self.assertEqual(win.port_id, 2)
        self.assertEqual(win.port_list.curselection(), (1,))        # list: ports 0 and 2 (1 has no DAMA)
        win.show_port(1)                                            # not in the list: selection stays
        self.assertEqual(win.port_id, 2)

    def test_open_dama_diag(self):
        win = self.make(self.ports)
        opened = []
        self.manager.open_window = opened.append
        self.assertIs(w.open_dama_diag(self.root_win, 2), win)
        self.assertEqual(opened, ['dama_diag'])
        self.assertEqual(win.port_id, 2)
        self.assertIsNone(w.open_dama_diag(SimpleNamespace(), 2))

    def test_button_opens_port_settings_on_the_port_and_its_dama_tab(self):
        win = self.make(self.ports)
        top = tk.Toplevel(self.tk_root)
        self.addCleanup(top.destroy)
        page = FakePortPage(top, (0, 2))
        shown, opened = [], []
        settings = SimpleNamespace(show_tab=lambda key: shown.append(key) or True, page=lambda key: page)
        self.manager.open_settings_window = opened.append
        self.manager.get_settings_windows = lambda: [settings]
        win.show_port(2)
        win.settings_btn.invoke()
        self.assertEqual((opened, shown), (['all_sett'], ['port']))
        tab = page._tab_list[2]
        self.assertEqual(page._tabControl.select(), str(tab.tab))
        self.assertEqual(tab._inner_nb.select(), str(tab._inner_pages[m.PORT_SETTINGS_PAGE]))

    def test_port_settings_without_port_or_window(self):
        self.make(self.ports)
        self.manager.open_settings_window = lambda key: None
        self.manager.get_settings_windows = lambda: []          # another editor holds the slot
        self.assertFalse(w.open_port_settings(self.root_win, 2))
        top = tk.Toplevel(self.tk_root)
        self.addCleanup(top.destroy)
        page = FakePortPage(top, (0,))
        settings = SimpleNamespace(show_tab=lambda key: True, page=lambda key: page)
        self.manager.get_settings_windows = lambda: [settings]
        self.assertTrue(w.open_port_settings(self.root_win, None))      # port page only
        self.assertTrue(w.open_port_settings(self.root_win, 7))         # unknown port: page only
        self.assertFalse(w.open_port_settings(SimpleNamespace(), 0))

    def test_empty_state_has_hint(self):
        win = self.make({1: Port('HF')})
        win.deiconify()
        win.update()
        text = win.none_label.cget('text')
        self.assertIn(STR_TABLE_DAMA['dd_no_ports'][1], text)
        self.assertIn(STR_TABLE_DAMA['dd_no_ports_hint'][1], text)
        self.assertTrue(win.none_label.winfo_ismapped())
        self.assertTrue(win.settings_btn.winfo_ismapped())
        self.assertFalse(win.port_list.winfo_ismapped())        # R45: the hint in place of the empty list

    def test_list_back_when_a_dama_port_comes(self):
        ports = {1: Port('HF')}
        win = self.make(ports)
        win.deiconify()
        win.update()
        ports[0] = Port('VHF', slave=slave_snapshot(Clock()))
        win.refresh()
        win.update()
        self.assertTrue(win.port_list.winfo_ismapped())
        self.assertFalse(win.none_label.winfo_ismapped())
        self.assertEqual(win.port_list.size(), 1)
        del ports[0]
        win.refresh()
        win.update()
        self.assertTrue(win.none_label.winfo_ismapped())
        self.assertFalse(win.port_list.winfo_ismapped())


SIZES = ((1280, 720), (1536, 810))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFit(_Base):
    """ no cut widget in any tab, 11 languages, 1280x720 and 1536x810, normal and 10 % wider fonts """

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        clock = Clock()
        ports = {0: Port('VHF', slave=slave_snapshot(clock)), 2: Port('NODE', master=master_snapshot(clock))}
        rows = []
        for lang in range(len(LANG_IND)):
            self.LANG = lang
            for width, height in SIZES:
                win = self.make(ports)
                win.geometry(f'{width}x{height}+0+0')
                win.deiconify()
                for _ in range(3):
                    win.update()
                for path in guiCL_fit.each_tab(win):
                    rows += [(lang, width, path, r) for r in guiCL_fit.overflow(win)]
                win.destroy_win()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.tk_root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMinSize(_Base):
    """ R45 (GUI-2>AX25-9): nothing cut at the window's own minimum size, 11 languages, +10 % fonts """

    def test_min_size_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        clock = Clock()
        ports = {0: Port('VHF', slave=slave_snapshot(clock)), 2: Port('NODE', master=master_snapshot(clock))}
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.tk_root)
        old_theme = style.theme_use()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.tk_root, 1.1)
            for theme in __import__('fit_themes').ready(style):      # TESTWACHE-174: all 6
                style.theme_use(theme)
                for data in ({}, ports):                    # empty state (hint text) and DAMA ports
                    for lang in range(len(LANG_IND)):
                        self.LANG = lang
                        win = self.make(data)
                        width, height = (int(v) for v in win.minsize())
                        win.geometry(f'{width}x{height}+0+0')
                        win.deiconify()
                        for _ in range(3):
                            win.update()
                        for path in guiCL_fit.each_tab(win):
                            rows += [(theme, bool(data), lang, path, r) for r in guiCL_fit.overflow(win)]
                        win.destroy_win()
        finally:
            style.theme_use(old_theme)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTreeColumnsReachable(_Base):
    """ R45 tree fit (DEV-GUI-2/berichte/TREE_FIT_R45.md): in PT/IT/RU/UA/ES the columns of the Master tab were
        up to 265 px wider than the table at 1280x720 - the right columns were cut off without a way to see them.
        Every table of the window scrolls sideways now; where the columns are wider, the scroll reaches them. """

    def test_every_table_scrolls_sideways_when_wider(self):
        clock = Clock()
        ports = {0: Port('VHF', slave=slave_snapshot(clock)), 2: Port('NODE', master=master_snapshot(clock))}
        wider = []

        def check(lang, width, height, forced=False):
            win = self.make(ports)
            win.geometry(f'{width}x{height}+0+0')
            win.deiconify()
            win.show_port(2)
            win.tabs.select(win.master_tab)
            for _ in range(3):
                win.update()
            for tree in (win.slave_tab.tree, win.master_tab.tree, win.event_tree):
                self.assertTrue(str(tree.cget('xscrollcommand')), (lang, width, str(tree)))
            tree = win.master_tab.tree
            cols = sum(int(tree.column(c, 'width')) for c in w.MASTER_COLS)       # all shown, no #0
            if cols > tree.winfo_width() + 4:
                wider.append((lang, width))
                first, last = tree.xview()
                self.assertLess(float(last) - float(first), 1.0, (lang, width))     # there is more to the right
                tree.xview_moveto(1.0)
                win.update()
                self.assertAlmostEqual(float(tree.xview()[1]), 1.0, places=3)        # ... and it can be reached
            elif forced:
                self.fail(f'{width} px: the master columns ({cols} px) fit the table ({tree.winfo_width()} px)')
            win.destroy_win()
            return cols

        widest = 0
        for lang in range(len(LANG_IND)):
            self.LANG = lang
            for width, height in SIZES:
                widest = max(widest, check(lang, width, height))
        # Windows fit (KOORDINATION>GUI-2-157): with a narrower font (Selawik / Segoe UI) no language needs the side
        # scroll at 1280x720 - the test makes its own case: a window half as wide as the columns, every language
        for lang in range(len(LANG_IND)):
            self.LANG = lang
            check(lang, max(200, widest // 2), SIZES[0][1], forced=True)
        self.assertTrue(wider)


if __name__ == '__main__':
    unittest.main()
