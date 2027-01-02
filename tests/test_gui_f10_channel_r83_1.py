"""
R83-1 C7 (KOORDINATION>CORE-347/348, user 01.01.): F10 is the channel key of channel 10, but it opened the menu of
the top bar - Tk's class 'all' binds F10 to the menu bar (tk::FirstMenu, X11 and Windows) and the window's channel
binding did not end the event. Now every channel key (F1-F10, F12) and every F-text key (Shift-F1 ... Shift-F12)
returns 'break': in the input, QSO, monitor and an entry of the main window the 'all' binding is never reached.
Real Tk and the real GuiUtilities.set_keybinds (harness of tests/test_gui_input_focus_r73).
"""
import unittest
from unittest import mock

from tests.test_gui_input_focus_r73 import _Main


class TestF10IsChannel10(_Main):
    def utils(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        self.main = mock.MagicMock()
        self.main.main_win, self.main.inp_txt, self.main.qso_txt, self.main.mon_txt = \
            self.root, self.inp, self.qso, self.mon
        self.main.input_focus, self.main.channel_index = self.focus, 1
        utils = GuiUtilities(self.main)
        utils.set_keybinds()
        self.ftext = []
        utils._insert_ftext = self.ftext.append          # the F-text itself: tests/test_ftext_keys_p10
        self.menu = []
        if not self.root.bind_class('all', '<Key-F10>'):
            self.skipTest("this Tk has no 'all' F10 binding")
        self.root.bind_class('all', '<Key-F10>', lambda e: self.menu.append(e.widget), add='+')
        return utils

    def channels(self):
        return [c.args[0] for c in self.main.switch_channel.call_args_list]

    def test_f10_selects_channel_10_never_the_menu(self):
        self.utils()
        for widget in (self.inp, self.qso, self.mon, self.filter):
            with self.subTest(widget=widget.winfo_class()):
                self.main.switch_channel.reset_mock()
                self.put(widget)
                widget.event_generate('<F10>')
                self.settle()
                self.assertEqual(self.channels(), [10])
                self.assertEqual(self.menu, [])

    def test_every_channel_key_ends_the_event(self):
        self.utils()
        self.put(self.inp)
        for n, ch in [(n, n) for n in range(1, 11)] + [(12, 0)]:
            self.inp.event_generate(f'<F{n}>')
        self.settle()
        self.assertEqual(self.channels(), list(range(1, 11)) + [0])
        self.assertEqual(self.menu, [])

    def test_shift_f10_is_the_f_text_not_the_menu(self):
        self.utils()
        self.put(self.inp)
        self.inp.event_generate('<Shift-F10>')
        self.settle()
        self.assertEqual(len(self.ftext), 1)
        self.assertEqual(self.menu, [])
        self.assertEqual(self.channels(), [])


if __name__ == '__main__':
    unittest.main()
