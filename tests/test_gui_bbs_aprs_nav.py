""" KOORDINATION>GUI-120 (user 22.12.): the PMS/BBS and APRS settings windows get the left navigation column of the
settings window (settings_nav) instead of a ttk.Notebook with tabposition='wn' (side tabs of different widths).
Pages, OK/Save/Cancel and behaviour unchanged; the fit walker (guiCL_fit.each_tab) walks the column like a notebook.
"""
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
from gui.settings.settings_nav import NavNotebook
from bbs_settings_link import open_settings_main
from tests.display_ok import display_ok



def _tk_root():
    if not display_ok():
        raise unittest.SkipTest('needs a display (xvfb-run)')
    try:
        root = tk.Tk()
    except tk.TclError:
        raise unittest.SkipTest('Tk not available')
    root.withdraw()
    return root


class TestNavNotebook(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.nb = NavNotebook(self.root)
        self.nb.pack(fill='both', expand=True)
        self.pages = []
        for text in ('General  ', 'A much longer page title', 'C'):
            page = ttk.Frame(self.nb.area)
            ttk.Label(page, text=text).pack()
            self.nb.add(page, text=text)
            self.pages.append(page)
        self.changed = []
        self.nb.bind('<<NotebookTabChanged>>', lambda _e: self.changed.append(self.nb.select()))
        self.root.update()

    def test_first_page_shown_api_like_a_notebook(self):
        nb, pages = self.nb, self.pages
        self.assertIs(nb.nametowidget(nb.select()), pages[0])
        self.assertEqual(nb.tabs(), tuple(str(p) for p in pages))
        self.assertEqual(nb.index('end'), 3)
        self.assertEqual(nb.index(pages[2]), 2)
        self.assertEqual(nb.tab(pages[0], 'text'), 'General')          # stripped
        self.assertEqual(nb.tab(pages[1], 'state'), 'normal')
        with self.assertRaises(tk.TclError):
            nb.select('.nothing')

    def test_select_shows_one_page_and_says_it(self):
        nb, pages = self.nb, self.pages
        nb.select(pages[1])
        self.root.update()
        self.assertEqual(nb.area.pack_slaves(), [pages[1]])
        self.assertEqual(nb._nav.selection(), (str(pages[1]),))
        nb.select(2)
        self.root.update()
        self.assertIs(nb.nametowidget(nb.select()), pages[2])
        self.assertEqual(self.changed, [str(pages[1]), str(pages[2])])

    def test_click_in_the_column_shows_the_page(self):
        self.nb._nav.selection_set(str(self.pages[1]))
        self.root.update()
        self.assertEqual(self.nb.select(), str(self.pages[1]))

    def test_one_width_for_all_rows_widest_text_fits(self):
        nav = self.nb._nav
        width = int(nav.column('#0', 'width'))
        font = tkfont.nametofont(ttk.Style(nav).lookup('Treeview', 'font') or 'TkDefaultFont')
        self.assertGreaterEqual(width, font.measure('    A much longer page title'))
        self.assertEqual(int(nav.cget('height')), 3)

    def test_forget_rename_current(self):
        """ GUI-121: pages come and go (port settings) and are renamed """
        nb, pages = self.nb, self.pages
        nb.select(pages[1])
        self.assertEqual(nb.index('current'), 1)
        nb.tab(pages[1], text='  Renamed ')
        self.assertEqual(nb.tab(pages[1], 'text'), 'Renamed')
        self.assertEqual(nb._nav.item(str(pages[1]), 'text').strip(), 'Renamed')
        nb.forget(pages[1])
        self.root.update()
        self.assertEqual(nb.tabs(), (str(pages[0]), str(pages[2])))
        self.assertIs(nb.nametowidget(nb.select()), pages[2])         # the neighbour is shown
        self.assertEqual(nb.area.pack_slaves(), [pages[2]])
        self.assertTrue(pages[1].winfo_exists())                      # like ttk.Notebook.forget: not destroyed
        self.assertEqual(int(nb._nav.cget('height')), 2)

    def test_page_packed_by_its_maker_before_add(self):
        """ old pages pack themselves into the notebook first (ttk.Notebook ignores it): no grid/pack clash """
        page = ttk.Frame(self.nb)
        page.pack(expand=True, fill='both')
        self.nb.add(page, text='late')
        self.nb.select(page)
        self.root.update()
        self.assertEqual(self.nb.area.pack_slaves(), [page])
        self.assertEqual(str(page.pack_info()['in']), str(self.nb.area))      # the root is withdrawn: not mapped

    def test_fit_walker_walks_it(self):
        from gui.gui_classes import guiCL_fit
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = NavNotebook(top)
        nb.pack(fill='both', expand=True)
        for text in ('one', 'two'):
            nb.add(ttk.Frame(nb.area), text=text)
        top.update()
        self.assertEqual(list(guiCL_fit.each_tab(top)), [('one',), ('two',)])


class WindowMixin:
    """ fit: 1280x720 / 1536x810, 11 languages, built-in themes, +10 % fonts """
    def _misfits(self, scale=1.0):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, scale)
            for theme in list(__import__('fit_themes').ready(style)):
                style.theme_use(theme)
                for lang in sorted(LANG_IND.values()):
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        win = self.window()
                        bad += [dict(r, theme=theme, lang=lang) for r in guiCL_fit.fit_report(win)]
                        win.destroy_win()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        return bad

    def test_left_column_not_side_tabs(self):
        win = self.window()
        nb = win._tabControl
        self.assertIsInstance(nb, NavNotebook)
        self.assertEqual(len(nb.tabs()), len(win._win_tab))
        self.assertEqual([nb.nametowidget(t) for t in nb.tabs()], list(win._tab_list.values()))
        for name, page in win._tab_list.items():
            self.assertIs(page.master, nb.area, name)
        # R82: the APRS server page is locked (user 29.12.) - the last page that can be shown
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import LOCKED_TABS
        last = [k for k in win._tab_list if k not in LOCKED_TABS][-1]
        self.assertTrue(win.show_tab(last))
        self.assertIs(win.nametowidget(nb.select()), win._tab_list[last])
        self.assertFalse(win.show_tab(list(LOCKED_TABS)[0]))
        win.destroy_win()

    def test_fits(self):
        bad = self._misfits()
        self.assertEqual(bad, [], bad[:5])

    def test_fits_with_ten_percent_wider_fonts(self):
        bad = self._misfits(1.1)
        self.assertEqual(bad, [], bad[:5])


