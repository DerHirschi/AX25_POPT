import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R41 (user 22.12., KOORDINATION): the settings window has a navigation column like the statistics window instead
of the side tabs (gui/settings/settings_nav.py). Groups, one column width per language, a page is built when it
is first shown, select/index/tab/forget by name, page, host or index, arrow keys skip the group rows, Home/End;
SettingsMain: start page, the last page is kept, show_tab/page build on demand, reinit, the whole window fits
in every language at 1280x720 and 1536x810, also with 10 % wider fonts, without a scroll bar."""
import os
import unittest
from unittest.mock import MagicMock, patch

from gui.settings import settings_nav as sn
from tests.display_ok import display_ok

OLD_TABS = ('general_settings', 'prp_settings', 'stat_settings', 'port', 'beacon_settings', 'Digipeater', 'F-Text',
            'MCast', 'RX-Echo', 'converse_settings', 'cfg_monc_tab', 'web_settings', 'notify_settings', 'ft_settings',
            'printer_settings', 'cfg_transfer_tab')


class TestGroups(unittest.TestCase):

    def test_every_page_in_one_group(self):
        rows = sn.grouped(OLD_TABS + ('1-Wire', 'GPIO'))
        pages = [key for _group, keys in rows for key in keys]
        self.assertEqual(sorted(pages), sorted(OLD_TABS + ('1-Wire', 'GPIO')))
        self.assertEqual([g for g, _k in rows], ['station', 'radio', 'services', 'display', 'system'])

    def test_order_of_the_old_tabs_kept_inside_groups(self):
        for group, keys in sn.grouped(OLD_TABS):
            self.assertEqual(keys, sorted(keys, key=OLD_TABS.index), group)
        self.assertEqual(sn.grouped(OLD_TABS)[0][1], list(OLD_TABS[:3]))

    def test_every_page_of_the_window_is_named_in_a_group(self):
        """ GUI-116 a: the network inventory page (and the database page) fell into the OTHER safety net """
        import ast
        import inspect
        from gui.settings import guiSettingsMain
        src = inspect.getsource(guiSettingsMain)
        keys = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Dict):
                names = [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                if 'general_settings' in names:
                    keys.update(names)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'update' \
                    and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == '_win_tab':
                for arg in node.args:                                       # 1-Wire / GPIO when there
                    if isinstance(arg, ast.Dict):
                        keys.update(k.value for k in arg.keys if isinstance(k, ast.Constant))
        self.assertTrue({'1-Wire', 'GPIO'} <= keys)
        self.assertIn('net_inventory_settings', keys)
        named = {key for _group, members in sn.GROUPS for key in members}
        self.assertEqual(sorted(keys - named), [])
        self.assertIn('net_inventory_settings', dict(sn.GROUPS)['services'])

    def test_unknown_page_goes_to_system_empty_groups_left_out(self):
        rows = sn.grouped(('port', 'new_page'))
        self.assertEqual(rows, [('radio', ['port']), ('system', ['new_page'])])

    def test_group_texts(self):
        from settings_fit_base import all_langs
        for group, _keys in sn.GROUPS:
            for lang in all_langs():
                self.assertNotEqual(sn.group_text(group, lang), f'settings_grp_{group}')
        self.assertEqual(sn.group_text('radio', 0), 'Funk / Ports')


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestPageStack(_Tk):

    def setUp(self):
        import tkinter as tk
        from tkinter import ttk
        self.built = []

        class Page(ttk.Frame):
            def __init__(page, master, _owner):
                super().__init__(master)
                ttk.Label(page, text='x').pack()
        self.top = tk.Toplevel(self.root)
        self.top.geometry('900x600+0+0')
        self.addCleanup(self.top.destroy)
        self.stack = sn.PageStack(self.top, 0, on_build=lambda name, page: self.built.append(name))
        self.stack.pack(fill='both', expand=True)
        for key in ('general_settings', 'stat_settings', 'port', 'beacon_settings', 'web_settings'):
            self.stack.add_page(key, Page, None, f' {key} ')
        self.stack.fill()
        self.top.update()

    def nav(self):
        return self.stack._nav

    def test_rows_groups_then_pages(self):
        self.assertEqual(self.nav().get_children(''),
                         ('grp:station', 'general_settings', 'stat_settings', 'grp:radio', 'port', 'beacon_settings',
                          'web_settings'))                 # R72: a group of one page is that page alone
        self.assertEqual(self.nav().item('port', 'text').strip(), 'port')

    def test_group_of_one_page_is_one_row(self):
        # R72 (KOORDINATION): no head row for 'services' with only web_settings - the page row in the group look
        nav = self.nav()
        self.assertFalse(nav.exists('grp:services'))
        self.assertEqual(nav.item('web_settings', 'tags'), ('group',))
        self.assertEqual(nav.item('web_settings', 'text'), sn.GROUP_PREFIX + 'web_settings')     # not indented
        self.assertEqual(nav.item('port', 'text'), sn.PAGE_PREFIX + 'port')
        nav.selection_set('web_settings')
        self.top.update()
        self.assertEqual(self.stack.select(), 'web_settings')       # a page, not a group row
        self.stack.select('beacon_settings')
        nav.focus_force()
        self.top.update()
        nav.event_generate('<Down>')
        self.top.update()
        self.assertEqual(self.stack.select(), 'web_settings')
        self.assertEqual(int(nav.cget('height')), 7)                # 2 groups + 4 pages + the one row
        from fnc.str_fnc import get_strTab
        gen, stat = (get_strTab(k, 1).strip() for k in ('general_settings', 'stat_settings'))
        self.assertEqual(sn.nav_rows(['general_settings', 'stat_settings', 'cfg_monc_tab'], 1),
                         [(True, sn.group_text('station', 1)), (False, gen), (False, stat), (True, 'Monitor colours')])

    def test_built_on_first_show_only(self):
        self.assertEqual(self.built, [])
        self.stack.select('port')
        self.stack.select('port')
        self.assertEqual(self.built, ['port'])
        self.assertEqual(self.stack.select(), 'port')
        self.assertEqual(set(self.stack.built()), {'port'})

    def test_select_by_page_host_index(self):
        beacon = self.stack.page('beacon_settings')
        self.stack.select(beacon)
        self.assertEqual(self.stack.select(), 'beacon_settings')
        self.stack.select(self.stack.host_of(beacon))
        self.assertEqual(self.stack.select(), 'beacon_settings')
        self.stack.select(0)
        self.assertEqual(self.stack.select(), 'general_settings')
        self.assertEqual(self.stack.index(beacon), 3)
        self.assertEqual(self.stack.index('end'), 5)
        self.assertEqual(self.stack.tab('web_settings', 'text'), 'web_settings')
        import tkinter as tk
        with self.assertRaises(tk.TclError):
            self.stack.select('no_such_page')

    def test_only_the_shown_page_is_gridded(self):
        self.stack.select('port')
        self.stack.select('web_settings')
        self.top.update()
        shown = [w for w in self.stack._area.grid_slaves()]
        self.assertEqual(shown, [self.stack.host_of(self.stack.page('web_settings'))])

    def test_group_row_shows_its_first_page(self):
        self.stack.select('general_settings')
        self.nav().selection_set('grp:radio')
        self.top.update()
        self.assertEqual(self.stack.select(), 'port')
        self.assertEqual(self.nav().selection(), ('port',))

    def test_arrow_up_from_first_page_of_a_group_goes_on(self):
        self.stack.select('port')
        self.nav().selection_set('grp:radio')       # what <Up> on 'port' does
        self.top.update()
        self.assertEqual(self.stack.select(), 'stat_settings')
        self.stack.select('general_settings')
        self.nav().selection_set('grp:station')     # top: stays
        self.top.update()
        self.assertEqual(self.stack.select(), 'general_settings')

    def test_arrow_keys(self):
        self.stack.select('stat_settings')
        self.nav().focus_force()
        self.top.update()
        self.nav().event_generate('<Down>')         # over the group row 'radio'
        self.top.update()
        self.assertEqual(self.stack.select(), 'port')
        self.nav().event_generate('<Up>')
        self.top.update()
        self.assertEqual(self.stack.select(), 'stat_settings')
        self.nav().event_generate('<End>')
        self.top.update()
        self.assertEqual(self.stack.select(), 'web_settings')
        self.nav().event_generate('<Home>')
        self.top.update()
        self.assertEqual(self.stack.select(), 'general_settings')

    def test_forget_builds_again(self):
        page = self.stack.page('port')
        self.stack.select('port')
        self.stack.forget(page)
        self.assertFalse(page.winfo_exists())
        self.assertEqual(self.stack.select(), '')
        self.stack.select('port')
        self.assertEqual(self.built, ['port', 'port'])

    def test_one_column_width_left_aligned(self):
        nav = self.nav()
        self.assertEqual([str(x) for x in nav.tk.splitlist(nav.cget('show'))], ['tree'])
        self.assertEqual(str(nav.cget('selectmode')), 'browse')
        self.assertGreaterEqual(nav.column('#0', 'width'), sn.NAV_WIDTH_MIN)
        self.assertFalse(nav.column('#0', 'stretch'))

    def test_width_per_language_holds_the_widest_row(self):
        import tkinter.font as tkfont
        from settings_fit_base import all_langs
        font = tkfont.nametofont('TkDefaultFont')
        for lang in all_langs():
            rows = sn.nav_rows(OLD_TABS, lang)
            width = sn.nav_width(rows, font)
            for is_group, text in rows:
                used = tkfont.nametofont(sn.GROUP_FONT if is_group else 'TkDefaultFont').measure(
                    (sn.GROUP_PREFIX if is_group else sn.PAGE_PREFIX) + text)
                self.assertLessEqual(used + 8, width, (lang, text))      # rows have no indicator room


def settings_window(root, lang=0):
    """ SettingsMain with a fake main window, the invented config of the fit tests """
    from cfg.popt_config import POPT_CFG
    from gui.settings import guiSettingsMain as gsm
    ph = MagicMock()
    ph.get_GPIO.return_value = None
    main = MagicMock()
    main.main_win = root
    main.get_PH_mainGUI.return_value = ph
    main.main_win.winfo_x = lambda: 0
    with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang), \
            patch.object(gsm.SettingsMain, 'onewire_available', return_value=False):
        return gsm.SettingsMain(main)


class _Window(_Tk):
    def setUp(self):
        from cfg.popt_config import POPT_CFG
        from settings_fit_base import filled_config
        cfg = filled_config()
        cfg['gui_main_parm'] = dict(POPT_CFG._config['gui_main_parm'], gui_parm_settings_page='')
        cfg_patch = patch.dict(POPT_CFG._config, cfg)
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        # the fake port handler gives MagicMocks: the TNC probe line would show one as a 1000 px text
        probe = patch('gui.settings.port_settings.device_model.probe_text', return_value='TNC2 (KISS)')
        probe.start()
        self.addCleanup(probe.stop)
        # R56: the MCast page reads mcast.state over the facade - the stand-in server of its own fit test
        from gui.settings.mcast_link import McastLink
        from test_gui_mcast_settings_fit import owner
        mcast_owner = owner()
        link = patch('gui.settings.guiMCastSettings.McastLink', lambda win: McastLink(mcast_owner))
        link.start()
        self.addCleanup(link.stop)

    def window(self, lang=0, size=(1280, 720)):
        win = settings_window(self.root, lang)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.geometry(f'{size[0]}x{size[1]}+0+0')
        for _ in range(3):
            win.update()
        return win


class TestSettingsWindow(_Window):

    def test_no_side_tabs_left(self):
        from tkinter import ttk
        win = self.window()
        self.assertIsInstance(win._tabControl, sn.PageStack)
        import inspect
        from gui.settings import guiSettingsMain
        self.assertNotIn('lefttab', inspect.getsource(guiSettingsMain))
        self.assertFalse([w for w in win.winfo_children()[0].winfo_children() if isinstance(w, ttk.Notebook)])
        self.assertEqual(win._tabControl.names()[:4], list(OLD_TABS[:4]))

    def test_start_page_built_only(self):
        win = self.window()
        self.assertEqual(win._tabControl.select(), 'general_settings')
        self.assertEqual(list(win._tab_list), ['general_settings'])

    def test_show_tab_builds_and_shows(self):
        win = self.window()
        self.assertTrue(win.show_tab('web_settings'))
        self.assertEqual(win._tabControl.select(), 'web_settings')
        self.assertIn('web_settings', win._tab_list)
        self.assertFalse(win.show_tab('no_such_page'))
        self.assertIs(win.page('ft_settings'), win._tab_list['ft_settings'])

    def test_last_page_kept_over_a_restart(self):
        """ KOORDINATION 22.12.: window state gui_main_parm.gui_parm_settings_page """
        from cfg.popt_config import POPT_CFG
        win = self.window()
        win.show_tab('beacon_settings')
        win.destroy_win()
        self.assertEqual(POPT_CFG.load_guiPARM_main()['gui_parm_settings_page'], 'beacon_settings')
        again = self.window()
        self.assertEqual(again._tabControl.select(), 'beacon_settings')
        self.assertEqual(list(again._tab_list), ['beacon_settings'])

    def test_unknown_or_missing_page_key_first_page(self):
        from cfg.popt_config import POPT_CFG
        for value in ('no_such_page', '', None, 7):
            with self.subTest(value=value):
                parm = POPT_CFG.load_guiPARM_main()
                if value is None:
                    parm.pop('gui_parm_settings_page', None)        # an old config without the key
                else:
                    parm['gui_parm_settings_page'] = value
                POPT_CFG.save_guiPARM_main(parm)
                win = self.window()
                self.assertEqual(win._tabControl.select(), 'general_settings')
                win.destroy_win()

    def test_page_key_is_a_default_window_state(self):
        """ DEV-Config 576c9b2a: default '', window state (never exported) """
        from cfg.default_config import getNew_maniGUI_parm
        from cfg.schema import RUNTIME_SUBKEYS
        self.assertEqual(getNew_maniGUI_parm()['gui_parm_settings_page'], '')
        self.assertIn('gui_parm_settings_page', RUNTIME_SUBKEYS['gui_main_parm'])

    def test_no_page_in_a_scroll_frame(self):
        from gui.gui_classes.guiCL_scrollframe import ScrollFrame
        win = self.window()
        for key in win._tabControl.names():
            page = win.page(key)
            self.assertIs(page.master, win._tabControl._area, key)
            self.assertFalse(isinstance(page.master, ScrollFrame), key)

    def test_error_tab_shown(self):
        win = self.window()
        win._show_error_tab('port')
        self.assertEqual(win._tabControl.select(), 'port')

    def test_reinit_keeps_the_shown_page(self):
        win = self.window()
        win.show_tab('port')
        old = win._tab_list['port']
        win.reinit_tabs()
        win.update()
        self.assertEqual(win._tabControl.select(), 'port')
        self.assertIsNot(win._tab_list['port'], old)
        self.assertFalse(old.winfo_exists())

    def test_import_reinit_drops_every_built_page(self):
        """ DEV-Config (CONFIG>GUI-2-4): after an import a page built before must not write its old values back """
        from tkinter import ttk
        store = dict(beacon='old', ftext='old')

        def fake(key):
            class Page(ttk.Frame):
                def __init__(page, master, _owner):
                    super().__init__(master)
                    page.value = store[key]

                def save_config(page):
                    store[key] = page.value
                    return False
            return Page
        with patch('gui.settings.guiSettingsMain.BeaconSettings', fake('beacon')), \
                patch('gui.settings.guiSettingsMain.FTextSettings', fake('ftext')):
            win = self.window()
            win.show_tab('F-Text')
            win.show_tab('beacon_settings')
            store.update(beacon='new', ftext='new')        # what apply_import does to POPT_CFG
            win.reinit_tabs()
            self.assertEqual(list(win._tab_list), ['beacon_settings'])
            win._save_cfg()
            self.assertEqual(store, dict(beacon='new', ftext='new'))
            win.show_tab('F-Text')
            self.assertEqual(win._tab_list['F-Text'].value, 'new')

    def test_ft_manager_jump(self):
        """ gui/ft/guiFT_Manager._open_settings (FILETRANSFER>GUI-2-6): the page is shown though not built yet """
        from types import SimpleNamespace
        from gui.ft.guiFT_Manager import FileTransferManager
        win = self.window()
        manager = SimpleNamespace(open_settings_window=lambda key: None, get_settings_windows=lambda: [win])
        FileTransferManager._open_settings(SimpleNamespace(_root_win=SimpleNamespace(toplevel_manager=manager)))
        self.assertEqual(win._tabControl.select(), 'ft_settings')
        self.assertIn('ft_settings', win._tab_list)


class TestWindowFits(_Window):
    """ the real window: column and every page at 1280x720 and 1536x810, every language, nothing cut and no
    scroll bar of a form (KOORDINATION 22.12.: no scroll frame around the pages any more) """

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from settings_fit_base import all_langs
        rows = []
        for lang in all_langs():
            for size in ((1280, 720), (1536, 810)):
                win = self.window(lang, size)
                nav = win._tabControl._nav
                bbox = nav.bbox(nav.get_children('')[-1])
                if not bbox or bbox[1] + bbox[3] > nav.winfo_height():
                    rows.append((lang, size, 'column rows cut', bbox, nav.winfo_height()))
                for key in win._tabControl.names():
                    win.show_tab(key)
                    for _ in range(2):
                        win.update()
                    for path in guiCL_fit.each_tab(win):
                        rows += [(lang, size, key, path, r) for r in guiCL_fit.overflow(win)]
                        rows += [(lang, size, key, path, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(win)
                                 if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                win.destroy_win()
        return rows

    def test_window_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_window_fits_with_ten_percent_wider_fonts(self):
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
