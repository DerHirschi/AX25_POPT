import cli  # noqa: F401  (import order: avoids circular imports)
"""Settings > General, full fit (KOORDINATION>GUI-2-145/146, user 29.12.): every inner tab - with the new one
"Speech output" (PRIO 193, voices loaded, an error line shown) - in all 11 languages x every theme, +10 % fonts, in the
room of the settings window at 1280x720 and 1536x810 (narrowed by the wider navigation column of a language). No
cut widget, no scroll bar. Before only one language (test_gui_general_settings_fit). Geometry under xvfb."""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from test_cfg_general_settings import TabTest
from fit_themes import each_theme  # noqa: E402
from settings_fit_base import ROOMS, all_langs, tab_column_shift
from fit_rest import Tracker, settings_keys

INFO = {'program': 'espeak-ng',
        'voices': [{'id': 'en-gb', 'name': 'English (Great Britain)', 'lang': 'en-gb'},
                   {'id': 'de', 'name': 'German', 'lang': 'de'}, {'id': 'pt-br', 'name': 'Portuguese (Brazil)',
                                                                  'lang': 'pt-br'}],
        'variants': [{'id': 'Alex', 'name': 'Alex'}, {'id': 'm3', 'name': 'm3'}],
        'voice': 'en-gb', 'variant': 'm3', 'rate': 120, 'rate_range': [50, 200]}


@each_theme
class TestGeneralFitsAllLanguages(TabTest):
    TRACK = Tracker('Settings > General (PRIO 193 speech output)')

    def build(self, lang, width, height):
        from gui.settings.guiGeneralSettings import GeneralSettings
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        notebook = ttk.Notebook(top)
        notebook.pack(fill='both', expand=True)
        with mock.patch.object(self.cfg, 'get_guiCFG_language', return_value=lang):
            tab = GeneralSettings(notebook, self.tab._root_win)
        notebook.add(tab, text='x')
        speech = tab._speech
        speech._got(True, '', INFO)
        # the longer status line: an error, or (remote GUI, PRIO 193 follow-up) 'the test plays at the core'
        speech._status.configure(text=max(tab._get('vc_failed').format(err='unknown voice'), tab._get('vc_test_core'),
                                          key=len))
        tab.errors = [('sprech_rate', 'cfg_err_number', (tab._get('vc_rate'), 50, 200))]
        tab.show_errors()
        for _ in range(3):
            top.update()
        return top, tab

    def test_every_inner_tab_fits_all_languages(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        keys = settings_keys()
        rows = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for lang in all_langs():
                for width, height in ROOMS:
                    width -= tab_column_shift(lang, keys)
                    top, tab = self.build(lang, width, height)
                    self.assertFalse(hasattr(tab, '_scroll'))
                    for path in guiCL_fit.each_tab(top):
                        rows += [(lang, width, path, row) for row in guiCL_fit.overflow(top)]
                        self.TRACK.add((ttk.Style(self.root).theme_use(), lang, width, path), top)
                    # guiCL_fit does not see cut notebook tabs: the inner tab row must fit its notebook (the sixth
                    # tab made it 63 px too wide in RU before its short title)
                    nb = tab._inner_nb
                    if nb.winfo_reqwidth() > nb.winfo_width():
                        rows.append((lang, width, 'inner tab row', nb.winfo_reqwidth() - nb.winfo_width()))
                        rows += [(lang, width, path, r) for r in guiCL_fit.form_scrolls(top)
                                 if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                    top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])

    @classmethod
    def tearDownClass(cls):
        cls.TRACK.report()
        super().tearDownClass()

if __name__ == '__main__':
    unittest.main()
