"""Bug 2.127.91 (user via KOORDINATION, R74), local window: from a real MH frame to the blinking DX alarm icon, with
the user's alarm settings (new call on, distance 10 km direct only, last seen 30 d, rare on, port 0, auto reset
10 min, alarm_v2). Real ax25MHList.MH (station alarm R41), real CoreAPI and UI event bus, the window's TkUiCollector,
GuiAlarmMixin and a real StatusFrame. The frame comes from a receive thread, as on air. Calls MD<n>xxx only. Needs a
display."""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import time
import tkinter as tk
import unittest
from collections import deque
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25MHList, mh_ui_port  # noqa: F401  (mh.* commands)
from ax25.ax25_util.ax25Statistics import MH
from core.core_api import CoreAPI
from gui.gui_classes.guiCL_status_icons import StatusFrame
from gui.guiMain.frames.guiMain_AlarmFrame import STATUS_FRM_CFG
from gui.guiMain.ui_events_tk import TkUiCollector
from stat_fake import frame
from test_gui_dx_alarm_path_r74 import Main
from test_ui_port_s2_facade import fake_core, tasker_round
from core.ui_port import LocalClient

USER_CFG = {'parm_new_call_alarm': True, 'parm_distance_alarm': 10, 'parm_distance_direct_only': True,
            'parm_lastseen_alarm': 30, 'parm_alarm_ports': [0], 'parm_alarm_auto_reset_min': 10,
            'parm_rare_alarm': True, 'parm_rare_days': 2, 'parm_rare_window': 30, 'parm_unknown_alarm': False,
            'parm_alarm_per_call_h': 6, 'parm_alarm_flood_h': 20}


def user_mh(core):
    mh = MH.__new__(MH)
    mh._MH_db = {}
    mh._short_MH = deque([], maxlen=40)
    for key, value in USER_CFG.items():
        setattr(mh, key, value)
    mh._own_bases = (time.monotonic() + 10 ** 6, frozenset({'MD0ZZZ'}))
    mh._port_handler = core
    mh._dx_alarm_hist = []
    mh.dx_alarm_perma_hist = {}
    mh.dx_alarm_trigger = False
    mh.last_dx_alarm = 0.0
    mh._dx_notified = 0.0
    return mh


class TestDxAlarmFromMh(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        for name in ('USER_DB', 'LOG_BOOK'):
            p = patch.object(ax25MHList, name, MagicMock())
            p.start()
            self.addCleanup(p.stop)
        ax25MHList.USER_DB.get_entry.return_value = SimpleNamespace(Distance=-1.0, LOC='')
        core = self.core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        core.ui_jobs._ensure_worker = lambda *_a: None
        core.get_aprs_ais = lambda: None
        core.get_dx_mode = lambda: None
        self.mh = core.get_MH = user_mh(core)
        core.get_mh = lambda: self.mh
        core.api = CoreAPI(core)
        self.client = LocalClient(core, role='admin')
        self.addCleanup(self.client.close)
        self.icons = StatusFrame(tk.Frame(self.root), status_frame_cfg=STATUS_FRM_CFG)
        alarm_frame = SimpleNamespace(set_dxAlarm=lambda on=True: self.icons.set_icon_alarm_state('dx_alarm', on),
                                      set_dxAlarm_active=self._active)
        self.main = Main(self.client, alarm_frame)
        self.main.set_dx_alarm()
        self.collector = TkUiCollector(self.main, core.ui_events)

    def _active(self, on=True):
        self.icons.set_icon_alarm_state('dx_alarm', False)
        self.icons.set_icon_state('dx_alarm', on)

    def rx_in_thread(self, call, port_id=0):
        f = frame(from_call=call)
        f['rx_time'] = datetime.now()
        th = threading.Thread(target=self.mh.process_frame,
                              args=({'port_id': port_id, 'primary_port_id': -1, 'ax_frame': f},), name='rx')
        with patch('core.core_api.notify'):
            th.start()
            th.join(5)

    def pump(self):
        for _ in range(2):
            tasker_round(self.core)
            self.collector.drain()

    def blinking(self):
        return bool(self.icons.get_icon_alarm_state('dx_alarm'))

    def test_new_station_on_port_0_blinks(self):
        self.rx_in_thread('MD2NEW')
        self.assertTrue(self.mh.is_dx_alarm_f_call('MD2NEW'))       # the green mark in the MH list
        self.assertTrue(self.mh.dx_alarm_trigger)
        self.pump()
        self.assertTrue(self.blinking())
        self.assertTrue(self.main.dx_alarm_on)

    def test_other_port_no_alarm(self):
        self.rx_in_thread('MD3NEW', port_id=1)
        self.pump()
        self.assertFalse(self.blinking())

    def test_auto_reset_after_10_min_stops_the_blink(self):
        self.rx_in_thread('MD2NEW')
        self.pump()
        self.assertTrue(self.blinking())
        self.mh.last_dx_alarm -= 10 * 60 + 1
        with patch('core.core_api.notify'):
            self.assertTrue(self.mh.dx_alarm_timeout_task())
        self.pump()
        self.assertFalse(self.blinking())
        self.assertTrue(self.mh.is_dx_alarm_f_call('MD2NEW'))       # the mark stays until the MH window


    def mh_window(self):
        from gui.guiMH.guiMH import MHWin
        from gui.guiMH.mh_facade import FacadeMH
        win = MHWin.__new__(MHWin)
        win._withdrawn, win._root_win = False, self.main
        win.withdraw = lambda: None
        win._mh = FacadeMH(self.client)
        return win

    def alarm_then_open(self):
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        self.rx_in_thread('MD2NEW')
        self.pump()
        tm = ToplevelManager.__new__(ToplevelManager)
        tm._gui_root, tm.mh_window = self.main, None
        with patch('gui.guiMain.guiMain_ToplevelManager._build_window'), patch('core.core_api.notify'):
            tm.open_MH_win()
            self.pump()
        self.assertFalse(self.blinking())                           # opening: the alarm is off
        self.assertTrue(self.mh.is_dx_alarm_f_call('MD2NEW'))       # the marks stay while the window is open

    def test_closing_the_mh_window_clears_the_marks(self):
        self.alarm_then_open()
        win = self.mh_window()
        win._on_close()
        self.pump()
        self.assertFalse(self.mh.is_dx_alarm_f_call('MD2NEW'))      # the bug: the green rows stayed for good
        self.assertEqual(self.mh._dx_alarm_hist, [])
        self.assertTrue(self.mh.dx_alarm_perma_hist)                # the alarm history (tab DX alarm) stays
        win._on_close()                                             # hidden already: nothing again
        self.rx_in_thread('MD4NEW')                                 # a new alarm after that works as before
        self.pump()
        self.assertTrue(self.blinking())

    def test_marks_kept_when_popt_ends_and_in_a_remote_window(self):
        self.alarm_then_open()
        self.main._quit = True
        self.mh_window()._on_close()
        self.pump()
        self.assertTrue(self.mh.is_dx_alarm_f_call('MD2NEW'))
        self.main._quit = False
        win = self.mh_window()
        win._mh = MagicMock()
        with patch('gui.guiMain.ui_access.remote', return_value=True):
            win._on_close()
        win._mh.reset_dx_alarm_his.assert_not_called()


if __name__ == '__main__':
    unittest.main()
