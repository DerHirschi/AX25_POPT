import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R46 review of the old windows (PRIO 28), main window parts that run for days:
- system messages went into the monitor without the line limit: with no frames from the core (AXIP/telnet only, a
  dead TNC) the monitor grew without end
- 'open window' only lifted a window that was open already: a minimised one stayed minimised, the click looked dead
  (e.g. the bandwidth plot opening the statistics); withdrawn windows stay as they are
- the window taskers ran in one guard: an error in one window (e.g. the MH window) skipped the windows after it in
  every round; 'prp or dual-port': a busy PRP window skipped the dual-port monitor
- the APRS tracer tab of the MH window (it lives the whole session) showed the state of the first opening"""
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


class TestTaskersApart(unittest.TestCase):
    def test_a_failing_window_does_not_stop_the_others(self):
        broken = mock.Mock()
        broken.tasker.side_effect = RuntimeError('MH broken')
        routing, dama = mock.Mock(), mock.Mock()
        routing.tasker.return_value = True
        dama.tasker.return_value = False
        man = _Manager(mh_window=broken, routingTab_win=routing, dama_diag_win=dama,
                       PRIO_WINDOWS=ToplevelManager.PRIO_WINDOWS)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            ret = ToplevelManager.tasker_prio(man)
        self.assertTrue(ret)
        routing.tasker.assert_called_once_with()
        dama.tasker.assert_called_once_with()
        self.assertTrue(any('mh_window' in r.getMessage() for r in logs.records))

    def test_dual_port_monitor_runs_with_a_busy_prp_window(self):
        prp, dual = mock.Mock(), mock.Mock()
        prp.tasker.return_value = True
        dual.dB_mon_tasker.return_value = False
        man = _Manager(prp_admin_win=prp, dualPortMon_win=dual)
        man._prp_gui_tasker = lambda: ToplevelManager._prp_gui_tasker(man)
        man._dualPort_monitor_task = lambda: ToplevelManager._dualPort_monitor_task(man)
        self.assertTrue(ToplevelManager.tasker_025_sec(man))
        dual.dB_mon_tasker.assert_called_once_with()


class TestTracerRefresh(unittest.TestCase):
    def tracer(self, rows):
        from gui.guiMH.guiAPRS_be_tracer import BeaconTracer
        tr = object.__new__(BeaconTracer)
        tr._tree_data = list(rows)
        tr._update_tree = mock.Mock()
        tr._format_tree_data = lambda: setattr(tr, '_tree_data', list(self.rows))
        return tr

    def test_rebuilds_only_on_new_rows(self):
        self.rows = [(('MD1ABC', '1'), False)]
        tr = self.tracer(self.rows)
        self.assertFalse(tr.refresh())
        tr._update_tree.assert_not_called()
        self.rows = self.rows + [(('MD2ABC', '2'), True)]
        self.assertTrue(tr.refresh())
        tr._update_tree.assert_called_once_with()

    def test_mh_window_refreshes_the_tracer_tab(self):
        import inspect
        from gui.guiMH import guiMH
        src = inspect.getsource(guiMH.MHWin.__init__)
        self.assertIn('2: self._be_tracer.refresh', src)
        self.assertIn('self._be_tracer.refresh()', inspect.getsource(guiMH.MHWin.lift))

if __name__ == '__main__':
    unittest.main()
