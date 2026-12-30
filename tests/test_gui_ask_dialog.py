import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>GUI-2-40 (user 23.12., screenshot Routing > Configuration > own PoPT stations > 'Alias...'): Tk's
standard input box looked foreign (white field and grey buttons in a dark theme, the text cut off). gui/ now asks
through gui/gui_classes/guiCL_ask.py, a dialog of ttk widgets in the active theme.

* lint: no module in gui/ uses tkinter's simple dialog module any more;
* answers as before: the typed string (not stripped), an int, None for Cancel / Escape / closing;
* a wrong input keeps the dialog open with the reason in the GUI language (integer, range, maxlen);
* every theme and all eleven languages: the prompt wraps, nothing is cut, the dialog stays small;
* the real blocking call (ask_string / ask_integer) returns what OK took.
Counter-checks: a value out of range or too long is never returned; Cancel after a wrong input gives None.
"""
import os
import re
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from cfg.constant import LANG_IND
from fnc.str_fnc import get_strTab
from gui.gui_classes import guiCL_ask as ask
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANG = 'gui.gui_classes.guiCL_ask.POPT_CFG.get_guiCFG_language'
KEYS = ('dlg_ask_int', 'dlg_ask_range', 'dlg_ask_min', 'dlg_ask_max', 'dlg_ask_maxlen')


class TestLint(unittest.TestCase):
    def test_no_simple_dialog_in_gui(self):
        word = re.compile(r'\bsimple' + r'dialog\b')
        found = []
        for base, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in files:
                if name.endswith('.py'):
                    path = os.path.join(base, name)
                    with open(path, encoding='utf-8') as f:
                        for number, line in enumerate(f, 1):
                            if word.search(line):
                                found.append(f'{os.path.relpath(path, ROOT)}:{number}')
        self.assertEqual(found, [])


class TestModel(unittest.TestCase):
    def test_integer(self):
        self.assertEqual(ask.check_integer(' 42 ', 10, 255), (42, ('', {})))
        self.assertEqual(ask.check_integer('x', 10, 255), (None, ('dlg_ask_int', {})))
        self.assertEqual(ask.check_integer('', None, None)[0], None)
        self.assertEqual(ask.check_integer('9', 10, 255), (None, ('dlg_ask_range', dict(low=10, high=255))))
        self.assertEqual(ask.check_integer('256', 10, 255)[0], None)                     # counter-check
        self.assertEqual(ask.check_integer('-1', 0, None), (None, ('dlg_ask_min', dict(low=0))))
        self.assertEqual(ask.check_integer('7', None, 5), (None, ('dlg_ask_max', dict(high=5))))
        self.assertEqual(ask.check_integer('-3'), (-3, ('', {})))

    def test_string(self):
        self.assertEqual(ask.check_string(' a b '), (' a b ', ('', {})))           # as typed, like askstring
        self.assertEqual(ask.check_string('abcdef', 5), (None, ('dlg_ask_maxlen', dict(n=5))))
        self.assertEqual(ask.check_string('abcde', 5)[0], 'abcde')

    def test_texts_in_eleven_languages(self):
        for key in KEYS + ('OK', 'cancel'):
            texts = [get_strTab(key, lang) for lang in range(len(LANG_IND))]
            want = sorted(re.findall(r'{(\w*)}', texts[0]))
            for lang, text in enumerate(texts):
                self.assertTrue(text.strip(), (key, lang))
                self.assertEqual(sorted(re.findall(r'{(\w*)}', text)), want, (key, lang))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.geometry('600x400+0+0')
        self.parent = ttk.Frame(self.root)
        self.parent.pack(fill='both', expand=True)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def dialog(self, kind='string', lang=0, **kw):
        with mock.patch(LANG, return_value=lang):
            dlg = ask.AskDialog(self.parent, 'Alias', 'MD1ABC: Alias?', kind, **kw)
        return dlg

    def test_ok_returns_as_typed(self):
        dlg = self.dialog(initialvalue='abc')
        self.assertEqual(dlg.var.get(), 'abc')
        dlg.var.set(' MD1X ')
        dlg._ok()
        self.assertEqual(dlg.result, ' MD1X ')
        self.assertFalse(dlg.winfo_exists())

    def test_cancel_and_escape_give_none(self):
        dlg = self.dialog(initialvalue='abc')
        dlg._cancel()
        self.assertIsNone(dlg.result)
        dlg = self.dialog(initialvalue='abc')
        dlg.deiconify()
        dlg.update()
        dlg.entry.focus_force()
        dlg.entry.event_generate('<Escape>')
        self.root.update()
        self.assertFalse(dlg.winfo_exists())
        self.assertIsNone(dlg.result)

    def test_wrong_integer_keeps_dialog_open(self):
        dlg = self.dialog('integer', lang=1, minvalue=10, maxvalue=255)
        dlg.var.set('300')
        with mock.patch(LANG, return_value=1):
            dlg._ok()
        self.assertTrue(dlg.winfo_exists())
        self.assertIsNone(dlg.result)                                                   # counter-check
        self.assertEqual(dlg.error.cget('text'), 'Allowed: 10 to 255.')
        dlg.var.set('40')
        dlg._ok()
        self.assertEqual(dlg.result, 40)

    def test_maxlen_and_cancel_after_wrong_input(self):
        dlg = self.dialog(maxlen=6)
        dlg.var.set('TOOLONG1')
        with mock.patch(LANG, return_value=0):
            dlg._ok()
        self.assertEqual(dlg.error.cget('text'), 'Höchstens 6 Zeichen.')
        dlg._cancel()
        self.assertIsNone(dlg.result)

    def test_show_hides_the_input(self):
        dlg = self.dialog(show='*')
        self.assertEqual(str(dlg.entry.cget('show')), '*')

    def test_blocking_call_returns_the_answer(self):
        def answer(text):
            for widget in self.root.winfo_children():
                if isinstance(widget, ask.AskDialog):
                    widget.var.set(text)
                    widget.ok_btn.invoke()
        self.root.after(200, answer, '25')
        with mock.patch(LANG, return_value=0):
            self.assertEqual(ask.ask_integer('Q', 'Quality?', parent=self.parent, minvalue=10, maxvalue=255), 25)
        self.root.after(200, answer, 'pals')
        with mock.patch(LANG, return_value=0):
            self.assertEqual(ask.ask_string('L', 'Name?', parent=self.parent), 'pals')

    def test_theme_background(self):
        dlg = self.dialog()
        want = ttk.Style(self.root).lookup('TFrame', 'background')
        if want:
            self.assertEqual(self.root.winfo_rgb(dlg.cget('background')), self.root.winfo_rgb(want))

    def test_fits_in_every_theme_and_language(self):
        """the longest prompts of the callers wrap; nothing is cut; the dialog stays below 460 x 300 px"""
        prompts = ['rt_ask_local_alias', 'rt_ask_quality', 'sec_confirm_protected', 'notify_token_prompt',
                   'bbs_p_ask_call', 'stx_name_prompt', 'aprs_wx_keep_days', 'new_level_name']
        bad = []
        sizes = {n: tkfont.nametofont(n).cget('size') for n in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont')}
        try:
            for scale in (1.0, 1.1):
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=int(round(size * scale)))
                for theme in ttk.Style(self.root).theme_names():
                    ttk.Style(self.root).theme_use(theme)
                    for lang in range(len(LANG_IND)):
                        for key in prompts:
                            text = get_strTab(key, lang)
                            text = text.replace('{call}', 'MD1ABC').replace('{}', '192.0.2.5')
                            with mock.patch(LANG, return_value=lang):
                                dlg = ask.AskDialog(self.parent, 'Alias', text, 'integer', minvalue=10, maxvalue=255)
                                dlg.var.set('x')
                                dlg._ok()                       # the error line is shown too
                            dlg.deiconify()
                            dlg.update()
                            w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                            cut = [b for b in (dlg.ok_btn, dlg.cancel_btn, dlg.prompt, dlg.error)
                                   if b.winfo_width() < b.winfo_reqwidth() or b.winfo_height() < b.winfo_reqheight()]
                            if w > 460 or h > 300 or cut:
                                bad.append((theme, scale, lang, key, w, h, [str(b) for b in cut]))
                            dlg.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
