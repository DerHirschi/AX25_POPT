"""Gap audit r53 (KOORDINATION>GUI-2-66 point 2): prp_cfg.ui_obj_enabled / ui_obj_passive / ui_obj_mode /
ui_obj_bc_from in the PRP tab, section "PRP over UI" (gui/settings/prp_ui_section.py) beside ui_enabled/ui_mode.
Round trip through the tab and the core's reader prp/prp_ui/obj_cfg.obj_cfg, limits (calls without SSID, at most
BC_FROM_MAX), a bad list saves nothing, texts in 11 languages. Calls MD<n>xxx only. Needs DISPLAY for the tab."""
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from unittest import mock

from cfg.popt_config import Main_CFG
from cfg.string_tab import STR_TABLE
from cfg_tmpdir import TmpDataDirMixin
from gui.settings.prp_ui_section import parse_bc_from
from prp.prp_ui.obj_cfg import BC_FROM_MAX, obj_cfg

KEYS = ('prp_ui_obj_enabled', 'prp_ui_obj_enabled_tip', 'prp_ui_obj_passive', 'prp_ui_obj_passive_tip',
        'prp_ui_obj_mode', 'prp_ui_obj_mode_tip', 'prp_ui_obj_bc_from', 'prp_ui_obj_bc_from_tip',
        'prp_ui_err_bc_from')


class TkFreeTest(unittest.TestCase):
    def test_parse_bc_from(self):
        self.assertEqual(parse_bc_from('md1abc, MD2XYZ;md1abc  MD3QWE'), (['MD1ABC', 'MD2XYZ', 'MD3QWE'], None))
        self.assertEqual(parse_bc_from(''), ([], None))
        self.assertEqual(parse_bc_from('MD1ABC, MD2XYZ-3'), (None, 'MD2XYZ-3'))       # without SSID
        self.assertEqual(parse_bc_from('MD1ABC, MD1TOOLONG'), (None, 'MD1TOOLONG'))
        many = ', '.join(f'MD{i % 10}A{chr(65 + i // 10)}' for i in range(BC_FROM_MAX + 1))
        self.assertIsNotNone(parse_bc_from(many)[1])                                  # limit of obj_cfg

    def test_texts_all_languages(self):
        for key in KEYS:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
            self.assertEqual({t.count('{}') for t in texts}, {texts[0].count('{}')}, key)


class TabTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.cfg = Main_CFG()
        p = mock.patch('gui.settings.guiPRPSettings.POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def tab(self):
        from tkinter import ttk
        from gui.settings.guiPRPSettings import PRPSettings
        nb = ttk.Notebook(self.root)
        tab = PRPSettings(nb)
        nb.add(tab, text='x')
        return tab

    def test_defaults_shown(self):
        sec = self.tab().ui_section
        self.assertEqual((sec.obj_enabled_var.get(), sec.obj_passive_var.get(), sec.obj_bc_var.get()),
                         (False, False, ''))
        self.assertEqual(sec.obj_mode_var.get(), STR_TABLE['prp_ui_mode_passive'][self.cfg.get_guiCFG_language()])

    def test_round_trip_to_the_reader(self):
        sec = self.tab().ui_section
        sec.obj_enabled_var.set(True)
        sec.obj_passive_var.set(True)
        sec.obj_mode_var.set(sec._mode_texts[2])                    # aggressive
        sec.obj_bc_var.set('md1abc, MD2XYZ')
        self.assertTrue(self._save(sec))
        stored = self.cfg.prp_cfg
        self.assertEqual((stored['ui_obj_enabled'], stored['ui_obj_passive'], stored['ui_obj_mode'],
                          stored['ui_obj_bc_from']), (True, True, 'aggressive', ['MD1ABC', 'MD2XYZ']))
        read = obj_cfg(stored)                                      # what the core uses
        self.assertEqual((read['ui_obj_enabled'], read['ui_obj_mode'], read['ui_obj_bc_from']),
                         (True, 'aggressive', {'MD1ABC', 'MD2XYZ'}))
        sec2 = self.tab().ui_section                                # read back
        self.assertEqual((sec2.obj_enabled_var.get(), sec2.obj_bc_var.get()), (True, 'MD1ABC, MD2XYZ'))
        self.assertEqual(sec2.obj_mode_var.get(), sec._mode_texts[2])

    def test_bad_call_saves_nothing(self):
        tab = self.tab()
        before = dict(self.cfg.prp_cfg)
        tab.ui_section.obj_enabled_var.set(True)
        tab.ui_section.obj_bc_var.set('MD1ABC, MD2XYZ-7')
        self.assertFalse(tab.save_config())
        self.assertIn('MD2XYZ-7', tab.ui_section.msg.cget('text'))
        self.assertEqual(self.cfg.prp_cfg, before)

    def _save(self, sec):
        tab = self._tab_of(sec)
        return tab.save_config()

    @staticmethod
    def _tab_of(widget):
        from gui.settings.guiPRPSettings import PRPSettings
        while not isinstance(widget, PRPSettings):
            widget = widget.master
        return widget


if __name__ == '__main__':
    unittest.main()
