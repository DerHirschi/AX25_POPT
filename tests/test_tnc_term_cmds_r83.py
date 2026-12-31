import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>DIREWOLF-73 (R83, user find): TNC terminal - the user typed h, help, o MD8SAW ... on channel 0
without ESC and got only '* NO SOURCE CALLSIGN *'.
* The command list of the dialog 'Commands ...' is spec Tab. 5 (doc/specs/tnc_emu_spec.txt), read from there: one
  source (gui/tnc_term/tf_commands.COMMANDS), every command with its effect in all 11 languages.
* Text on channel 0 answered with NO SOURCE CALLSIGN gets the window's own hint (once per line; TF stays TF); a
  command, or text once MYCALL is set, gets none.
* The ESC state is visible: amber 'ESC ▸' and an amber frame round the input line while on; the ESC hint stays.
* Dialog and window fit: 11 languages x 6 themes, 100 % and +10 % fonts, 1280x720 and 1536x810 (a desktop bar and
  the title bar off) - nothing cut, no scroll bar, no column cut. The tightest rest goes to the log. xvfb.
"""
import gc
import os
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from fnc.str_fnc import get_strTab
from gui.tnc_term import tf_commands as tc
from tests.display_ok import display_ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(ROOT, 'doc', 'specs', 'tnc_emu_spec.txt')
SCREENS = ((1280, 720), (1536, 810))
BAR = 60
# Tab. 5 writes some ranges in words (German) - the dialog writes them language-neutral
# (the column runs into the next one there: the field starts with it)
WORDS = {'C': ('Ziel [Digis]', 'Call [Digi …]'), 'K': ('0|1|2, Datum, Zeit', '0|1|2'),
         'M': ('N|I U S C [+|- Calls]', 'N|IUSC [+|- Call …]'), 'S': ('0…channels', '0…n'),
         'Y': ('0…channels', '0…n')}
HINT = 't2e_term_hint_no_call'


def tab5() -> list:
    """ [(command, range)] of spec Tab. 5, in its order ('@x' = any other extended command: no command) """
    with open(SPEC, encoding='utf-8') as f:
        text = f.read()
    part = text[text.index('\n  Tab. 5\n'):]
    part = part[part.index('────'):]
    part = part[part.index('\n') + 1:part.index('\n\n')]
    out = []
    for line in part.split('\n'):
        if not line.startswith('  ') or line.startswith('   '):
            continue                    # continuation lines of the effect column
        cmd, rest = line.strip().split(None, 1)
        if cmd == '@x':
            continue
        out.append((cmd, re.split(r'\s{2,}', rest.strip())[0]))
    return out


class TestCommandsAreTab5(unittest.TestCase):
    def test_same_commands_and_ranges_as_tab5(self):
        spec = tab5()
        self.assertGreater(len(spec), 30)
        for cmd, rng in spec:
            if cmd in WORDS:
                self.assertTrue(rng.startswith(WORDS[cmd][0] + ' ') or rng == WORDS[cmd][0], (cmd, rng))
        mapped = [(cmd, WORDS[cmd][1] if cmd in WORDS else rng) for cmd, rng in spec]
        self.assertEqual(list(tc.COMMANDS), mapped)

    def test_every_emulator_command_is_listed(self):
        """ every cmd_X of the emulator (A..Z) is in the list - Gegenprobe of the spec side """
        from ax25.ax25_ports.tnc_emu.commands import TFCommands
        letters = {name[4:] for name in dir(TFCommands) if re.fullmatch(r'cmd_[A-Z]', name)}
        listed = {cmd[0] for cmd, _r in tc.COMMANDS if not cmd.startswith('@')}
        self.assertEqual(sorted(letters - listed), [])

    def test_every_effect_in_every_language(self):
        for cmd, _rng in tc.COMMANDS:
            key = tc.effect_key(cmd)
            for lang in LANG_IND.values():
                text = get_strTab(key, lang)
                self.assertTrue(text and text != key, (cmd, lang))
                self.assertLessEqual(len(text), 45, (cmd, lang, text))
        self.assertEqual(len({get_strTab(tc.effect_key(c), 0) for c, _r in tc.COMMANDS}), len(tc.COMMANDS))

    def test_hint_and_dialog_texts_in_every_language(self):
        keys = (HINT, 't2e_term_hint_mycalls', 't2e_term_hint_bad_call',
                't2e_term_cmds_btn', 't2e_term_cmds_title', 't2e_term_cmds_hint', 't2e_term_cmds_close',
                't2e_term_cmds_col_cmd', 't2e_term_cmds_col_range', 't2e_term_cmds_col_effect')
        for key in keys:
            texts = [get_strTab(key, lang) for lang in LANG_IND.values()]
            self.assertTrue(all(t and t != key for t in texts), key)
        for lang in LANG_IND.values():
            self.assertIn('ESC I', get_strTab(HINT, lang))
            self.assertTrue(get_strTab(HINT, lang).startswith('PoPT'), lang)

    def test_same_answer_text_as_the_emulator(self):
        from ax25.ax25_ports.tnc_emu.tf_text import NO_SOURCE_CALL, INVALID_CALLSIGN
        self.assertEqual(tc.NO_SOURCE_CALL, NO_SOURCE_CALL)
        self.assertEqual(tc.INVALID_CALL, INVALID_CALLSIGN)
        self.assertEqual([tc.is_mycall_command(t) for t in ('I MD1ABC', 'imd1abc', 'I', ' I  ', 'C MD1ABC')],
                         [True, True, False, False, False])
        self.assertTrue(tc.no_call_answer(['', '* NO SOURCE CALLSIGN *']))
        self.assertFalse(tc.no_call_answer(['* INVALID CALLSIGN *']))

    def test_esc_look_on_differs_and_reads(self):
        for fg, bg in (('#000000', '#ffffff'), ('#e6e6e6', '#2b2b2b')):
            off, on = tc.esc_look(False, fg, bg), tc.esc_look(True, fg, bg)
            self.assertEqual((off['text'], on['text']), ('ESC', 'ESC ▸'))
            self.assertNotEqual(on['bg'], off['bg'])
            self.assertNotEqual(on['frame'], off['frame'])
            self.assertGreaterEqual(_contrast(on['fg'], on['bg']), 7.0)

    def test_help_topic_de_en(self):
        for lang in ('de', 'en'):
            path = os.path.join(ROOT, 'data', 'help', lang, 'topics', 'tncterm.txt')
            with open(path, encoding='utf-8') as f:
                lines = f.read().split('\n')
            self.assertEqual([n for n, line in enumerate(lines) if len(line) > 79], [])
            body = '\n'.join(lines)
            for word in ('ESC', 'I MD1ABC', 'S 1', 'C MD2ABC', 'NO SOURCE CALLSIGN', 'JHOST', '@K', 'TNC2-EMU'):
                self.assertIn(word, body, (lang, word))


def _contrast(fg: str, bg: str) -> float:
    def lum(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    hi, lo = sorted((lum(fg), lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _tk_root():
    if not display_ok():
        raise unittest.SkipTest('no display (use xvfb-run)')
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestOnARealPort(unittest.TestCase):
    """ the hint against a real TNC2-EMU port in terminal mode, through the facade tncterm.* (as test_tnc_emu_term) """
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        from tests.test_tnc_emu_port import PORT_ID, setup_port_cfg, make_handler
        self.port_id = PORT_ID
        self.tk_root = _tk_root()
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        import core.tnc_term_ui_port  # noqa: F401 (registers tncterm.*)
        from core.ui_port.client import LocalClient
        from tests.test_ui_port_s2_facade import fake_core
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_all_ports = lambda: {PORT_ID: self.port}
        ui = LocalClient(self.core)
        self.manager = SimpleNamespace(tnc_term_win=None)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager, style=None,
                                        get_ui_client=lambda: ui)

    def tearDown(self):
        win = getattr(self, 'win', None)
        if win is not None and not win._closed:
            win.destroy_win()
        self.port.close_device()
        gc.collect()
        self.tk_root.destroy()

    def pump(self, win, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.core.ui_jobs.run_fast()
            self.port._rx()
            win._poll()
        return cond()

    def hints(self, win, key=HINT, *args):
        """ the window's own lines of one hint (other hints, e.g. the own calls at connect, left out) """
        ranges = win._text.tag_ranges('popt_hint')
        lines = [win._text.get(ranges[i], ranges[i + 1]).strip() for i in range(0, len(ranges), 2)]
        text = win._getTabStr(key).format(*args) if args else win._getTabStr(key)
        return [line for line in lines if line == text]

    def send(self, win, line, esc=False):
        win._esc_var.set(esc)
        win._entry_var.set(line)
        win._on_send()

    def test_text_on_channel_0_without_mycall_gets_the_hint(self):
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, self.port_id)
        self.win = win
        text = lambda: win._text.get('1.0', 'end')                  # noqa: E731
        self.assertTrue(self.pump(win, lambda: 'Channel' in text()))
        hint = win._getTabStr(HINT)
        self.send(win, 'help')
        self.assertTrue(self.pump(win, lambda: hint in text()), text())
        self.assertIn('NO SOURCE CALLSIGN', text())                    # TF answer stays, the hint comes on top
        self.assertEqual(self.hints(win), [hint])
        # once per line: a second line, a second hint
        self.send(win, 'o MD8SAW')
        self.assertTrue(self.pump(win, lambda: len(self.hints(win)) == 2))
        # Gegenprobe: a command answered with an error gets no hint; with MYCALL text goes out as UI, no hint
        self.send(win, 'C', esc=True)
        self.assertTrue(self.pump(win, lambda: '* CQ *' in text()))
        self.send(win, 'I MD1ABC', esc=True)
        self.pump(win, lambda: False, limit=0.3)
        self.send(win, 'I', esc=True)                                   # without a value: shows MYCALL
        self.assertTrue(self.pump(win, lambda: 'MD1ABC' in text().split('o MD8SAW', 1)[-1]), text())
        self.send(win, 'hello')
        self.pump(win, lambda: False, limit=0.5)
        self.assertEqual(len(self.hints(win)), 2, text())

    def test_own_calls_at_connect_and_hint_on_invalid_callsign(self):
        """ DIREWOLF-74: the window names the calls I takes (mycalls of the port: MD1ABC); I with another call
            -> INVALID CALLSIGN and the hint where more are released. Gegenprobe: I with MD1ABC, I alone, C with a
            foreign call: no such hint """
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, self.port_id)
        self.win = win
        text = lambda: win._text.get('1.0', 'end')                  # noqa: E731
        self.assertTrue(self.pump(win, lambda: 'Channel' in text()))
        self.assertEqual(self.hints(win, 't2e_term_hint_mycalls', 'MD1ABC'),
                         [win._getTabStr('t2e_term_hint_mycalls').format('MD1ABC')])
        bad = 't2e_term_hint_bad_call'
        self.send(win, 'I MD9ZZZ', esc=True)
        self.assertTrue(self.pump(win, lambda: self.hints(win, bad, 'MD1ABC')), text())
        self.assertIn('INVALID CALLSIGN', text())
        for line in ('I MD1ABC', 'I', 'C MD9ZZZ'):
            self.send(win, line, esc=True)
            self.pump(win, lambda: False, limit=0.3)
        self.assertEqual(len(self.hints(win, bad, 'MD1ABC')), 1, text())

    def test_esc_state_is_visible_and_the_hint_stays(self):
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, self.port_id)
        self.win = win
        win.update_idletasks()
        look = lambda: (win._esc_btn.cget('text'), win._esc_btn.cget('selectcolor'),   # noqa: E731
                        win._entry_frame.cget('highlightbackground'))
        off = look()
        win._esc_var.set(True)
        on = look()
        self.assertEqual(off[0], 'ESC')
        self.assertEqual(on, ('ESC ▸', tc.ESC_ON_BG, tc.ESC_ON_BG))
        self.assertNotEqual(off[1:], on[1:])
        win._esc_var.set(False)                                          # off again: the theme's look
        self.assertEqual((win._esc_btn.cget('text'), win._entry_frame.cget('highlightbackground')), ('ESC', off[2]))
        # the hint keeps its own line while the state line says 'Connected to port ...'
        self.assertEqual(win._esc_hint.cget('text'), win._getTabStr('t2e_term_esc_hint'))
        self.assertIn(str(self.port_id), win._state_label.cget('text'))

    def test_commands_dialog(self):
        from gui.tnc_term.term_win import open_tnc_term
        win = open_tnc_term(self.root_win, self.port_id)
        self.win = win
        dialog = win.open_commands()
        self.assertIs(win.open_commands(), dialog)                     # one per window
        items = [i for tree in dialog.trees for i in tree.get_children()]
        self.assertEqual(items, [cmd for cmd, _r in tc.COMMANDS])
        tree = dialog.trees[0]
        self.assertEqual(tree.item('I', 'values')[2], win._getTabStr('t2e_cmd_I'))
        tree.focus('I')
        dialog._take(tree)
        self.assertEqual((win._entry_var.get(), win._esc_var.get()), ('I', True))
        self.assertEqual(win._esc_btn.cget('text'), 'ESC ▸')
        win.destroy_win()
        self.assertFalse(dialog.alive())                                # closes with the window


class FitBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = _tk_root()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def settle(self, top):
        for _ in range(4):
            top.update_idletasks()
            top.update()

    def each(self, make, also=None):
        """ make(lang) -> (toplevel, close) for every scale, theme and language; -> (rest, cut). also: a size
            (w, h) the window opens with - nothing may be cut there either """
        from gui.gui_classes import guiCL_fit
        from fit_themes import AWTHEMES, BUILT_IN, THEMES, ready
        from settings_fit_base import all_langs
        self.assertEqual(THEMES, BUILT_IN + AWTHEMES, 'POPT_FUNK_AWTHEMES_DIR: the six themes')
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        self.assertEqual(ready(style), THEMES)
        old_theme = style.theme_use()
        rest, cut = {}, []

        def note(what, value, where):
            if what not in rest or value < rest[what][0]:
                rest[what] = (value, where)
        try:
            for scale in (1.0, 1.1):
                for theme in THEMES:
                    for name, size in sizes.items():
                        tkfont.nametofont(name).configure(size=size)
                    guiCL_fit.scale_fonts(self.root, scale)
                    style.theme_use(theme)
                    for lang in all_langs():
                        top, close = make(lang)
                        self.settle(top)
                        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
                        for screen in SCREENS:
                            where = (scale, theme, lang, screen)
                            note(f'width {screen[0]}', screen[0] - w, where)
                            note(f'height {screen[1]}', screen[1] - BAR - h, where)
                        top.geometry(f'{w}x{h}')
                        self.settle(top)
                        cut += [((scale, theme, lang), r) for r in guiCL_fit.overflow(top)]
                        cut += [((scale, theme, lang), r) for r in guiCL_fit.tree_cuts(top)]
                        if also:
                            top.geometry('{}x{}'.format(*also))
                            self.settle(top)
                            cut += [((scale, theme, lang, also), r) for r in guiCL_fit.overflow(top)]
                        close()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(old_theme)
        return rest, cut

    def report(self, name, rest, cut):
        print(f'\n{name}, tightest rest (px): ' + ', '.join(
            f'{what} {value} {where}' for what, (value, where) in sorted(rest.items())), file=sys.stderr)
        self.assertEqual({what: v for what, (v, _w) in rest.items() if v < 0}, {})
        self.assertEqual(cut[:5], [], f'{len(cut)} cut')


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestFits(FitBase):
    def window(self, lang):
        from cfg.popt_config import POPT_CFG
        from gui.tnc_term.term_win import TncTermWin
        patch = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang)
        patch.start()
        root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(tnc_term_win=None),
                                   style=None, get_ui_client=lambda: None)
        win = TncTermWin(root_win)
        win._esc_var.set(True)
        win._append_hint(get_strTab(HINT, lang))

        def close():
            win.destroy_win()
            patch.stop()
        return win, close

    def test_dialog_fits(self):
        from gui.tnc_term.cmd_dialog import TfCommandsDialog

        def make(lang):
            parent = tk.Toplevel(self.root)
            dialog = TfCommandsDialog(parent, lambda key: get_strTab(key, lang), lambda _c: None)

            def close():
                dialog.close()
                parent.destroy()
            return dialog.top, close
        self.report('TNC commands dialog', *self.each(make))

    def test_window_fits(self):
        self.report('TNC terminal window', *self.each(self.window, also=(800, 480)))   # its size at opening


if __name__ == '__main__':
    unittest.main()
