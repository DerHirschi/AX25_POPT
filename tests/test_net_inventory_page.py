"""
Settings page "Network inventory" with the number fields (gap audit R43 KOORDINATION>DB-29): numbers saved and the
inventory reloaded, a number out of range saves nothing, state line above the inner tabs, strings in 11 languages,
fit in both rooms and all languages - also with the error lines and wider fonts. Invented values only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.net_inventory_cfg import LIMITS, getNew_net_inventory_cfg
from cfg.string_tab_userdb import STR_TABLE_USERDB
from gui.settings import net_inventory_model as nm
from settings_fit_base import THEMES, PageFitTest, all_langs


class _Store:
    def __init__(self):
        self.cfg = getNew_net_inventory_cfg()
        self.saved = 0

    def get_net_inventory_cfg(self):
        return dict(self.cfg)

    def set_net_inventory_cfg(self, cfg):
        self.cfg = dict(cfg)
        self.saved += 1


class PageTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        from gui.settings import guiNetInventorySettings as page_mod
        self.store = _Store()
        self.ph = SimpleNamespace(reload_net_inventory=mock.Mock(return_value=None),
                                  net_inventory_running=lambda: False)
        patcher = mock.patch.object(page_mod, 'POPT_CFG', self.store)
        patcher.start()
        self.addCleanup(patcher.stop)
        # R56: netinv.running / netinv.reload on a stub core (tests/settings_fake.py)
        import core.net_inventory.ui_port  # noqa: F401  (registers netinv.*)
        from settings_fake import settings_owner
        self.win = settings_owner(reload_net_inventory=self.ph.reload_net_inventory,
                                  net_inventory_running=self.ph.net_inventory_running)
        self.page = page_mod.NetInventorySettings(self.root, self.win)

    def test_numbers_saved_and_reloaded(self):
        self.assertFalse(self.page.has_changes())
        self.assertFalse(self.page.save_config())
        self.page._num_vars['keep_event_d'].set('42')
        self.page._num_vars['pull_s'].set(str(LIMITS['pull_s'][1]))
        self.assertTrue(self.page.has_changes())
        self.assertTrue(self.page.save_config())
        self.assertEqual((self.store.cfg['keep_event_d'], self.store.cfg['pull_s']), (42, LIMITS['pull_s'][1]))
        self.assertFalse(self.store.cfg['enabled'])                     # switches stay as they were
        self.ph.reload_net_inventory.assert_called_once_with()
        self.assertEqual(self.win.ui_client.calls, [('netinv.reload', {})])
        self.assertFalse(self.page.has_changes())

    def test_out_of_range_saves_nothing(self):
        self.page._vars['enabled'].set(True)
        self.page._num_vars['tx_pause_ms'].set(str(LIMITS['tx_pause_ms'][1] + 1))
        self.page._num_vars['buffer_max'].set('many')
        self.assertFalse(self.page.save_config())
        self.assertEqual(self.store.saved, 0)
        self.assertEqual(sorted(e[0] for e in self.page.errors), ['buffer_max', 'tx_pause_ms'])
        self.assertIn(nm.label('tx_pause_ms', self.page._lang), self.page._error_label.cget('text'))
        self.ph.reload_net_inventory.assert_not_called()
        self.page._num_vars['tx_pause_ms'].set('5')
        self.page._num_vars['buffer_max'].set(str(LIMITS['buffer_max'][0]))
        self.assertTrue(self.page.save_config())                        # fixed: saved with the switch
        self.assertEqual(self.page._error_label.cget('text'), '')
        self.assertTrue(self.store.cfg['enabled'])
        self.assertEqual(self.store.cfg['tx_pause_ms'], 5)

    def test_switch_alone(self):
        self.page._vars['src_aprs_is'].set(True)
        self.assertTrue(self.page.has_changes())
        self.assertTrue(self.page.save_config())
        self.assertTrue(self.store.cfg['src_aprs_is'])

    def test_state_line_above_the_inner_tabs(self):
        """ USERDB>DB-26: the state stays in sight whatever inner tab is open """
        notebooks = [w for w in self.page.winfo_children() if w.winfo_class() == 'TNotebook']
        self.assertEqual(len(notebooks), 1)
        self.assertLess(int(self.page._state.grid_info()['row']), int(notebooks[0].grid_info()['row']))
        self.assertEqual(len(notebooks[0].tabs()), 1 + len(nm.TABS))

    def test_strings_in_eleven_languages(self):
        for key in list(nm.TABS) + ['ni_hint_keep', 'ni_err_range']:
            self.assertEqual(len(LANG_IND), len(STR_TABLE_USERDB[key]), key)
        for texts in STR_TABLE_USERDB['ni_err_range']:
            self.assertEqual(texts.count('{}'), 3)


class TestFit(PageFitTest):
    """ B-0400: every inner tab fits, also with three error lines shown and 10 % wider fonts """

    @staticmethod
    def prepare(page):
        for key in ('pull_s', 'buffer_max', 'keep_event_d', 'pos_jump_km'):
            page._num_vars[key].set('x' * 30)
        page.save_config()
        assert len(page.errors) == 4

    def test_fits_with_errors(self):
        from gui.settings.guiNetInventorySettings import NetInventorySettings
        self.assertFits(NetInventorySettings, prepare=self.prepare, langs=all_langs())

    def test_fits_wider_fonts(self):
        from gui.settings.guiNetInventorySettings import NetInventorySettings
        self.assertFitsWiderFonts(NetInventorySettings, prepare=self.prepare)

    def test_fits_wider_fonts_in_every_theme(self):
        """ KOORDINATION>USERDB-53: the retention tab (8 fields, hint) was 6 px short in the default theme and
        42 px in clam with the error lines and wider fonts - the hint now sits under the first column only;
        KOORDINATION>USERDB-134: awdark/awlight were 32 px short (retention) and 20 px (load, DE) - tighter padding,
        load in two columns, page hint and error lines over the full width """
        from gui.settings.guiNetInventorySettings import NetInventorySettings
        self.assertFitsWiderFonts(NetInventorySettings, prepare=self.prepare, langs=all_langs(), themes=THEMES)


if __name__ == '__main__':
    unittest.main()
