import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83-2 D5 (user 02.01., KOORDINATION>CORE-375): Settings > Station - each station tab has the switch "Send ANSI"
in the row above the text tabs (Max-Pac / Pac-Len / Prompt), off for a station stored before (no key) and for a
new one, the stored value shown, saving writes it (stat_parm_ansi, bool). The user DB window names its choice
station / on / off. Fit: the row in every station tab, 11 languages x 6 themes, 100 % and +10 % fonts, 1280x720
and 1536x810 (the room of settings_fit_base): never wider than its room - the tightest rest goes to the log
(the full page fit stays with test_gui_station_settings_fit).
R83-2 D4 (KOORDINATION>CORE-376): each text (C, Quit, Info, L-Info, News, unknown command, each text of each
variant) has its switch 'ANSI' in the row of its byte counter / its kind, off unless stored on; saving stores the
list stat_parm_ansi_texts (none on: no key). Geometry under xvfb. Calls invented (MD<n>xxx)."""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from fit_themes import THEMES, ready
from settings_fit_base import PageFitTest, ROOMS, all_langs
from tests.test_gui_pipe_u7 import _TkCase


class TestSwitch(_TkCase):
    def tab(self, **stored):
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.root.style_name = 'default'
        return StatSetTab(dict({'stat_parm_Call': 'MD1AAA', 'stat_parm_cli': 'NODE'}, **stored), nb, self.root)

    def test_label_and_place(self):
        from fnc.str_fnc import get_strTab
        tab = self.tab()
        self.assertEqual(tab._ansi_check.cget('text'), get_strTab('stx_ansi_send', 0))
        row = tab._ansi_check.master
        self.assertIs(row, tab._prompt.master.master)               # the row of Max-Pac / Pac-Len / Prompt
        self.assertIs(row.master.master, tab._textTab.master.master)    # above the text tabs, same page

    def test_off_when_missing_shows_stored(self):
        self.assertFalse(self.tab()._ansi_var.get())
        self.assertFalse(self.tab(stat_parm_ansi='yes')._ansi_var.get())     # only True is on
        self.assertTrue(self.tab(stat_parm_ansi=True)._ansi_var.get())

    def test_save_writes_the_bool(self):
        from fnc.ansi_strip import STAT_ANSI_KEY
        tx = mock.MagicMock()
        for value in (True, False):
            tab = self.tab()
            tab._was_stored = True
            tab._ansi_var.set(value)
            with mock.patch.object(tab, '_save_to_file'), mock.patch.object(tab, '_delete_file'), \
                    mock.patch.object(tab, '_send_texts'):
                tab._set_vars_to_cfg(tx)
            self.assertIs(tab.get_new_stat_sett()[STAT_ANSI_KEY], value)


class TestTextSwitches(_TkCase):
    tab = TestSwitch.tab

    def save(self, tab):
        tab._was_stored = True
        with mock.patch.object(tab, '_save_to_file'), mock.patch.object(tab, '_delete_file'), \
                mock.patch.object(tab, '_send_texts'):
            tab._set_vars_to_cfg(mock.MagicMock())
        return tab.get_new_stat_sett()

    def test_each_normal_text_off_and_in_the_counter_row(self):
        from fnc.str_fnc import get_strTab
        from gui.settings.guiStationSettings import NORMAL_TEXT_KINDS
        tab = self.tab()
        for kind in NORMAL_TEXT_KINDS:
            check = getattr(tab, f'_ansi_check_{kind}')
            self.assertEqual(check.cget('text'), get_strTab('stx_ansi_text', 0))
            self.assertFalse(tab._ansi_text_vars[kind].get(), kind)
        counter = [w for w in tab._ansi_check_ctx.master.winfo_children() if isinstance(w, ttk.Label)]
        self.assertEqual(str(counter[0].cget('textvariable')), str(tab._c_text_count_var))
        self.assertNotIn('stat_parm_ansi_texts', self.save(tab))              # none on: no key

    def test_stored_shown_and_saved(self):
        tab = self.tab(stat_parm_ansi_texts=['itx', 'utx'])
        self.assertEqual({k for k, v in tab._ansi_text_vars.items() if v.get()}, {'itx', 'utx'})
        tab._ansi_text_vars['itx'].set(False)
        tab._ansi_text_vars['ctx'].set(True)
        self.assertEqual(self.save(tab)['stat_parm_ansi_texts'], ['ctx', 'utx'])

    def test_variant_texts_each_on_its_own(self):
        vt_cfg = {'variants': ['afk', 'qrv']}
        with mock.patch('gui.settings.guiStationSettings.mirror_of') as mirror:
            mirror.return_value.get_station_text_cfg.return_value = vt_cfg
            mirror.return_value.get_pipe_CFG_fm_UID.return_value = {}
            tab = self.tab(stat_parm_ansi_texts=['afk.btx'])
        vt = tab.text_variant_tab
        self.assertEqual(vt.ansi_keys(), ['afk.btx'])
        vt._cur_variant, vt._cur_kind = 'qrv', 'ctx'
        vt._load_editor()
        self.assertFalse(vt._ansi_var.get())
        vt._ansi_var.set(True)
        self.assertEqual(sorted(vt.ansi_keys()), ['afk.btx', 'qrv.ctx'])     # only this variant's C-text
        vt._cur_variant, vt._cur_kind = 'afk', 'btx'
        vt._load_editor()
        self.assertTrue(vt._ansi_var.get())
        vt._cur_kind = 'ctx'
        vt._load_editor()
        self.assertFalse(vt._ansi_var.get())


class TestUserDbWords(unittest.TestCase):
    def test_station_on_off(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual([get_strTab('udb_ansi_' + m, 0) for m in ('auto', 'yes', 'no')], ['Station', 'an', 'aus'])
        self.assertEqual([get_strTab('udb_ansi_' + m, 1) for m in ('auto', 'yes', 'no')], ['station', 'on', 'off'])


class TestRowFits(PageFitTest):
    def rests(self):
        """ [(rest px, lang, room width)] of the switch row in every station tab """
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiStationSettings import StationSettingsWin
        out = []
        for lang in all_langs():
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                    mock.patch('gui.settings.guiStationSettings.POPT_CFG.get_guiCFG_language', return_value=lang):
                for width, height in ROOMS:
                    top, page = self.build(StationSettingsWin, width, height)
                    for tab in page._tab_list:
                        page._tabControl.select(tab.own_tab)                    # only the shown tab has a size
                        for _ in range(2):
                            top.update()
                        row = tab._ansi_check.master                            # packed fill='x': its room
                        out.append((row.winfo_width() - row.winfo_reqwidth(), lang, width))
                        # D6: the C text's row (counter, 'ANSI', 'Preview') and the variants tab's top row
                        foot = tab._ansi_check_ctx.master
                        out.append((foot.winfo_width() - foot.winfo_reqwidth(), lang, width, 'ctx row'))
                        tab._textTab.select(tab.text_variant_tab)
                        for _ in range(2):
                            top.update()
                        vrow = tab.text_variant_tab._preview_btn.master
                        out.append((vrow.winfo_width() - vrow.winfo_reqwidth(), lang, width, 'variant row'))
                    top.destroy()
        return out

    def test_fits_all(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows = []
        try:
            themes = ready(style)
            self.assertEqual(themes, THEMES)              # awdark/awlight too (the test host has them)
            for theme in themes:
                style.theme_use(theme)
                for factor in (1.0, 1.1):
                    guiCL_fit.scale_fonts(self.root, factor)
                    rows += [(r[0], factor, theme) + r[1:] for r in self.rests()]
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertTrue(rows)
        tight = min(rows)
        sys.stderr.write(f'\nStation row with "Send ANSI", tightest rest (px): {tight[0]} {tight[1:]}\n')
        self.assertEqual([r for r in rows if r[0] < 0], [])


if __name__ == '__main__':
    unittest.main()
