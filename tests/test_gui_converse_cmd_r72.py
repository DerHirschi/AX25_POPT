"""
R72 (user wish, KOORDINATION): the channel page of the converse window has "Befehl: [Dropdown] Parameter: [Feld]
[Senden]" instead of the free mode field. The model (commands, lines, flags) on a frozen picture of a real converse
(freeze(plain(collect())) as the client gets it), the window on two connected stations, the texts and the help in
11 languages, and the fit of the channel page at 1280x720, 1536x810 and the minimum size, also 10 % wider fonts.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import converse.converse_ui_port as CP
from cfg.string_tab_converse import STR_TABLE_CONVERSE
from converse.console import CONSOLE_COMMANDS
from core.ui_port.plain import freeze, plain
from gui.converse_win import model
from tests.log_assert import assert_no_logs
from tests import test_converse_window_b as tb     # module, not its classes: they would run here again
from tests.test_converse_window_b import _Stations, _win, tr, tree_cuts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
NEW_KEYS = (['cw_cmd_label', 'cw_par_label', 'cw_cmd_send', 'cw_cmd_unknown', 'cw_cmd_no_channel']
            + [model.CMD_KEY[c] for c in model.COMMANDS] + [model.PAR_KEY[c] for c in model.COMMANDS]
            + [model.NEED_KEY[c] for c in model.COMMANDS] + [model.FLAG_KEY[f] for f in model.FLAGS])


class TestModel(unittest.TestCase):

    def test_commands_follow_the_console(self):
        self.assertEqual(model.CONSOLE_COMMANDS, CONSOLE_COMMANDS)      # the copy stays equal to the core
        self.assertEqual(model.COMMANDS, ('mode', 'invite', 'wall', 'ban', 'unban'))

    def test_lines(self):
        cases = ((('mode', 5, '+t'), ('mode 5 +t', '')),
                 (('mode', 5, '  +o   md2bbb '), ('mode 5 +o md2bbb', '')),
                 (('mode', 5, 't'), ('', 'cw_cmd_need_mode')),
                 (('mode', 5, ''), ('', 'cw_cmd_need_mode')),
                 (('mode', None, '+t'), ('', 'cw_cmd_no_channel')),
                 (('invite', 5, 'md2bbb'), ('invite md2bbb 5', '')),
                 (('invite', None, 'md2bbb'), ('', 'cw_cmd_no_channel')),
                 (('invite', 5, ' '), ('', 'cw_cmd_need_invite')),
                 (('wall', None, 'Wartung um 20 Uhr'), ('wall Wartung um 20 Uhr', '')),
                 (('wall', 5, ''), ('', 'cw_cmd_need_wall')),
                 (('ban', None, 'CALL md9xyz 10 Spam'), ('ban call md9xyz 10 Spam', '')),
                 (('ban', None, 'md9xyz'), ('', 'cw_cmd_need_ban')),
                 (('ban', None, 'call'), ('', 'cw_cmd_need_ban')),
                 (('unban', None, 'host md9nod'), ('unban host md9nod', '')),
                 (('unban', None, 'user md9nod'), ('', 'cw_cmd_need_unban')),
                 (('topic', 5, 'x'), ('', 'cw_cmd_unknown')),
                 (('say', 5, 'x'), ('', 'cw_cmd_unknown')))
        for args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(model.console_line(*args), want)

    def test_flag_param(self):
        self.assertEqual(model.flag_param('', 't'), '+t')
        self.assertEqual(model.flag_param('tm', 'st'), '+s-m')
        self.assertEqual(model.flag_param('sptiml', ''), '-sptiml')
        self.assertEqual(model.flag_param('t', 't'), '')
        self.assertEqual(model.flag_param('t', 'tx'), '')               # only known flags


class TestFrozenPicture(_Stations, unittest.TestCase):

    def test_channel_flags_of_a_frozen_picture(self):
        self.connect()
        self.tick(70)
        self.users()
        self.A.lc.console('MD1SYS', 'mode 5 +tm')
        data = freeze(plain(CP.collect(self.A.lc)))
        self.assertEqual(model.channel_flags(data, 5), 'tm')
        self.assertEqual(model.channel_flags(data, 77), '')
        self.assertEqual(model.channel_flags(data, None), '')
        self.assertEqual(model.channel_flags(None, 5), '')


class TestTexts(unittest.TestCase):

    def test_new_texts(self):
        for key in NEW_KEYS:
            row = STR_TABLE_CONVERSE[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(t.strip() for t in row), key)
        for key in ('cw_mode_label', 'cw_mode_set'):                     # the old free field is gone
            self.assertNotIn(key, STR_TABLE_CONVERSE)
        for row in (STR_TABLE_CONVERSE[model.CMD_KEY['mode']],):
            for text in row:                                             # the flags as the user wish names them
                self.assertIn('+t +s +p +i +m +l / +o', text)

    def test_flag_tips_start_with_their_flag(self):
        for flag in model.FLAGS:
            for text in STR_TABLE_CONVERSE[model.FLAG_KEY[flag]]:
                self.assertTrue(text.startswith(flag + ' '), text)

    def test_help_topic(self):
        for lang in LANGS:
            path = os.path.join(ROOT, 'data', 'help', lang, 'topics', 'converse_win.txt')
            with open(path, encoding='utf-8') as f:
                text = f.read()
            with self.subTest(lang=lang):
                self.assertTrue(all(len(line) <= 79 for line in text.splitlines()))
                self.assertIn('@short', text)
                for word in ('+o', '/mode', '/invite', '/wall', '/ban', '/unban', 'host|call|channel'):
                    self.assertIn(word, text)
                self.assertFalse(re.search(r'\t', text))


class TestWindow(_Stations, unittest.TestCase):

    def setUp(self):
        _Stations.setUp(self)
        self.tk_root = tb._tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.manager = SimpleNamespace(converse_win=None)
        self.conv_now = self.A.lc
        tb.use_facade(self, lambda: self.conv_now)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager)

    open = tb.TestWindowB.open
    pump = tb.TestWindowB.pump
    done = tb.TestWindowB.done

    def chan_page(self):
        self.connect()
        self.tick(70)
        self.users()
        win = self.open()
        win._refresh()
        win._goto('chan:5')
        self.tk_root.update()
        return win

    def choose(self, win, cmd):
        win._cmd_var.set(tr(model.CMD_KEY[cmd]))
        win._cmd_changed()
        self.tk_root.update()

    def send(self, win, ask=True):
        with patch.object(_win().messagebox, 'askyesno', return_value=ask) as asked:
            win._action.configure(text='')
            win._send_cmd()
            if asked.called and ask:
                self.assertTrue(self.done(win))
        self.wire.pump()
        return asked

    def test_dropdown_hint_and_flags(self):
        win = self.chan_page()
        self.assertEqual(list(win._cmd_box.cget('values')), [tr(model.CMD_KEY[c]) for c in model.COMMANDS])
        self.assertEqual(win._cmd(), 'mode')
        self.assertEqual(win._par_hint.cget('text'), tr('cw_par_mode'))
        self.assertEqual(win._flag_box.winfo_manager(), 'pack')
        self.assertEqual(sorted(win._flag_vars), sorted(model.FLAGS))
        for cmd in ('invite', 'wall', 'ban', 'unban'):
            self.choose(win, cmd)
            self.assertEqual(win._par_hint.cget('text'), tr(model.PAR_KEY[cmd]))
            self.assertEqual(win._flag_box.winfo_manager(), '')         # the flags only for mode
        self.choose(win, 'mode')
        self.assertEqual(win._flag_box.winfo_manager(), 'pack')

    def test_mode_by_ticks_goes_to_the_other_host(self):
        win = self.chan_page()
        win._flag_vars['t'].set(True)
        win._flag_vars['m'].set(True)
        win._flags_ticked()
        self.assertEqual(win._par_entry.get(), '+tm')
        asked = self.send(win)
        self.assertEqual(asked.call_args.args[1], tr('cw_send_ask').format('mode 5 +tm'))
        self.assertEqual(self.B.lc.engine._channels[5].flags, {'t', 'm'})
        self.assertEqual(win._par_entry.get(), '')
        # the next picture: the ticks show the flags, unticking m gives -m
        win._refresh()
        self.tk_root.update()
        self.assertTrue(win._flag_vars['t'].get() and win._flag_vars['m'].get())
        win._flag_vars['m'].set(False)
        win._flags_ticked()
        self.assertEqual(win._par_entry.get(), '-m')
        win._par_entry.delete(0, 'end')
        win._par_entry.insert(0, '+o md2bbb')
        self.send(win)
        self.assertEqual(self.B.lc.engine._channels[5].flags, {'t', 'm'})

    def test_missing_parameter_sends_nothing(self):
        win = self.chan_page()
        for cmd in model.COMMANDS:
            self.choose(win, cmd)
            with self.subTest(cmd=cmd):
                asked = self.send(win)
                self.assertFalse(asked.called)
                self.assertEqual(win._action.cget('text'), tr(model.NEED_KEY[cmd]))
        self.choose(win, 'mode')
        win._par_entry.insert(0, 't')                                     # no + or -
        self.assertFalse(self.send(win).called)
        self.assertEqual(win._action.cget('text'), tr('cw_cmd_need_mode'))
        self.assertEqual(self.B.lc.engine._channels[5].flags, set())

    def test_refused_question_sends_nothing(self):
        win = self.chan_page()
        win._par_entry.insert(0, '+t')
        self.send(win, ask=False)
        self.assertEqual(self.A.lc.engine._channels[5].flags, set())
        self.assertEqual(win._par_entry.get(), '+t')                    # kept for a second try

    def test_ban_unban_and_wall(self):
        win = self.chan_page()
        self.choose(win, 'ban')
        win._par_entry.insert(0, 'call md9xyz 10 Spam')
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.send(win)
        bans = [b for b in self.A.lc.engine.guard.bans(self.A.lc.engine._clock()) if b['value'] == 'md9xyz']
        self.assertEqual([(b['kind'], b['reason']) for b in bans], [('call', 'Spam')])
        self.choose(win, 'unban')
        win._par_entry.insert(0, 'call md9xyz')
        self.send(win)
        self.assertFalse([b for b in self.A.lc.engine.guard.bans(self.A.lc.engine._clock()) if b['value'] == 'md9xyz'])
        self.choose(win, 'wall')
        before = len(self.sent_a)
        win._par_entry.insert(0, 'Wartung')
        self.send(win)
        self.assertTrue(any(b'Wartung' in line for line in self.sent_a[before:]))

    def test_invite_reaches_a_user_on_the_other_host(self):
        win = self.chan_page()
        got = []
        self.B.lc.engine.login('uc', 'MD2CCC', got.append, channel=0)
        self.wire.pump()
        self.choose(win, 'invite')
        win._par_entry.insert(0, 'md2ccc')
        asked = self.send(win)
        self.assertEqual(asked.call_args.args[1], tr('cw_send_ask').format('invite md2ccc 5'))
        self.wire.pump()
        self.assertIn(b'Please join convers channel 5', b''.join(got))

    def users(self):
        self.sent_a = []
        self.A.lc.engine.login('ua', 'MD1AAA', self.sent_a.append, channel=5)
        self.B.lc.engine.login('ub', 'MD2BBB', [].append, channel=5)
        self.wire.pump()
        return self.sent_a


class TestFitChannelPage(tb.TestFitB):
    """ The channel page with the command line: every language, 1280x720 and 1536x810 and the minimum size,
    normal and 10 % wider fonts, each command chosen (mode shows the flags) """

    SIZES = ((1280, 720), (1536, 810))

    def misfits(self) -> list:
        from cfg.popt_config import POPT_CFG
        from gui.converse_win.window import ConverseWin
        from gui.gui_classes import guiCL_fit
        from tests.settings_fit_base import all_langs
        rows = []
        for lang in all_langs():
            POPT_CFG.get_guiCFG_language.return_value = lang
            win = ConverseWin(self.root_win, start=lambda target: target())
            win._refresh()
            win._channel = 5
            for width, height in self.SIZES:
                win.geometry(f'{width}x{height}+0+0')
                win._show_page('chan')
                for cmd in model.COMMANDS:
                    win._cmd_var.set(win._tr(model.CMD_KEY[cmd]))
                    win._cmd_changed()
                    for _ in range(3):
                        win.update()
                    rows += [(lang, width, cmd, r) for r in guiCL_fit.overflow(win)]
                    rows += [(lang, width, cmd, r) for r in tree_cuts(win)]
            win.destroy_win()
        return rows

    def test_protection_fits_much_wider_fonts(self):
        """ not here: only the protection page (TestFitB) """


if __name__ == '__main__':
    unittest.main()
