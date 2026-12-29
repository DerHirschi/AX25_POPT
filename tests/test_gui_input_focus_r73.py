"""
R73 (user, before the release): the cursor goes back into the input field of the main window (gui/guiMain/input_focus)
- a toplevel closed or left, after Ctrl+C / Ctrl+X / the right-click copy of QSO and monitor, after a channel switch -
with its own position. Never while the user types in another window, never for a selection alone, never for a tooltip.
Real Tk: a fresh Tk as the main window with input, QSO and monitor text and a filter entry, the real key bindings of
GuiUtilities (set_keybinds) and its right-click menu entries; focus moved as the window manager does (focus_force).
"""
import os
import tkinter as tk
import unittest
from unittest import mock

from gui.guiMain.input_focus import InputFocus
from tests.display_ok import display_ok


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Main(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.addCleanup(self.root.destroy)
        self.root.geometry('600x400+0+0')
        self.inp = tk.Text(self.root, height=3)
        self.qso = tk.Text(self.root, height=5)
        self.mon = tk.Text(self.root, height=5)
        self.filter = tk.Entry(self.root)
        for w in (self.inp, self.qso, self.mon, self.filter):
            w.pack(fill='x')
        self.inp.insert('1.0', 'hello world\nsecond line')
        self.inp.mark_set('insert', '1.5')
        for txt in (self.qso, self.mon):
            txt.insert('1.0', 'MD2ABC de MD3DEF: some text to copy\n' * 3)
            txt.configure(state='disabled')
        self.focus = InputFocus(self.root, self.inp, (self.qso, self.mon))
        self.root.update()
        self.root.focus_force()
        self.settle()

    def settle(self, n=6):
        for _ in range(n):
            self.root.update()

    def put(self, widget):
        widget.focus_force()
        self.settle()
        self.assertIs(self.root.focus_get(), widget)

    def come_back(self, to_window=False):
        """ the window manager gives the main window the focus again: Tk puts it on the widget it remembers for
            that window (focus_lastfor); to_window: on the window itself (some window managers) """
        (self.root if to_window else self.root.focus_lastfor()).focus_force()
        self.settle()

    def toplevel(self):
        top = tk.Toplevel(self.root)
        top.geometry('200x100+620+0')
        entry = tk.Entry(top)
        entry.pack()
        self.settle()
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        return top, entry

    def assertInputKeepsCursor(self, where='1.5'):
        self.assertIs(self.root.focus_get(), self.inp)
        self.assertEqual(self.inp.index('insert'), where)


class TestBackToTheInput(_Main):

    def test_a_closed_toplevel_gives_it_back_with_the_cursor(self):
        self.put(self.qso)                                  # the user was in the QSO text
        top, entry = self.toplevel()
        self.put(entry)
        entry.insert(0, 'MD5XYZ')
        top.destroy()
        self.come_back()
        self.settle()
        self.assertInputKeepsCursor()

    def test_a_destroyed_toplevel_without_a_focus_afterwards(self):
        self.put(self.mon)
        top, _entry = self.toplevel()
        self.focus._outside = True
        with mock.patch.object(self.root, 'focus_get', return_value=None):
            top.destroy()
            self.settle(1)
        self.settle()
        self.assertInputKeepsCursor()

    def test_leaving_and_coming_back(self):
        self.put(self.qso)
        top, entry = self.toplevel()
        self.put(entry)
        self.come_back()
        self.assertInputKeepsCursor()

    def test_a_field_of_the_main_window_keeps_it(self):
        for to_window in (False, True):
            self.put(self.filter)
            _top, entry = self.toplevel()
            self.put(entry)
            self.come_back(to_window)
            self.assertIs(self.root.focus_get(), self.filter, to_window)

    def test_back_on_the_window_itself_goes_to_the_input(self):
        self.put(self.qso)
        _top, entry = self.toplevel()
        self.put(entry)
        self.come_back(to_window=True)
        self.assertInputKeepsCursor()

    def test_typing_in_another_window_is_never_disturbed(self):
        top_a, entry_a = self.toplevel()
        top_b, _entry_b = self.toplevel()
        self.put(entry_a)
        top_b.destroy()                                     # another window closes meanwhile
        self.settle()
        self.assertIs(self.root.focus_get(), entry_a)
        self.focus.after_copy()                             # nor a late call
        self.focus.soon()
        self.settle()
        self.assertIs(self.root.focus_get(), entry_a)

    def test_a_selection_alone_stays_and_a_tooltip_changes_nothing(self):
        self.put(self.qso)
        self.qso.tag_add('sel', '1.0', '1.6')
        tip = tk.Toplevel(self.root)
        tip.wm_overrideredirect(True)
        tk.Label(tip, text='tip').pack()
        self.settle()
        tip.destroy()
        self.settle()
        self.assertIs(self.root.focus_get(), self.qso)
        self.assertEqual(self.qso.get('sel.first', 'sel.last'), 'MD2ABC')     # still there, to be copied


class TestCopyKeysAndMenus(_Main):
    def utils(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        main = mock.MagicMock()                     # snd_text, switch_channel ...: bound, never called here
        main.main_win, main.inp_txt, main.qso_txt, main.mon_txt = self.root, self.inp, self.qso, self.mon
        main.input_focus, main.channel_index = self.focus, 1
        utils = GuiUtilities(main)
        utils.set_keybinds()
        return utils

    def test_ctrl_c_in_qso_and_monitor(self):
        self.utils()
        for view in (self.qso, self.mon):
            self.put(view)
            view.tag_add('sel', '1.0', '1.6')
            view.event_generate('<Control-c>')
            self.settle()
            self.assertEqual(self.root.clipboard_get(), 'MD2ABC')
            self.assertInputKeepsCursor()

    def test_ctrl_x_in_the_input_and_in_qso(self):
        self.utils()
        self.put(self.inp)
        self.inp.tag_add('sel', '2.0', '2.7')
        self.inp.mark_set('insert', '2.7')
        self.inp.event_generate('<Control-x>')
        self.settle()
        self.assertEqual(self.root.clipboard_get(), 'second ')
        self.assertInputKeepsCursor('2.0')
        self.put(self.qso)
        self.qso.tag_add('sel', '1.0', '1.6')
        self.qso.event_generate('<Control-x>')
        self.settle()
        self.assertInputKeepsCursor('2.0')

    def test_right_click_copy_of_qso_and_monitor(self):
        utils = self.utils()
        with mock.patch('gui.guiMain.guiMain_Utilities.module_menu_entries', return_value=[]), \
                mock.patch.object(type(utils), '_qso_comp_entries', return_value=[]):
            for view, entries in ((self.qso, utils._qso_menu_entries()), (self.mon, utils._mon_menu_entries())):
                copy = [e for e in entries if e[0] == 'action' and e[1] == utils._getTabStr('copy')][0][2]
                self.put(view)
                view.tag_add('sel', '1.0', '1.6')
                copy()
                self.settle()
                self.assertInputKeepsCursor()

    def test_copy_without_a_selection_changes_nothing(self):
        utils = self.utils()
        self.put(self.qso)
        utils._copy_select()
        self.settle()
        self.assertIs(self.root.focus_get(), self.qso)


class TestChannelSwitch(_Main):
    def test_channel_switch_gives_the_input_the_focus(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        btn = tk.Button(self.root, text='CH 2')
        btn.pack()
        self.settle()
        self.put(btn)
        main = PoPT_GUI_Main.__new__(PoPT_GUI_Main)
        for name in ('get_ch_var', 'qso_frame', 'update_qso_Vars', 'ch_status_update', 'conn_btn_update',
                     '_reset_noty_bell', 'Pacman', '_kanal_switch'):
            setattr(main, name, mock.MagicMock())
        main.inp_txt, main.qso_txt, main.channel_index, main.input_focus = self.inp, self.qso, 1, self.focus
        with mock.patch('gui.guiMain.guiMain.get_all_tags', return_value=[]):
            main._ch_btn_clk(2)
        self.settle()
        self.assertInputKeepsCursor()


if __name__ == '__main__':
    unittest.main()
