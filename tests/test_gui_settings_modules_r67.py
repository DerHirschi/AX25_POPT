"""
N131 M3, GUI-2 NIT 186 (R67): an open settings window follows a module change at once - the pages of a hidden module
leave the navigation, shown ones come back; was the page shown the one that goes, the first page is shown and the
module hint says why. Hiding never saves or switches anything.
"""
import types
import unittest
from tkinter import ttk
from unittest import mock

from gui import gui_modules as gm

TERM = gm.make_cfg(gm.PROFILES['term'])
ALL = gm.make_cfg(gm.PROFILES['all'])


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class _Page(ttk.Frame):
    def __init__(self, parent, _owner):
        super().__init__(parent)
        self.destroyed = False
        self.changed = False

    def has_changes(self):
        return self.changed

    def destroy_win(self):
        self.destroyed = True


class TestSettingsFollow(unittest.TestCase):
    PAGES = ('general_settings', 'port', 'web_settings', 'prp_settings')

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        from gui.settings import settings_nav as sn
        from gui.settings.guiSettingsMain import SettingsMain
        self.cls = SettingsMain
        self.win = types.SimpleNamespace(_lang=0, _root_win=mock.Mock(), _tab_list={})
        self.win._all_pages = {k: _Page for k in self.PAGES}
        self.win._win_tab = dict(self.win._all_pages)
        self.win._tabControl = sn.PageStack(self.root, 0, on_build=lambda n, p: self.win._tab_list.update({n: p}))
        for name in self.PAGES:
            self.win._tabControl.add_page(name, _Page, self.win, name)
        self.win._tabControl.fill()
        self.win._page_gone_hint = mock.Mock()
        self.win._page_changed = types.MethodType(self.cls._page_changed, self.win)

    def follow(self, cfg):
        with mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=cfg):
            return self.cls.apply_modules(self.win)

    def test_pages_go_and_come_back(self):
        self.win._tabControl.select('port')
        self.assertTrue(self.follow(TERM))
        self.assertEqual(self.win._tabControl.names(), ['general_settings', 'port'])
        self.assertEqual(list(self.win._win_tab), ['general_settings', 'port'])
        self.win._page_gone_hint.assert_not_called()          # the page shown stays
        self.assertEqual(self.win._tabControl.select(), 'port')
        self.assertTrue(self.follow(ALL))
        self.assertEqual(sorted(self.win._tabControl.names()), sorted(self.PAGES))

    def test_shown_page_gone_gives_the_hint(self):
        self.win._tabControl.select('web_settings')
        page = self.win._tab_list['web_settings']
        self.follow(TERM)
        self.assertTrue(page.destroyed)
        self.assertNotIn('web_settings', self.win._tab_list)       # its input is not saved later
        self.assertEqual(self.win._tabControl.select(), 'general_settings')
        self.win._page_gone_hint.assert_called_once_with('web_settings')

    def test_no_change_no_rebuild(self):
        self.assertFalse(self.follow(ALL))                          # counter-check


class TestMainPassesItOn(unittest.TestCase):
    def test_apply_modules_reaches_the_settings_window(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        sett = mock.Mock()
        gui = types.SimpleNamespace(_guiUtils=mock.Mock(), apply_module_views=mock.Mock(),
                                    toplevel_manager=types.SimpleNamespace(settings_win=sett))
        PoPT_GUI_Main.apply_modules(gui)
        sett.apply_modules.assert_called_once_with()
        gui.toplevel_manager.settings_win = None                    # no settings window: nothing to do
        PoPT_GUI_Main.apply_modules(gui)


class TestUnsavedInputStays(TestSettingsFollow):
    """ GUI-2 SOLL (KOORDINATION>PLAN-WIZARD-31): a page with unsaved input does not go silently """

    def test_changed_page_stays_until_saved(self):
        self.win._tabControl.select('web_settings')
        self.win._tabControl.select('port')                     # built, then another page shown
        page = self.win._tab_list['web_settings']
        page.changed = True
        self.follow(TERM)
        self.assertIn('web_settings', self.win._tabControl.names())
        self.assertFalse(page.destroyed)
        self.assertEqual(self.win._kept_pages, {'web_settings'})
        said = [c.args[0] for c in self.win._root_win.sysMsg_to_monitor.call_args_list]
        self.assertEqual(len(said), 1)
        self.assertIn('ungespeicherte', said[0])
        self.follow(TERM)                                       # said once
        self.assertEqual(self.win._root_win.sysMsg_to_monitor.call_count, 1)
        page.changed = False                                    # saved: now it goes
        self.follow(TERM)
        self.assertNotIn('web_settings', self.win._tabControl.names())
        self.assertTrue(page.destroyed)
        self.win._page_gone_hint.assert_not_called()

    def test_kept_page_back_when_shown_again(self):
        self.win._tabControl.select('prp_settings')
        self.win._tabControl.select('port')
        self.win._tab_list['prp_settings'].changed = True
        self.follow(TERM)
        self.follow(ALL)
        self.assertEqual(self.win._kept_pages, set())
        self.assertFalse(self.win._tab_list['prp_settings'].destroyed)

    def test_unchanged_page_goes(self):                         # counter-check
        self.win._tabControl.select('web_settings')
        self.win._tabControl.select('port')
        page = self.win._tab_list['web_settings']
        self.follow(TERM)
        self.assertTrue(page.destroyed)
        self.win._root_win.sysMsg_to_monitor.assert_not_called()

    def test_cannot_tell_keeps(self):
        self.win._tabControl.select('web_settings')
        self.win._tabControl.select('port')
        self.win._tab_list['web_settings'].has_changes = mock.Mock(side_effect=RuntimeError('x'))
        with mock.patch('gui.settings.guiSettingsMain.logger') as log:
            self.follow(TERM)
        log.warning.assert_called_once()
        self.assertIn('web_settings', self.win._tabControl.names())


if __name__ == '__main__':
    unittest.main()
