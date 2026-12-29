"""PRIO 55: hint for the station type CONV in the station settings tab (gui/settings/guiStationSettings.py).
Shown only for CONV, follows the choice; texts in 11 languages. Needs a display (xvfb-run -a). Invented calls."""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.constant import CLI_TYP_CONVERSE
from cfg.string_tab_converse import STR_TABLE_CONVERSE
from tests.display_ok import display_ok

CALL = 'MD2NOD-10'


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        for key in ('stat_conv_hint', 'stat_conv_tip'):
            row = STR_TABLE_CONVERSE[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestStationTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, 'u', CALL))
        from settings_fake import station_texts_over_core
        station_texts_over_core(self, tmp, [CALL])              # R58: the texts go over the core
        for p in (patch('gui.settings.guiStationSettings.POPT_CFG.get_guiCFG_language', return_value=0),):
            p.start()
            self.addCleanup(p.stop)
        self.root.style_name = 'default'

    def _tab(self, cli):
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        return StatSetTab({'stat_parm_Call': CALL, 'stat_parm_cli': cli}, nb, self.root)

    def test_hint_only_for_conv(self):
        tab = self._tab(CLI_TYP_CONVERSE)
        self.assertIn('Converse', tab._conv_hint.cget('text'))
        tab._cli_select_var.set('NODE')
        tab.chk_CLI()
        self.assertEqual(tab._conv_hint.cget('text'), '')
        tab._cli_select_var.set(CLI_TYP_CONVERSE)
        tab.chk_CLI()
        self.assertEqual(tab._conv_hint.cget('text'), STR_TABLE_CONVERSE['stat_conv_hint'][0])

    def test_no_hint_for_other_types(self):
        self.assertEqual(self._tab('NODE')._conv_hint.cget('text'), '')


if __name__ == '__main__':
    unittest.main()
