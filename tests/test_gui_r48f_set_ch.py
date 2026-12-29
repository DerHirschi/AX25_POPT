import cli  # noqa: F401  (import order: avoids circular imports)
"""Bug hunt R48 final (Testwache): side frame Set > CH (one view, user decision N149).

H48F-GUI-2  Autoscroll is a channel value (ChVars.autoscroll, saved per channel) but on_ch_stat_change syncs
            speech, ANSI, time stamps and RX-BEEP only: after a channel change the box shows the old channel's
            value (and the second side frame never sees a change of the first one).
H48F-GUI-3  The page 'CH' sits in the inner notebook of the group 'Set'. Only the outer notebook calls
            on_ch_stat_change on a tab change, and the side tasker never does on 'kanal' (tasker() returns True,
            'tasker() or on_ch_stat_change()'). Channel change while 'GL' is shown, then click on 'CH': the page
            keeps the values of the old channel (Max Pac, Pac Len, T2, RNR, ANSI ...) until some connection event.
H48F-GUI-5  The speech box is the only text on the page that does not follow the language: 'Sprachausgabe' fixed
            (key 'sprech' exists in all 11 languages).
Tk part: xvfb on ws (suite.sh). Calls MD<n>xxx only.
"""
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace as NS

from fnc.str_fnc import get_strTab
from gui.guiMain.frames import side_kanal as sk
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from tests.log_assert import assert_no_logs
from tests.test_gui_side_kanal_mon import _Base


class _Tk(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


def _ch_var(**kw):
    base = dict(t2speech=False, autoscroll=True, ansi_opt=False, timestamp_opt=False, rx_beep_opt=False)
    base.update(kw)
    return NS(**base)


class TestAutoscrollFollowsTheChannel(_Tk):
    def _side(self, gui):
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._root_class = gui
        side._page_now = lambda: 'kanal'
        side._ch_is_disc = True                 # no connection on either channel: no Spinbox/Combobox needed
        bv = lambda v=False: tk.BooleanVar(self.root, value=v)      # noqa: E731
        side._t2speech_var, side._ansi_var, side._ts_var, side._rx_beep_var = bv(), bv(), bv(), bv()
        side._autoscroll_var = bv(gui.get_ch_var().autoscroll)
        return side

    def test_channel_change_shows_the_channels_autoscroll(self):
        chans = {1: _ch_var(autoscroll=False), 2: _ch_var(autoscroll=True)}
        gui = NS(channel_index=1, get_conn=lambda *a: None)
        gui.get_ch_var = lambda ch_index=0: chans[ch_index or gui.channel_index]
        side = self._side(gui)
        self.assertFalse(side._autoscroll_var.get())
        gui.channel_index = 2                                   # switch_channel -> on_channel_status_change
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            side.on_ch_stat_change()
        self.assertTrue(side._autoscroll_var.get(), 'Set > CH shows the autoscroll of channel 1 on channel 2')
        gui.channel_index = 1
        side.on_ch_stat_change()
        self.assertFalse(side._autoscroll_var.get())

    def test_second_side_frame_sees_the_change(self):
        chans = {1: _ch_var(autoscroll=True)}
        gui = NS(channel_index=1, get_conn=lambda *a: None)
        gui.get_ch_var = lambda ch_index=0: chans[ch_index or gui.channel_index]
        gui.see_end_qso_win = lambda: None
        left, right = self._side(gui), self._side(gui)
        left._autoscroll_var.set(False)
        left._chk_autoscroll()                                  # click in the first side frame
        self.assertFalse(chans[1].autoscroll)
        right.on_ch_stat_change()                               # main window: both frames on a status change
        self.assertFalse(right._autoscroll_var.get())

    def test_counter_check_speech_already_follows(self):
        chans = {1: _ch_var(t2speech=False), 2: _ch_var(t2speech=True)}
        gui = NS(channel_index=1, get_conn=lambda *a: None)
        gui.get_ch_var = lambda ch_index=0: chans[ch_index or gui.channel_index]
        side = self._side(gui)
        gui.channel_index = 2
        side.on_ch_stat_change()
        self.assertTrue(side._t2speech_var.get())


class TestInnerTabRefreshes(_Tk):
    def test_click_on_ch_in_the_group_refreshes_the_page(self):
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        calls = []
        side.on_ch_stat_change = lambda event=None: calls.append(event) or False
        side._tabControl = ttk.Notebook(self.root)
        side._pages, side._hidden, side._sub_nbs = {}, [], {}
        side._getTabStr = lambda key: key      # PRIO 193: full-name pages take their text from the table
        side._tabControl.bind('<<NotebookTabChanged>>', side.on_ch_stat_change)     # as SideTabbedFrame.__init__
        settings = side._add_group(side._tabControl, 'settings')
        kanal = side._add_page(settings, 'kanal', ttk.Frame(settings))
        glob = side._add_page(settings, 'global', ttk.Frame(settings))
        side._tabControl.pack()
        settings.select(glob)                   # Set > GL shown
        self.root.update()
        calls.clear()                           # here the channel changes: 'global' is shown, nothing to show
        settings.select(kanal)                  # the user clicks Set > CH
        self.root.update()
        self.assertTrue(calls, 'Set > CH selected in the group: on_ch_stat_change not called, old channel shown')

    def test_counter_check_outer_tab_refreshes(self):
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        calls = []
        side.on_ch_stat_change = lambda event=None: calls.append(event) or False
        side._tabControl = ttk.Notebook(self.root)
        side._pages, side._hidden, side._sub_nbs = {}, [], {}
        side._getTabStr = lambda key: key      # PRIO 193: full-name pages take their text from the table
        side._tabControl.bind('<<NotebookTabChanged>>', side.on_ch_stat_change)
        settings = side._add_group(side._tabControl, 'settings')
        side._add_page(settings, 'kanal', ttk.Frame(settings))
        mh = side._add_page(side._tabControl, 'mh', ttk.Frame(side._tabControl))
        side._tabControl.pack()
        side._tabControl.select(mh)
        self.root.update()
        calls.clear()
        side._tabControl.select(settings)
        self.root.update()
        self.assertTrue(calls)


class TestSpeechLabelLanguage(_Base):
    def test_speech_box_follows_the_language(self):
        for lang in range(11):
            self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
            frame = tk.Frame(self.root)
            sk.build_kanal(frame, self.side)
            self.assertEqual(self.side.t2speech.cget('text'), get_strTab('sprech', lang), f'language {lang}')
            frame.destroy()


if __name__ == '__main__':
    unittest.main()
