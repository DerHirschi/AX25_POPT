import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R46 review of the old windows (PRIO 28), main window parts that run for days:
- system messages went into the monitor without the line limit: with no frames from the core (AXIP/telnet only, a
  dead TNC) the monitor grew without end
- 'open window' only lifted a window that was open already: a minimised one stayed minimised, the click looked dead
  (e.g. the bandwidth plot opening the statistics); withdrawn windows stay as they are
- the window taskers ran in one guard: an error in one window (e.g. the MH window) skipped the windows after it in
  every round; 'prp or dual-port': a busy PRP window skipped the dual-port monitor
- the APRS tracer tab of the MH window (it lives the whole session) showed the state of the first opening
- port group monitor: a tab not shown collects up to 10000 frame pairs; at the switch all were formatted in one tick
  (the GUI froze) - now DP_CHUNK pairs per tick
- MH map: the marker offsets (_jitter) kept one entry per call ever heard; a failed open left the map threads
  (not daemon) running"""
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

    @staticmethod
    def module_hidden(_win_key, _kind='window'):
        return False        # N131 M1: every GUI module shown ('all'), as in the real manager by default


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
        src = inspect.getsource(guiMH.MHWin._build)
        self.assertIn('2: self._be_tracer.refresh', src)
        self.assertIn('self._be_tracer.refresh()', inspect.getsource(guiMH.MHWin.lift))


class TestDualPortChunks(TkCase):
    def test_a_full_buffer_is_drawn_in_chunks(self):
        from gui import guiDualPortMon as dp
        from tests.fake_ui_client import FakeUiClient
        pairs = [({'tx': False, 'raw': str(i), 'time': None, 'mod': 8}, None) for i in range(1000)]   # compact
        # Fern-GUI S2: the whole ring arrives at once from the stream query (a tab that was not shown)
        ui = FakeUiClient(queries={'dualport_monitor': lambda port_id, since: {
            'seq': len(pairs), 'dropped': 0, 'more': False, 'entries': tuple(pairs[since:])}})
        fake = SimpleNamespace(_ui=ui, port_id=1, _sec_port_id=2, _since=0, _pending=[],
                               _primPort_text=tk.Text(self.root), _secPort_text=tk.Text(self.root),
                               _aprs_dec_var=SimpleNamespace(get=lambda: False),
                               _scroller=mock.Mock(at_end=lambda: True),
                               _cfg_owner=None)     # as __init__ sets it (R57 S2: the config through the mirror)
        fake._get_mon_buf = lambda: dp.DP_MonitorTab._get_mon_buf(fake)
        fake._limit_lines = dp.DP_MonitorTab._limit_lines
        lines = lambda: int(fake._primPort_text.index('end-1c').split('.')[0]) - 1
        with mock.patch.object(dp, 'monitor_frame_inp', lambda frame, conf: f"frame {frame['n']}\n"), \
                mock.patch.object(dp, 'decode_side', lambda side: {'n': int(side['raw'])}), \
                mock.patch.object(dp.POPT_CFG, 'get_port_CFG_fm_id', lambda _pid: {}):
            dp.DP_MonitorTab._init_text_fm_buf(fake)
            self.assertEqual(lines(), dp.DP_CHUNK)                  # one tick: one chunk, not 1000 pairs
            self.assertEqual(len(fake._pending), 1000 - dp.DP_CHUNK)
            for _ in range(5):
                dp.DP_MonitorTab._init_text_fm_buf(fake)
        self.assertEqual(lines(), 1000)
        self.assertEqual(fake._pending, [])
        self.assertEqual(fake._primPort_text.get('1000.0', '1000.end'), 'frame 999')     # order kept


class TestMHWindow(unittest.TestCase):
    def bare_mh(self, calls, jitter):
        from gui.guiMH.guiMH import MHWin
        win = object.__new__(MHWin)
        entries = {c: SimpleNamespace(own_call=c, port_id=1) for c in calls}
        win.get_mh = lambda: SimpleNamespace(get_sort_mh_entry=lambda flag_str, reverse: entries)
        win._location = lambda c: (50.0, 8.0)          # Fern-S2: from the mh.list row
        win._port_filter_var = SimpleNamespace(get=lambda: '')
        win._jitter = dict(jitter)
        win._markers = {}
        win._get_station_icon = lambda c: None
        win._map_widget = mock.Mock()
        return win

    def test_marker_offsets_are_bounded(self):
        from gui.guiMH import guiMH
        old = {f'MD{i}OLD': (0.0, 0.0) for i in range(guiMH.JITTER_MAX + 5)}
        win = self.bare_mh(['MD1ABC', 'MD2ABC'], old)
        win._update_map()
        self.assertEqual(sorted(win._jitter), ['MD1ABC', 'MD2ABC'])
        offsets = dict(win._jitter)
        win._update_map()
        self.assertEqual(win._jitter, offsets)          # the shown calls keep their offset (no jumping)

    def test_failed_open_stops_the_map(self):
        from gui.guiMH.guiMH import MHWin
        win = object.__new__(MHWin)
        win._map_widget = mock.Mock()
        with mock.patch('tkinter.Toplevel.destroy') as destroy:
            MHWin._abort_open(win)
        win._map_widget.destroy.assert_called_once_with()
        destroy.assert_called_once_with(win)
        self.assertTrue(win.is_destroyed)

    def test_open_calls_abort_on_error(self):
        from gui.guiMH import guiMH
        with mock.patch.object(guiMH.PoPTToplevel, '__init__', lambda *a, **k: None), \
                mock.patch.object(guiMH.MHWin, '_build', side_effect=RuntimeError('broken')), \
                mock.patch.object(guiMH.MHWin, '_abort_open') as abort:
            with self.assertRaises(RuntimeError):
                guiMH.MHWin(mock.Mock())
        abort.assert_called_once_with()

if __name__ == '__main__':
    unittest.main()
