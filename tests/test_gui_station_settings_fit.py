import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Stations without a scroll bar (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'): the
list of prompt variables beside the prompt field made the row 37 px too wide at 1280x720 with DejaVu Sans (117 px
with 10 % wider fonts). The variables are behind ⓘ now (same text). Every station tab and inner tab fits at the
room of 1280x720 and 1536x810, in German and English, also with a converse station (its hint shown) and a pipe
station. The station row keeps less padding (20 instead of 50 px) for the converse hint.
R40: all 11 languages (the converse hint wraps; it was up to 92 px too wide in FR/IT/ES/PT with DejaVu +10 %); the
WinSTOP switches (feature/cli) are a tab of their own, as a row above the text tabs they cost the C text tab 5 px
at ws; a pipe station opens the Pipe tab (index 5 had become another tab)."""
import unittest
from unittest.mock import patch

from settings_fit_base import PageFitTest, ROOMS, all_langs
from fit_themes import each_theme  # noqa: E402


def page_cls():
    from gui.settings.guiStationSettings import StationSettingsWin
    return StationSettingsWin


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestStationFits(PageFitTest):

    def setUp(self):
        super().setUp()
        from cfg.constant import CLI_TYP_CONVERSE, CLI_TYP_PIPE
        from cfg.popt_config import POPT_CFG
        stations = POPT_CFG._config['stat_cfgs']
        stations['MD2XYZ']['stat_parm_cli'] = CLI_TYP_CONVERSE
        stations['MD3QWE-7']['stat_parm_cli'] = CLI_TYP_PIPE

    def test_fits(self):
        for lang in all_langs():
            with self.subTest(lang=lang), patch('gui.settings.guiStationSettings.POPT_CFG.get_guiCFG_language',
                                                return_value=lang):
                self.assertFits(page_cls())

    def test_fits_with_ten_percent_wider_fonts(self):
        for lang in all_langs():
            with self.subTest(lang=lang), patch('gui.settings.guiStationSettings.POPT_CFG.get_guiCFG_language',
                                                return_value=lang):
                self.assertFitsWiderFonts(page_cls())

    def _stat_tabs(self):
        _top, page = self.build(page_cls(), *ROOMS[0])
        return {tab._stat_call: tab for tab in page._tab_list}

    def test_winstop_switches_on_a_tab_of_their_own(self):
        from tkinter import ttk
        stat = self._stat_tabs()['MD1ABC']
        names = {str(v) for v in stat._ws_vars.values()}
        nb = stat._textTab
        self.assertEqual(nb.tab(nb.tabs()[-1], 'text'), 'WinSTOP')
        found = []

        def walk(w, out):
            if isinstance(w, ttk.Checkbutton) and str(w.cget('variable')) in names:
                out.append(w)
            for c in w.winfo_children():
                walk(c, out)
        walk(nb.nametowidget(nb.tabs()[-1]), found)
        self.assertEqual(len(found), len(names))
        above = []
        for child in stat.own_tab.winfo_children():
            if child is not nb.master:
                walk(child, above)
        self.assertEqual(above, [])

    def test_pipe_station_opens_the_pipe_tab(self):
        from cfg.constant import CLI_TYP_PIPE
        stat = self._stat_tabs()['MD3QWE-7']
        stat._cli_select_var.set(CLI_TYP_PIPE)
        stat.chk_CLI()
        self.assertEqual(stat._textTab.tab(stat._textTab.select(), 'text'), 'Pipe')

    def test_prompt_variables_behind_info_icon(self):
        from cli import cli_prompt
        from gui.gui_classes.guiCL_info import INFO
        _top, page = self.build(page_cls(), *ROOMS[0])
        icons, labels = [], []

        def walk(w):
            if w.winfo_class() == 'TLabel':
                (icons if w.cget('text') == INFO else labels).append(w)
            for c in w.winfo_children():
                walk(c)
        walk(page)
        self.assertIn(cli_prompt.VARIABLES, [getattr(i, 'info_text', None) for i in icons])
        self.assertNotIn(cli_prompt.VARIABLES, [str(lbl.cget('text')) for lbl in labels])


if __name__ == '__main__':
    unittest.main()