class TestBBSWindow(WindowMixin, unittest.TestCase):
    def setUp(self):
        from cfg.default_config import getNew_BBS_cfg
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(dict(getNew_BBS_cfg(), user='MD1BBS'))
        ports = mock.patch.object(POPT_CFG, 'get_port_CFGs', return_value={})
        ports.start()
        self.addCleanup(ports.stop)
        self.bbs = bbs = mock.Mock()
        bbs.apply_cfg.return_value = (True, [], False)
        bbs.get_partner_states.return_value = {}
        bbs.get_bid.return_value = 1
        self.root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                        toplevel_manager=SimpleNamespace(settings_win=None),
                                        sysMsg_to_monitor=lambda _m: None)

    def window(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        win = open_settings_main(BBSSettingsMain, self.root_win, self.bbs)
        win.update_idletasks()
        return win

    def test_save_still_walks_all_pages(self):
        win = self.window()
        self.assertTrue(win._save_cfg())
        win.destroy_win()


class TestAPRSWindow(WindowMixin, unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.root_win = mock.MagicMock(main_win=self.root, style=ttk.Style(self.root), style_name='default')
        self.root_win.main_win = self.root
        self.root_win.toplevel_manager = SimpleNamespace(settings_win=None)

    def window(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
        win = APRSSettingsMain(self.root_win)
        win.update_idletasks()
        return win


if __name__ == '__main__':
    unittest.main()
