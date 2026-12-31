import cli  # noqa: F401  (import order: avoids circular imports)
"""KOORDINATION>GUI-323 (GCV-12, GCV-9, Testwache 31.12.): a page of the remote settings window built before the core's
values of its areas came (x10: the first cfg.get of the ports and stations had no answer within 0.5 s; a data area such
as the guestbook is read only once a page asks) showed the factory values without a word - and OK wrote them
(guestbook 'lost 4 seeded'). Now such a page says so (red line, the areas in the tooltip), OK leaves it out (a monitor
line names it) and it builds again once the values came, unless it holds input. Locally nothing changes.
Counter-checks: a page whose areas were read is saved as before; a page with input is not built again. Tk-free."""
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.settings import guiSettingsMain as sm


class _Mirror:
    def __init__(self, missing=()):
        self.missing = set(missing)

    def unread(self, areas):
        return sorted(set(areas) & self.missing)

    def refused(self, areas):
        return []

    def settle(self, areas):
        """ GCV-23: the page check reads the areas once - here the core has not answered yet (missing stays) """


class _Page:
    def __init__(self, changed=False):
        self.saved = 0
        self.changed = changed

    def save_config(self):
        self.saved += 1
        return False

    def has_changes(self):
        return self.changed


def _win(mirror, pages):
    win = sm.SettingsMain.__new__(sm.SettingsMain)
    win._lang = 0
    win.lines = []
    win._root_win = SimpleNamespace(sysMsg_to_monitor=win.lines.append)
    win._tab_list = dict(pages)
    win._tabControl = SimpleNamespace(select=lambda *_a: 'port')
    win._unread_note = None
    win.after = lambda _ms, _fnc: None
    win.winfo_exists = lambda: True
    win.rebuilt = 0

    def reinit():
        win.rebuilt += 1
    win._reinit_tabs = reinit
    win._patch = mock.patch.object(sm, 'mirror_of', return_value=mirror)
    win._patch.start()
    return win


class TestUnreadPage(unittest.TestCase):
    def setUp(self):
        self.mirror = _Mirror({'port_cfgs', 'guestbook'})
        self.pages = {'port': _Page(), 'general_settings': _Page(), 'beacon_settings': _Page()}
        self.win = _win(self.mirror, self.pages)
        self.addCleanup(self.win._patch.stop)
        for name in self.pages:
            sm.SettingsMain._take_unread(self.win, name)

    def test_built_without_values_is_marked(self):
        self.assertEqual(self.win._built_unread, {'port': ['port_cfgs'], 'general_settings': ['guestbook']})

    def test_ok_leaves_those_pages_out_and_says_so(self):
        sm.SettingsMain._save_tabs(self.win)
        self.assertEqual((self.pages['port'].saved, self.pages['general_settings'].saved), (0, 0))
        self.assertEqual(self.pages['beacon_settings'].saved, 1)        # counter-check: read - saved as before
        self.assertEqual(len(self.win.lines), 1)
        self.assertIn(get_strTab('port', 0).strip(), self.win.lines[0])

    def test_built_again_once_the_values_came(self):
        sm.SettingsMain._unread_round(self.win)
        self.assertEqual(self.win.rebuilt, 0)                           # not there yet
        self.mirror.missing.clear()
        sm.SettingsMain._unread_round(self.win)
        self.assertEqual(self.win.rebuilt, 1)
        self.assertEqual(self.win._built_unread, {})
        sm.SettingsMain._save_tabs(self.win)
        self.assertEqual(self.pages['port'].saved, 1)

    def test_input_is_kept_and_not_saved(self):
        self.pages['port'].changed = True
        self.mirror.missing.clear()
        sm.SettingsMain._unread_round(self.win)
        self.assertEqual(self.win.rebuilt, 0)
        sm.SettingsMain._save_tabs(self.win)
        self.assertEqual(self.pages['port'].saved, 0)

    def test_pages_of_other_kinds_are_not_asked(self):
        """ only 'core' pages (REMOTE_PAGES): a page without core areas never counts as unread """
        sm.SettingsMain._take_unread(self.win, 'cfg_monc_tab')
        self.assertNotIn('cfg_monc_tab', self.win._built_unread)


class TestMirrorUnread(unittest.TestCase):
    def test_local_never_unread(self):
        from cfg.cfg_mirror import CfgMirror
        mirror = CfgMirror.__new__(CfgMirror)
        mirror._remote = None
        self.assertEqual(mirror.unread(['port_cfgs']), [])

    def test_remote_names_what_it_does_not_hold(self):
        from cfg.cfg_mirror import CfgMirror, GUI_AREAS
        mirror = CfgMirror.__new__(CfgMirror)
        mirror._remote = SimpleNamespace(holds=lambda area: area == 'stat_cfgs')
        gui_area = sorted(GUI_AREAS)[0]
        self.assertEqual(mirror.unread(['port_cfgs', 'stat_cfgs', gui_area]), ['port_cfgs'])


