"""VOLLLAUF R83a (KOORDINATION>GUI-2-184, vps): the System-Web choice 'from the network' (web.sys.net, W3-2) took
len() + 2 of its longest text as combobox width - every letter counted as a '0', in ES/FR/PT at +10 % the
System-Web tab was 7-21 px wider than 1280x720 (test_gui_web_settings_fit). Now the width comes from the measured
text (guiWebSettings.choice_width); the longest text still shows in full in every language and theme, also +10 %."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk


class TestChoiceWidth(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_longest_text_shows_and_no_letter_counting(self):
        from gui.gui_classes import guiCL_fit
        from gui.settings import web_model as wm
        from gui.settings.guiWebSettings import choice_width
        field = [f for f in wm.fields('sys') if f['key'] == 'net'][0]
        font = tkfont.Font(root=self.root, name='TkTextFont', exists=True)
        size = font.cget('size')
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        try:
            for theme in __import__('fit_themes').ready(style):
                style.theme_use(theme)
                for factor in (1.0, 1.1):
                    font.configure(size=size)
                    guiCL_fit.scale_fonts(self.root, factor)
                    for lang in range(11):
                        texts = [n for _v, n in wm.choice_names(field, lang)]
                        box = ttk.Combobox(self.root, values=texts, width=choice_width(self.root, texts))
                        longest = max(font.measure(t) for t in texts)
                        # the text and the arrow (about 14-18 px) of the theme
                        self.assertGreaterEqual(box.winfo_reqwidth(), longest + 14, (theme, factor, lang))
                        box.destroy()
        finally:
            style.theme_use(theme0)
            font.configure(size=size)


if __name__ == '__main__':
    unittest.main()
