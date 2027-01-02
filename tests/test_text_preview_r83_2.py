import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83-2 D6 (user 02.01., KOORDINATION>CORE-377/378): the text preview - a reusable window (gui/text_preview) that
shows a text as it would go out: the text variables with fixed example values (every variable of cli/StringVARS,
no real data, calls MD<n>XXX), ANSI in colour with the QSO window's decoder when the text's switch 'ANSI' is on,
literally when off, 'as a station without ANSI' through the send filter, lines wider than 80 columns named.
Settings > Station: a button 'Preview' beside the switch 'ANSI' of each normal text and of the shown variant text;
the variants tab's own preview uses the same text part. Fit: the window in 11 languages x 6 themes, 100 % and
+10 % fonts: its foot never wider than the 80 columns of the text, the window within 1280x720 (the station page
rows: test_gui_station_ansi_r83_2). Geometry under xvfb."""
import re
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from fit_themes import THEMES, ready
from settings_fit_base import all_langs
from tests.test_gui_pipe_u7 import _TkCase

RED = '\x1b[31mRot\x1b[0m normal'
ART = '  /\\_/\\  \\033[ bleibt\n ( o.o ) \\e[1m\n'


class TestExampleValues(unittest.TestCase):
    def test_every_variable_of_stringvars(self):
        from cli.StringVARS import STRING_VARS
        from gui.settings import station_text_model as M
        text = ' '.join(STRING_VARS)
        out = M.example_text(text, 'MD1AAA', 4, 200)
        self.assertNotIn('$', out, out)
        self.assertIn('MD1AAA', out)
        self.assertIn(' 4 ', out)
        self.assertIn(' 200 ', out)
        self.assertEqual(set(M.EXAMPLE_VARS) | {'$ownCall', '$parmMaxFrame', '$parmPacLen'}, set(STRING_VARS))

    def test_no_real_calls(self):
        from gui.settings import station_text_model as M
        for value in M.EXAMPLE_VARS.values():
            for word in re.findall(r'[A-Z0-9]{3,}(?:-\d+)?', str(value)):
                if re.search(r'\d', word) and re.search(r'[A-Z]', word):
                    self.assertRegex(word, r'^MD\dX+$', value)

    def test_defaults_and_unknown(self):
        from gui.settings import station_text_model as M
        self.assertEqual(M.example_text('$ownCall $parmMaxFrame $parmPacLen $nix'), 'MD1XXX 3 128 $nix')

    def test_notation_only_with_ansi(self):
        from gui.settings import station_text_model as M
        self.assertEqual(M.example_text(ART), ART)
        self.assertEqual(M.example_text('\\033[31m$destCall'), '\\033[31mMD2XXX')
        self.assertEqual(M.example_text('\\033[31m$destCall', ansi=True), '\x1b[31mMD2XXX')


class TestPure(unittest.TestCase):
    def test_segments(self):
        from gui import text_preview as P
        segs = P.segments(RED, True)
        self.assertEqual(''.join(s for s, _st in segs), 'Rot normal')
        self.assertIsNotNone(segs[0][1])
        self.assertIsNone(segs[-1][1])
        self.assertEqual(P.segments(RED, False), [(RED.replace('\x1b', P.ESC_SIGN), None)])

    def test_filtered_as_the_send_filter(self):
        from fnc.ansi_strip import strip_ansi_bytes
        from gui import text_preview as P
        self.assertEqual(P.filtered(RED), 'Rot normal')
        self.assertEqual(P.filtered(RED).encode(), strip_ansi_bytes(RED.encode()))
        self.assertEqual(P.filtered('Grüße'), 'Grüße')

    def test_wide_lines(self):
        from gui import text_preview as P
        self.assertEqual(P.wide_lines('x' * 80 + '\n' + 'y' * 81 + '\r' + '\x1b[1m' + 'z' * 80), 1)
        self.assertEqual(P.wide_lines(''), 0)


class TestWindow(_TkCase):
    def test_ansi_colours_like_the_qso_window(self):
        from gui import text_preview as P
        win = P.open_text_preview(self.root, RED, ansi=True, title='T')
        self.assertEqual(win.view.shown(), 'Rot normal')
        tags = [t for t in win.view.text.tag_names('1.0') if t.startswith(P.BASE_TAG)]
        self.assertTrue(tags)
        self.assertNotEqual(win.view.text.tag_cget(tags[0], 'foreground'), P.DEF_STAT_QSO_TX_COL)
        self.assertEqual(str(win.view.text.cget('state')), 'disabled')
        self.assertEqual(win.title(), 'T')

    def test_literal_when_off(self):
        from gui import text_preview as P
        win = P.open_text_preview(self.root, ART, ansi=False)
        self.assertEqual(win.view.shown(), ART)
        self.assertIn('disabled', win._plain.state())

    def test_plain_switch_filters(self):
        from gui import text_preview as P
        win = P.open_text_preview(self.root, RED, ansi=True)
        win._plain.invoke()
        self.assertEqual(win.view.shown(), 'Rot normal')
        self.assertFalse([t for t in win.view.text.tag_names('1.0') if t.startswith(P.BASE_TAG + '|')])

    def test_variables_and_wide_note(self):
        from gui import text_preview as P
        win = P.open_text_preview(self.root, '$x ' + 'w' * 90, variables=lambda t: t.replace('$x', 'V'))
        self.assertTrue(win.view.shown().startswith('V w'))
        self.assertIn('80', win._wide.cget('text'))

    def test_one_window_per_owner(self):
        from gui import text_preview as P
        one = P.open_text_preview(self.root, 'a')
        two = P.open_text_preview(self.root, 'b')
        self.assertIs(one, two)
        self.assertEqual(two.view.shown(), 'b')
        two.close()
        self.assertIsNot(P.open_text_preview(self.root, 'c'), one)


class TestStationPage(_TkCase):
    def tab(self, **stored):
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.root.style_name = 'default'
        return StatSetTab(dict({'stat_parm_Call': 'MD1AAA', 'stat_parm_cli': 'NODE', 'stat_parm_MaxFrame': 5,
                                'stat_parm_PacLen': 180}, **stored), nb, self.root)

    def test_button_beside_each_switch(self):
        from fnc.str_fnc import get_strTab
        from gui.settings.guiStationSettings import NORMAL_TEXT_KINDS
        tab = self.tab()
        for kind in NORMAL_TEXT_KINDS:
            button = getattr(tab, f'_preview_btn_{kind}')
            self.assertEqual(button.cget('text'), get_strTab('stx_preview_btn', 0))
            self.assertIs(button.master, getattr(tab, f'_ansi_check_{kind}').master)

    def test_open_as_it_goes_out(self):
        tab = self.tab()
        tab._c_text_ent.delete('1.0', 'end')
        tab._c_text_ent.insert('1.0', '\\033[31m$ownCall\\033[0m $parmMaxFrame $parmPacLen $destCall')
        win = tab.open_preview('ctx')                      # switch off: literal
        self.assertEqual(win.view.shown(), '\\033[31mMD1AAA\\033[0m 5 180 MD2XXX')
        tab._ansi_text_vars['ctx'].set(True)
        win = tab.open_preview('ctx')
        self.assertEqual(win.view.shown(), 'MD1AAA 5 180 MD2XXX')
        self.assertIn('MD1AAA', win.title())

    def test_each_kind(self):
        from gui.settings.guiStationSettings import NORMAL_TEXT_KINDS
        tab = self.tab()
        for kind in NORMAL_TEXT_KINDS:
            widget = {'ctx': tab._c_text_ent, 'btx': tab._bye_text_ent, 'itx': tab._info_text_ent,
                      'litx': tab._long_info_text_ent, 'atx': tab._akt_info_text_ent,
                      'utx': tab._unknown_text_ent}[kind]
            widget.delete('1.0', 'end')
            widget.insert('1.0', f'{kind} $ver')
            self.assertTrue(tab.open_preview(kind).view.shown().startswith(f'{kind} 2.'), kind)

    def test_variant_text(self):
        tab = self.tab()
        vt = tab.text_variant_tab
        vt.form['variants'].append({'name': 'nacht', 'texts': {'ctx': '\\e[1m$ownCall'}, 'ansi': set()})
        vt._cur_variant, vt._cur_kind = 'nacht', 'ctx'
        vt._load_editor()
        self.assertEqual(vt.open_preview().view.shown(), '\\e[1mMD1AAA')
        vt._ansi_var.set(True)
        win = vt.open_preview()
        self.assertEqual(win.view.shown(), 'MD1AAA')
        self.assertIn('nacht', win.title())

    def test_preview_tab_uses_the_same_part(self):
        from gui.text_preview import TextView
        vt = self.tab().text_variant_tab
        self.assertIsInstance(vt._prev_view, TextView)
        self.assertIs(vt._prev_text, vt._prev_view.text)


class TestWindowFits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def rests(self):
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        from gui import text_preview as P
        out = []
        for lang in all_langs():
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                for ansi in (True, False):
                    win = P.TextPreviewWindow(self.root, tr=lambda k, lang=lang: get_strTab(k, lang))
                    win.show('x' * 100, ansi=ansi, title='MD1AAA')
                    win.update_idletasks()
                    text_w = win.view.text.winfo_reqwidth()
                    foot = win._plain.master
                    out.append((text_w - foot.winfo_reqwidth(), lang, 'foot'))
                    out.append((720 - win.winfo_reqheight(), lang, 'height'))
                    out.append((1280 - win.winfo_reqwidth(), lang, 'width'))
                    win.destroy()
        return out

    def test_fits_all(self):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows = []
        try:
            themes = ready(style)
            self.assertEqual(themes, THEMES)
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
        sys.stderr.write(f'\nText preview window, tightest rest (px): {tight[0]} {tight[1:]}\n')
        self.assertEqual([r for r in rows if r[0] < 0], [])


if __name__ == '__main__':
    unittest.main()
