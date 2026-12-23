import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R46 review of the old windows (PRIO 28), main window parts that run for days:
- system messages went into the monitor without the line limit: with no frames from the core (AXIP/telnet only, a
  dead TNC) the monitor grew without end
- 'open window' only lifted a window that was open already: a minimised one stayed minimised, the click looked dead
  (e.g. the bandwidth plot opening the statistics); withdrawn windows stay as they are"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain.frames import guiMain_MonFrame as mf
from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from gui.guiMain.guiMain_ToplevelManager import ToplevelManager


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


class TestSysMsgLineLimit(TkCase):
    def test_system_messages_keep_the_line_limit(self):
        text = tk.Text(self.root)
        text.insert('end', ''.join(f'line {i}\n' for i in range(1, 11)))      # 10 lines
        text.configure(state='disabled')
        scroller = mock.Mock(at_end=lambda: True)
        fake = SimpleNamespace(mon_txt=text, _scroller=scroller)
        with mock.patch.object(mf, 'PARAM_MAX_MON_LEN', 8):
            MonitorFrame.sysMsg_to_monitor_task(fake, 'port up')
        scroller.cut_top.assert_called_once_with(4)       # same count as for frames (monitor_q_task)

    def test_no_cut_below_the_limit(self):
        text = tk.Text(self.root)
        text.insert('end', 'line 1\n')
        scroller = mock.Mock(at_end=lambda: True)
        fake = SimpleNamespace(mon_txt=text, _scroller=scroller)
        MonitorFrame.sysMsg_to_monitor_task(fake, 'port up')
        scroller.cut_top.assert_not_called()


class _Manager:
    """ every window slot empty but the one under test """
    def __init__(self, **slots):
        self.__dict__.update(slots)

    def __getattr__(self, name):
        return None


class TestOpenWindowDeiconifies(unittest.TestCase):
    """ a stub window: xvfb has no window manager, iconify() does nothing there """
    @staticmethod
    def open_with(state):
        win = mock.Mock()
        win.state.return_value = state
        ToplevelManager.open_window(_Manager(locator_calc_window=win), 'locator_calc')
        return win

    def test_minimised_window_comes_back(self):
        win = self.open_with('iconic')
        win.deiconify.assert_called_once_with()
        win.lift.assert_called_once_with()

    def test_withdrawn_and_normal_windows_only_lift(self):
        for state in ('withdrawn', 'normal'):
            win = self.open_with(state)
            win.deiconify.assert_not_called()
            win.lift.assert_called_once_with()

if __name__ == '__main__':
    unittest.main()
