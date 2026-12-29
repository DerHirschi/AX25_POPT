"""GUI-64: tk.Tk/tk.Toplevel carry the background of the ttk theme (no light borders under awdark).

Needs a display: run headless with xvfb-run -a (skipped without DISPLAY). awdark only where the awthemes are
installed in data/ (as on the user's system)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
import tkinter as tk
from tkinter import ttk

from cfg.constant import STYLES_AWTHEMES_PATH
from gui.guiToplevelBase import apply_theme_background, theme_bg, theme_mismatches, theme_mpl_toolbar
from tests.display_ok import display_ok


def _themes(root) -> list:
    style = ttk.Style(root)
    names = [t for t in ('default', 'clam', 'alt') if t in style.theme_names()]
    if os.path.isdir(STYLES_AWTHEMES_PATH):
        try:
            root.tk.call('lappend', 'auto_path', STYLES_AWTHEMES_PATH)
            root.tk.call('package', 'require', 'awthemes')
            root.tk.call('package', 'require', 'awdark')
            names.append('awdark')
        except tk.TclError:
            pass
    return names


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestThemeBackground(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_new_windows_take_the_theme_background(self):
        for name in _themes(self.root):
            with self.subTest(theme=name):
                ttk.Style(self.root).theme_use(name)
                bg = apply_theme_background(self.root)
                self.assertEqual(bg, theme_bg(self.root))
                top = tk.Toplevel(self.root)
                ttk.Frame(top).pack(fill=tk.BOTH, expand=True, pady=4)
                self.assertEqual(theme_mismatches(top), [])
                self.assertEqual(theme_mismatches(self.root), [])
                top.destroy()

    def test_tcl_obj_distances_old_tk(self):
        """ GUI-80: Debian 12 / Pi OS Tk returns a Tcl_Obj for highlightthickness; int() of it is a TypeError """
        from unittest import mock
        from gui.guiToplevelBase import option_pixels

        class TclObj:                                   # like _tkinter.Tcl_Obj: str() works, int() does not
            def __init__(self, text):
                self.text = text

            def __str__(self):
                return self.text

        canvas = tk.Canvas(self.root)
        for raw, want in (('2', 2), ('0', 0), ('', 0), ('1p', canvas.winfo_pixels('1p'))):
            with mock.patch.object(canvas, 'cget', side_effect=lambda o, r=raw: TclObj(r)):
                self.assertEqual(option_pixels(canvas, 'highlightthickness'), want, raw)
        self.assertEqual(option_pixels(canvas, 'no_such_option'), 0)
        top = tk.Toplevel(self.root)
        tk.Canvas(top, highlightthickness=2).pack()
        with mock.patch.object(tk.Misc, 'cget', lambda w, o: TclObj(str(w.tk.call(w._w, 'cget', '-' + o)))):
            theme_mismatches(top)                       # must not raise TypeError
        top.destroy()

    def test_a_plain_tk_frame_in_a_dark_theme_is_reported(self):
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#33393b')     # a dark theme without awthemes
        apply_theme_background(self.root)
        top = tk.Toplevel(self.root)
        tk.Frame(top, background='#d9d9d9').pack()
        tk.Canvas(top, highlightthickness=2, highlightbackground='white').pack()
        found = theme_mismatches(top)
        self.assertEqual(len(found), 2, found)
        self.assertTrue(found[0].startswith('Frame '))
        top.destroy()

    def test_matplotlib_toolbar(self):
        try:
            from gui import FigureCanvasTkAgg, NavigationToolbar2Tk
            from matplotlib.figure import Figure
        except ImportError:
            self.skipTest('matplotlib not available')
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#33393b')
        ttk.Style(self.root).configure('TLabel', foreground='#ffffff')
        apply_theme_background(self.root)
        top = tk.Toplevel(self.root)
        canvas = FigureCanvasTkAgg(Figure(figsize=(2, 1)), master=top)
        bar = NavigationToolbar2Tk(canvas, top, pack_toolbar=False)
        bar.pack()
        self.assertNotEqual(theme_mismatches(top), [])          # matplotlib's own colours
        theme_mpl_toolbar(bar)
        self.assertEqual(theme_mismatches(top), [])
        top.destroy()

    def test_scrolled_text_gets_a_ttk_scroll_bar(self):
        from tkinter.scrolledtext import ScrolledText
        from gui.guiToplevelBase import theme_scrolled_text
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#33393b')
        apply_theme_background(self.root)
        top = tk.Toplevel(self.root)
        text = ScrolledText(top)
        text.pack()
        theme_scrolled_text(text)
        classes = sorted(c.winfo_class() for c in text.frame.winfo_children())
        self.assertEqual(classes, ['TScrollbar', 'Text'])
        self.assertEqual(theme_mismatches(top), [])
        text.insert('end', 'x\n' * 200)
        text.yview_moveto(1.0)                  # the new bar still scrolls the text
        top.update()
        self.assertGreater(text.vbar.get()[0], 0.5)
        top.destroy()

    def test_tk_bar_of_an_older_window(self):
        from gui.guiToplevelBase import theme_tk_widgets
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#33393b')
        apply_theme_background(self.root)
        top = tk.Toplevel(self.root)
        bar = tk.Frame(top)
        bar.pack()
        tk.Button(bar, text='Refresh').pack()
        tk.Checkbutton(bar, text='Hops').pack()
        tk.OptionMenu(bar, tk.StringVar(bar, 'a'), 'a', 'b').pack()
        canvas = tk.Canvas(bar, background='white', highlightthickness=0)
        canvas.pack()
        theme_tk_widgets(bar)
        self.assertEqual(theme_mismatches(top), [])
        for child in bar.winfo_children():
            if child is not canvas:
                self.assertEqual(top.winfo_rgb(child.cget('background')), top.winfo_rgb('#33393b'))
        self.assertEqual(canvas.cget('background'), 'white')       # drawing areas keep their colours

    def test_coloured_tk_widgets_keep_their_colours(self):
        from gui.guiToplevelBase import theme_tk_widgets
        ttk.Style(self.root).theme_use('clam')
        ttk.Style(self.root).configure('TFrame', background='#33393b')
        ttk.Style(self.root).configure('TLabel', foreground='#eeeeee')
        apply_theme_background(self.root)
        top = tk.Toplevel(self.root)
        bar = tk.Frame(top)
        bar.pack()
        plain = tk.Label(bar, text='plain')
        status = tk.Label(bar, text='DOWN', background='red', foreground='white')
        red_text = tk.Label(bar, text='warn', foreground='red')
        cyan = tk.Frame(bar, background='#0ed8c3')
        for w in (plain, status, red_text, cyan):
            w.pack()
        theme_tk_widgets(bar)
        rgb = top.winfo_rgb
        self.assertEqual(rgb(plain.cget('background')), rgb('#33393b'))
        self.assertEqual(rgb(plain.cget('foreground')), rgb('#eeeeee'))
        self.assertEqual((status.cget('background'), status.cget('foreground')), ('red', 'white'))
        self.assertEqual(rgb(red_text.cget('background')), rgb('#33393b'))     # default background: themed
        self.assertEqual(red_text.cget('foreground'), 'red')                   # chosen text colour stays
        self.assertEqual(cyan.cget('background'), '#0ed8c3')
        top.destroy()
        top.destroy()


if __name__ == '__main__':
    unittest.main()