class TestBbsWindow(unittest.TestCase):
    """ the same in the PMS/BBS settings window (x10: forward ports empty; OK sends the BBS config whole) """
    def win(self, missing):
        from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as bm
        win = bm.BBSSettingsMain.__new__(bm.BBSSettingsMain)
        win._lang, win._busy, win.lines, win.saved, win.closed, win.opened = 0, False, [], [], [], []
        win.mirror = _Mirror(missing)
        manager = SimpleNamespace(open_settings_window=win.opened.append)
        win._root_win = SimpleNamespace(sysMsg_to_monitor=win.lines.append, toplevel_manager=manager,
                                        main_win=SimpleNamespace(after=lambda _ms, fnc: fnc()))
        win._msg_label = None
        win._ok_b = win._save_b = SimpleNamespace(state=lambda *_a: None)
        win._save_cfg = lambda done=None: win.saved.append(1)
        win.after = lambda _ms, _fnc: None
        win.winfo_exists = lambda: True
        win.destroy_win = lambda: win.closed.append(1)
        win.changed = False
        win.has_changes = lambda: win.changed
        patcher = mock.patch.object(bm.ui_access, 'mirror_of', return_value=win.mirror)
        patcher.start()
        self.addCleanup(patcher.stop)
        win._unread = bm.BBSSettingsMain._unread_now(win)
        return win, bm

    def test_not_saved_while_unread(self):
        win, bm = self.win({'port_cfgs'})
        with mock.patch.object(bm, 'show_state'):
            self.assertIs(win._run_save(close=True), False)
        self.assertEqual(win.saved, [])
        self.assertEqual(len(win.lines), 1)

    def test_read_saves_as_before(self):
        win, bm = self.win(())
        win._run_save()
        self.assertEqual(win.saved, [1])

    def test_opens_again_once_they_came(self):
        win, bm = self.win({'bbs_main'})
        bm.BBSSettingsMain._unread_round(win)
        self.assertEqual(win.closed, [])
        win.mirror.missing.clear()
        bm.BBSSettingsMain._unread_round(win)
        self.assertEqual((win.closed, win.opened), ([1], ['pms_all_sett']))

    def test_input_is_kept(self):
        win, bm = self.win({'bbs_main'})
        win.changed = True
        win.mirror.missing.clear()
        bm.BBSSettingsMain._unread_round(win)
        self.assertEqual(win.closed, [])


class TestRefused(unittest.TestCase):
    """ GCV-20: cfg.get refused for the role - named as such, never as 'not read yet' """
    def test_refused_areas(self):
        from cfg.cfg_mirror import CfgMirror
        mirror = CfgMirror.__new__(CfgMirror)
        mirror._remote = SimpleNamespace(holds=lambda area: False,
                                         failed={'prp_cfg': "cfg.get: needs role 'admin'", 'ft_cfg': 'no answer'})
        self.assertEqual(mirror.refused(['prp_cfg', 'ft_cfg']), ['prp_cfg'])
        self.assertEqual(mirror.unread(['prp_cfg', 'ft_cfg']), ['ft_cfg', 'prp_cfg'])


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        for key in ('cfg_page_unread_note', 'cfg_page_unread_short', 'cfg_page_unread_skipped', 'cfg_page_admin_only'):
            row = STR_TABLE_GUI_R83[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        for lang in range(11):
            self.assertIn('x', get_strTab('cfg_page_unread_note', lang).format(areas='x'))
            self.assertIn('x', get_strTab('cfg_page_admin_only', lang).format(areas='x'))
            self.assertIn('x', get_strTab('cfg_page_unread_skipped', lang).format(pages='x'))



from tests.display_ok import display_ok          # noqa: E402
from fit_themes import each_theme                # noqa: E402


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme
class TestFitNote(unittest.TestCase):
    """ the red line next to OK / Save / Cancel: one line, every language, the settings window at 1200 px (its size)
        and the screens 1280x720 / 1536x810, also with 10 % wider fonts """
    WIDTHS = (1200, 1280, 1536)

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except Exception:                       # TclError: no Tk
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def misfits(self):
        import tkinter as tk
        from tkinter import ttk
        rows = []
        for lang in range(11):
            for width in self.WIDTHS:
                top = tk.Toplevel(self.root)
                top.geometry(f'{width}x200+0+0')
                bar = ttk.Frame(top)
                bar.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=10)       # as SettingsMain's btn_frame
                ttk.Button(bar, text=' OK ').pack(side=tk.LEFT)
                ttk.Button(bar, text=get_strTab('save', lang)).pack(side=tk.LEFT)
                ttk.Button(bar, text=get_strTab('cancel', lang)).pack(side=tk.RIGHT, anchor=tk.E)
                note = ttk.Label(bar, text=get_strTab('cfg_page_unread_short', lang), foreground='red')
                note.pack(side=tk.LEFT, padx=(16, 8))
                top.update()
                need = bar.winfo_reqwidth()
                if need > width - 20 or note.winfo_reqheight() > 2 * ttk.Label(bar, text='X').winfo_reqheight():
                    rows.append((lang, width, need))
                top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_cover_hides_the_page(self):
        """ GCV-20 / GCV-12: the page's widgets (factory values) lie under a cover with the reason """
        import tkinter as tk
        from tkinter import ttk
        top = tk.Toplevel(self.root)
        top.geometry('800x400+0+0')
        page = ttk.Frame(top)
        page.pack(fill=tk.BOTH, expand=True)
        ttk.Entry(page).pack()
        mirror = _Mirror({'prp_cfg'})
        mirror.refused = lambda areas: list(areas)
        win = _win(mirror, {'prp_settings': page})
        self.addCleanup(win._patch.stop)
        sm.SettingsMain._take_unread(win, 'prp_settings')
        top.update()
        covers = [w for w in page.winfo_children() if w.winfo_manager() == 'place']
        self.assertEqual(len(covers), 1)
        self.assertEqual((covers[0].winfo_width(), covers[0].winfo_height()), (page.winfo_width(), page.winfo_height()))
        texts = [w.cget('text') for w in covers[0].winfo_children()]
        self.assertEqual(texts, [get_strTab('cfg_page_admin_only', 0).format(areas='prp_cfg')])
        top.destroy()

    def test_fits_with_ten_percent_wider_fonts(self):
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
