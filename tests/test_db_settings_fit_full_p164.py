import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > Database, full fit (KOORDINATION>GUI-2-145, user 29.12.: every GUI change before the pick): every inner
tab - with "SD card" (PRIO 164 S7, the longest state line shown) and MySQL with all login rows and the error lines -
in all 11 languages x every theme, +10 % fonts, 1280x720 and 1536x810 (the room narrowed by the wider navigation
column of a language). No cut widget, no scroll bar; prints the tightest rest (fit_rest). Geometry under xvfb."""
import tkinter.font as tkfont
from unittest.mock import patch

from fit_rest import Tracker, settings_keys
from fit_themes import ready as themes_ready
from settings_fit_base import ROOMS, PageFitTest, all_langs, tab_column_shift

LONGEST_STATE = {'mode': 'auto', 'active': True, 'reason': 'auto: removable sdb'}


class TestDBFitFull(PageFitTest):
    TRACK = Tracker('Settings > Database (SD card)')

    @classmethod
    def tearDownClass(cls):
        cls.TRACK.report()
        super().tearDownClass()

    def prepare(self, page):
        text = next(t for t, v in page._choice['backend'].items() if v == 'mysql')
        page._vars['backend'].set(text)
        for key in ('host', 'name', 'user'):
            page._vars[key].set('')
        for key in ('time', 'keep_daily', 'keep_weekly', 'conn_hist_keep_days', 'peer_params_max'):
            page._vars[key].set('x' * 30)
        page._sd_vars['stat_flush_s'].set('x' * 30)
        import os
        page._vars['backup_dir'].set(os.path.abspath('data'))   # R83: the folder rule's line (dir_err_inside)
        page.save_config()
        page._show_sd_state(LONGEST_STATE)

    def test_every_tab_fits_all_languages_themes(self):
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes import guiCL_fit
        from gui.settings.guiDBSettings import DBSettings
        from tkinter import ttk
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        keys = settings_keys()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in themes_ready(style):
                style.theme_use(theme)
                for lang in all_langs():
                    with patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for width, height in ROOMS:
                            width -= tab_column_shift(lang, keys)
                            top, page = self.build(DBSettings, width, height)
                            self.prepare(page)
                            for _ in range(2):
                                top.update()
                            for path in guiCL_fit.each_tab(top):
                                where = (theme, lang, width, path)
                                rows += [where + (r,) for r in guiCL_fit.overflow(top)]
                                rows += [where + (('scroll',) + r[1:],) for r in guiCL_fit.form_scrolls(top)
                                         if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                                self.TRACK.add(where, top)
                            top.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])
