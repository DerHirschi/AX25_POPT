"""
PRIO 76 U3c: settings section "PRP over UI" (gui/settings/prp_ui_section.py) - pair keys entered locally,
the list never shows a key, switch and mode saved with the PRP tab, texts in all languages. Needs DISPLAY.
"""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.settings.prp_ui_section import PRPUISection, check_pair, MODE_KEYS
from prp.prp_ui.ui_sig import UISigStore, format_key

KEY = bytes(range(16))
KEYS = ('prp_ui_title', 'prp_ui_enabled', 'prp_ui_hint', 'prp_ui_mode', 'prp_ui_mode_passive', 'prp_ui_mode_normal',
        'prp_ui_mode_aggressive', 'prp_ui_pairs', 'prp_ui_call', 'prp_ui_own', 'prp_ui_peer', 'prp_ui_key',
        'prp_ui_key_new', 'prp_ui_key_new_hint', 'prp_ui_key_set', 'prp_ui_key_remove', 'prp_ui_err_call',
        'prp_ui_err_key', 'prp_ui_err_store', 'prp_ui_saved', 'prp_ui_removed')


class TkFreeTest(unittest.TestCase):
    def test_check_pair(self):
        own, peer, key, err = check_pair('md1abc', 'MD2XYZ-3', format_key(KEY))
        self.assertEqual((own, peer, key, err), ('MD1ABC', 'MD2XYZ-3', KEY, None))
        self.assertEqual(check_pair('MD1ABC', 'MD1ABC', format_key(KEY))[3], 'prp_ui_err_call')
        self.assertEqual(check_pair('MD1ABC', '', format_key(KEY))[3], 'prp_ui_err_call')
        self.assertEqual(check_pair('MD1ABC', 'MD2XYZ', '1234')[3], 'prp_ui_err_key')

    def test_texts_all_languages(self):
        for key in KEYS:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual({t.count('{}') for t in texts}, {texts[0].count('{}')}, key)


class SectionTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = UISigStore(os.path.join(self.dir, 'keys.json'))
        self.sec = PRPUISection(self.root, lambda k: STR_TABLE[k][0], own_calls=['MD1ABC'], store=self.store)

    def _rows(self):
        return [tuple(self.sec.tree.item(i, 'values')) for i in self.sec.tree.get_children()]

    def test_new_save_list_remove(self):
        self.sec.new_key()
        key_text = self.sec.key_var.get()
        self.assertEqual(len(key_text.replace('-', '')), 32)
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('md2xyz')
        self.assertTrue(self.sec.save_key())
        self.assertEqual(self.sec.key_var.get(), '')                  # not left in the field
        self.assertTrue(self.store.has_key('MD1ABC', 'MD2XYZ'))
        self.assertEqual(self._rows(), [('MD1ABC', 'MD2XYZ')])
        self.assertNotIn(key_text.replace('-', ''), str(self._rows()))
        self.sec.tree.selection_set(self.sec.tree.get_children()[0])
        self.sec._on_select()
        self.assertEqual((self.sec.own_var.get(), self.sec.peer_var.get(), self.sec.key_var.get()),
                         ('MD1ABC', 'MD2XYZ', ''))
        self.assertTrue(self.sec.remove_key())
        self.assertEqual(self._rows(), [])

    def test_bad_input_and_store_error(self):
        self.sec.own_var.set('MD1ABC')
        self.sec.peer_var.set('MD2XYZ')
        self.sec.key_var.set('zu kurz')
        self.assertFalse(self.sec.save_key())
        self.assertEqual(self.sec.msg.cget('text'), STR_TABLE['prp_ui_err_key'][0])
        self.assertEqual(self.sec.key_var.get(), 'zu kurz')     # did not parse: went nowhere, stays to correct
        self.sec.key_var.set(format_key(KEY))
        with mock.patch.object(self.store, 'set_key', side_effect=OSError('disk')):
            self.assertFalse(self.sec.save_key())
        self.assertIn('OSError', self.sec.msg.cget('text'))
        self.assertEqual(self.sec.key_var.get(), '')      # KANN 2: cleared, set or not

    def test_load_save_mode(self):
        self.sec.load({'ui_enabled': True, 'ui_mode': 'passive'})
        cfg = {}
        self.sec.save_into(cfg)
        self.assertEqual(cfg, {'ui_enabled': True, 'ui_mode': 'passive'})
        self.sec.load({'ui_enabled': 'ja', 'ui_mode': 'unbekannt'})
        self.sec.save_into(cfg)
        self.assertEqual(cfg, {'ui_enabled': False, 'ui_mode': 'normal'})
        self.sec.mode_var.set(STR_TABLE['prp_ui_mode_aggressive'][0])
        self.sec.save_into(cfg)
        self.assertEqual(cfg['ui_mode'], 'aggressive')
        self.assertEqual(MODE_KEYS, ('passive', 'normal', 'aggressive'))

    def test_prp_tab_saves_switch(self):
        from cfg.popt_config import POPT_CFG
        from gui.settings import guiPRPSettings
        saved = {}
        with mock.patch.object(type(POPT_CFG), 'prp_cfg', new_callable=mock.PropertyMock,
                               return_value={'ui_enabled': False, 'ui_mode': 'normal'}), \
                mock.patch.object(POPT_CFG, 'set_prp_cfg', side_effect=saved.update), \
                mock.patch.object(guiPRPSettings, 'PRPUISection',
                                  lambda parent, get, own_calls=(), store=None: PRPUISection(parent, get, own_calls,
                                                                                 store=self.store)):
            tab = guiPRPSettings.PRPSettings(self.root)
            tab.ui_section.enabled_var.set(True)
            tab.save_config()
        self.assertIs(saved.get('ui_enabled'), True)

    def test_prp_tab_fits_without_scrolling(self):
        """ GUI rule 1280x720: the settings notebook gives a page 580 px (guiSettingsMain), no scrolling """
        from gui.settings import guiPRPSettings
        from tests.test_gui_prp_shell_section import FakeProxy
        with mock.patch.object(guiPRPSettings, 'PRPUISection',
                               lambda parent, get, own_calls=(), store=None: PRPUISection(parent, get, own_calls,
                                                                              store=self.store)), \
                mock.patch.object(guiPRPSettings, 'ShellProxy', lambda _win: FakeProxy(dict(
                    FakeProxy().st, warnings=[['prp_sh_warn_groups', 'docker, sudo'], ['prp_sh_warn_macos', '']],
                    pairs=[['MD1ABC-2', 'MD2XYZ']] * 3))):
            tab = guiPRPSettings.PRPSettings(self.root)
        tab.pack()
        self.root.update_idletasks()
        self.assertLessEqual(tab.winfo_reqheight(), 580)
        self.assertLessEqual(tab.winfo_reqwidth(), 1000)
        self.assertEqual(len(tab.pages.tabs()), 2)       # PRIO 104 variant B: the console is a row of the options
        top = tab.open_shell()                           # its dialog fits 1280x720 too
        self.root.update_idletasks()
        self.assertLessEqual(top.winfo_reqheight(), 680)
        self.assertLessEqual(top.winfo_reqwidth(), 1000)
        self.assertIs(tab.open_shell(), top)             # one dialog at a time


if __name__ == '__main__':
    unittest.main()
