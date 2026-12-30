"""
N131 M5 (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md): every text of the GUI modules in all 11 languages
(filled, placeholders kept, translated - not a copy of the German text), and the module hint fits in every language
for every module, and the window 'Modules …' (profiles, ticks) fits 1280x720 and 1536x810 - every ttk theme, normal
and 10 % wider fonts (KOORDINATION PRIO 97, R68). The first start step 'view' is measured with every wizard page in
test_wizard_fit_<theme>. Texts added later (M4: the alarm bar sign) are checked here too: the test walks the table.
"""
import unittest
from unittest import mock

from cfg.string_tab_modules import STR_TABLE_MODULES
from gui import gui_modules as gm

SCALES = (1.0, 1.1)

# the same word in several languages on purpose (cognates and names)
SAME_OK = {'mod_term', 'prof_term', 'mod_bbs'}


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class TestTexts(unittest.TestCase):
    def test_every_text_in_eleven_languages(self):
        self.assertGreater(len(STR_TABLE_MODULES), 50)
        for key, row in STR_TABLE_MODULES.items():
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))

    def test_placeholders_kept(self):
        for key, row in STR_TABLE_MODULES.items():
            for lang, text in enumerate(row):
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(text.count('{}'), row[0].count('{}'))

    def test_translated_not_copied(self):
        for key, row in STR_TABLE_MODULES.items():
            if key in SAME_OK or len(row[0]) <= 6:
                continue
            with self.subTest(key=key):
                self.assertEqual([lang for lang, text in enumerate(row) if lang and text == row[0]], [])

    def test_every_module_and_profile_named(self):
        for mid in gm.MODULE_IDS:
            self.assertIn('mod_' + mid, STR_TABLE_MODULES)
        for pid in gm.PROFILE_ORDER:
            self.assertIn(f'prof_{pid}', STR_TABLE_MODULES)
            self.assertIn(f'prof_{pid}_help', STR_TABLE_MODULES)


class TestHintFits(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.geometry('200x100+0+0')       # shown: a hint is transient to it and must be mapped to be measured

    def test_hint_fits_every_module_and_language(self):
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts
        from gui.guiMain import module_hint
        from tkinter import ttk
        hidden = [mid for mid in gm.MODULE_IDS if mid not in gm.MANDATORY]
        style = ttk.Style(self.root)
        for factor in SCALES:
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for theme, lang in [(t, lang) for t in __import__('fit_themes').ready(style) for lang in range(11)]:
                style.theme_use(theme)
                with mock.patch.object(module_hint.POPT_CFG, 'get_guiCFG_language', lambda lang=lang: lang):
                    for mid in hidden:
                        hint = module_hint.ModuleHint(self.root, mid)
                        hint.update()
                        self.assertTrue(hint.winfo_ismapped())
                        with self.subTest(theme=theme, factor=factor, lang=lang, module=mid):
                            self.assertEqual(overflow(hint), [])
                            row = hint.btn_show.master
                            self.assertLessEqual(hint.btn_show.winfo_reqwidth() + hint.btn_close.winfo_reqwidth(),
                                                 row.winfo_width())
                            self.assertLessEqual(hint.winfo_width(), 600)      # sizes to its content: not wide
                            self.assertLessEqual(hint.winfo_height(), 400)
                        hint.destroy()


class TestLongTick(unittest.TestCase):
    """ KOORDINATION>GUI-305: a module name wider than its column breaks into two lines (ttk.Checkbutton has no
        wraplength); one that fits stays as it is """
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)

    def _box(self, text, room):
        from tkinter import ttk
        from gui.wizard.modules_app import _fit_tick
        box = ttk.Checkbutton(self.root, text=text)
        _fit_tick(box, room)
        return box.cget('text')

    def test_breaks_at_the_slash(self):
        self.assertEqual(self._box('Planificador / automatización', 60), 'Planificador /\nautomatización')

    def test_breaks_at_a_space(self):
        self.assertEqual(self._box('Gestión remota PRP', 40), 'Gestión\nremota PRP')

    def test_fits_stays(self):
        self.assertEqual(self._box('Planificador / automatización', 2000), 'Planificador / automatización')


class TestWindowFits(unittest.TestCase):
    """ 'Modules …' with every profile tile and tick, both screen sizes, every theme, every language, x1.0 / x1.1 """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()

    def test_window_fits_every_theme(self):
        from tkinter import ttk
        from gui.gui_classes.guiCL_fit import overflow, scale_fonts, scroll_report
        from gui.wizard.modules_app import WIN_H, WIN_W, ModulesWindow
        style = ttk.Style(self.root)
        themes = list(__import__('fit_themes').ready(style))
        if not __import__('fit_themes').win_limited():     # the Windows fit runs 'default' only
            self.assertIn('classic', themes)
        for factor in SCALES:
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for theme in themes:
                style.theme_use(theme)
                for lang in range(11):
                    win = ModulesWindow(self.root, lang, gm.make_cfg(gm.PROFILES['all']), lambda _v: None)
                    try:
                        for width, height in ((1280, 720), (1536, 810)):
                            room_h = min(WIN_H, height - 60)
                            win.win.geometry(f'{min(WIN_W, width - 40)}x{room_h}')
                            win.win.update()
                            with self.subTest(theme=theme, factor=factor, lang=lang, screen=(width, height)):
                                self.assertEqual(scroll_report(win.win), [])
                                self.assertEqual(overflow(win.win), [])
                                self.assertLessEqual(win.win.winfo_reqheight(), room_h + 4)
                                self.assertLessEqual(win.win.winfo_reqwidth(), width - 40 + 4)
                    finally:
                        win.close()


if __name__ == '__main__':
    unittest.main()
