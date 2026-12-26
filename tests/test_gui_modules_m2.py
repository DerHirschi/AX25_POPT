"""
N131 M2 (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md 1.5/1.6): settings pages, settings windows and the row menus
of the input, QSO and MH windows follow the GUI modules shown. Hiding never switches anything off.
"""
import types
import unittest
from unittest import mock

from gui import gui_modules as gm

TERM = gm.make_cfg(gm.PROFILES['term'])
ALL = gm.make_cfg(gm.PROFILES['all'])


def patched(cfg):
    return mock.patch('gui.guiMain.module_hint.modules_cfg', return_value=cfg)


class TestSettingsPages(unittest.TestCase):
    PAGES = {'general_settings': 1, 'prp_settings': 2, 'port': 3, 'web_settings': 4, 'new_page': 5}

    def test_term_keeps_basic_pages_in_order(self):
        from gui.settings.guiSettingsMain import shown_pages
        with patched(TERM):
            self.assertEqual(list(shown_pages(self.PAGES)), ['general_settings', 'port', 'new_page'])

    def test_all_keeps_every_page(self):
        from gui.settings.guiSettingsMain import shown_pages
        with patched(ALL):
            self.assertEqual(shown_pages(self.PAGES), self.PAGES)

    def test_broken_config_keeps_every_page(self):
        from gui.settings.guiSettingsMain import shown_pages
        with mock.patch('gui.guiMain.module_hint.modules_cfg', side_effect=RuntimeError('broken')):
            self.assertEqual(shown_pages(self.PAGES), self.PAGES)


class TestSettingsWindows(unittest.TestCase):
    """ GUI-2 NIT 2: open_settings_window asks OWNER['settings'] (setup center, keys reach it past the menu) """
    def manager(self, hidden, open_wins=None):
        from gui.guiMain import guiMain_ToplevelManager as tm
        man = types.SimpleNamespace(_settings_wins=dict(open_wins or {}), _settings_opening='', _gui_root=object(),
                                    _prune_settings_wins=lambda: None)
        man.module_hidden = mock.Mock(return_value=hidden)
        return tm, man

    def test_hidden_module_gives_the_hint(self):
        tm, man = self.manager(hidden=True)
        factory = mock.Mock()
        with mock.patch.dict(tm.SETTINGS_WINDOWS, {'aprs_sett': factory}):
            self.assertIsNone(tm.ToplevelManager.open_settings_window(man, 'aprs_sett'))
        man.module_hidden.assert_called_once_with('aprs_sett', 'settings')
        factory.assert_not_called()

    def test_window_open_already_stays_reachable(self):
        win = mock.Mock()
        tm, man = self.manager(hidden=True, open_wins={'aprs_sett': win})
        with mock.patch.dict(tm.SETTINGS_WINDOWS, {'aprs_sett': mock.Mock()}):
            self.assertIs(tm.ToplevelManager.open_settings_window(man, 'aprs_sett'), win)
        man.module_hidden.assert_not_called()
        win.lift.assert_called_once_with()

    def test_module_hidden_settings_kind(self):
        from gui.guiMain import guiMain_ToplevelManager as tm
        man = types.SimpleNamespace(_gui_root=types.SimpleNamespace(main_win=None, apply_modules=None))
        with patched(TERM), mock.patch('gui.guiMain.module_hint.ModuleHint') as hint:
            self.assertTrue(tm.ToplevelManager.module_hidden(man, 'aprs_sett', 'settings'))
            self.assertFalse(tm.ToplevelManager.module_hidden(man, 'all_sett', 'settings'))
        self.assertEqual(hint.call_args[0][1], 'aprs')


class TestRowMenus(unittest.TestCase):
    def utils(self, cfg):
        from gui.guiMain.guiMain_Utilities import GuiUtilities, module_menu_entries
        ut = types.SimpleNamespace(_getTabStr=lambda key: key, _toplevelMng=mock.Mock(), _root_cl=mock.Mock(),
                                   modules_cfg=lambda: cfg)
        ut.module_shown = lambda kind, key: GuiUtilities.module_shown(ut, kind, key)
        return module_menu_entries(ut)

    def test_term_hides_linkholder_file_priv(self):
        self.assertEqual(self.utils(TERM), [])

    def test_term_mail_keeps_send_file(self):
        self.assertEqual([e[1] for e in self.utils(gm.make_cfg(gm.PROFILES['term_mail']))], ['send_file'])

    def test_all_keeps_them(self):
        self.assertEqual([e[1] for e in self.utils(ALL)], ['linkholder', 'send_file', 'Priv'])

    def test_module_shown_fails_open(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        broken = types.SimpleNamespace(modules_cfg=mock.Mock(side_effect=RuntimeError('no config')))
        self.assertTrue(GuiUtilities.module_shown(broken, 'menu', 'priv'))
        self.assertTrue(GuiUtilities.module_shown(types.SimpleNamespace(modules_cfg=lambda: None), 'menu', 'priv'))

    def test_mh_dama_entry(self):
        from gui.guiMH import guiMH
        with patched(TERM):
            self.assertFalse(guiMH.dama_diag_shown())
        with patched(ALL):
            self.assertTrue(guiMH.dama_diag_shown())


if __name__ == '__main__':
    unittest.main()
