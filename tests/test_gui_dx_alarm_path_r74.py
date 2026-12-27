"""Bug 2.127.91 (user via KOORDINATION, R74): the DX alarm icon of the main window did not blink, and opening the MH
list did not reset the alarm. Through the real event path: CoreAPI.set_dxAlarm -> UI event bus -> TkUiCollector ->
GuiAlarmMixin -> AlarmIconFrame (real StatusFrame on Tk, its blink tasker) and back: ToplevelManager.open_MH_win ->
command alarm.reset over the LocalClient -> CoreAPI.set_dxAlarm(False) -> event -> icon off. The remote GUI gets the
alarm events over its network client the same way. Calls MD<n>xxx only. Tk part needs a display."""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.core_api import CoreAPI
from core.ui_port import LocalClient
from gui.gui_classes.guiCL_status_icons import StatusFrame
from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame, STATUS_FRM_CFG
from gui.guiMain.guiMain_AlarmMixin import GuiAlarmMixin
from gui.guiMain.ui_events_tk import TkUiCollector
from test_ui_port_s2_facade import fake_core, tasker_round
from test_gui_net_client_r71 import ADMIN, Base, wait_for
from test_gui_net_api_r66 import PW


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class NowTasker:
    """ the GUI tasker's queue, run at once """

    @staticmethod
    def add_tasker_q(fnc, arg=None, prio=True):
        return fnc() if arg is None else fnc(arg)


class Main(GuiAlarmMixin):
    def __init__(self, client, frame):
        self.ui_client = client
        self.Alarm_Frame = frame
        self._GuiTasker = NowTasker()
        self.setting_dx_alarm, self.setting_sound = Var(True), Var(False)
        self.setting_tracer, self.setting_auto_tracer = Var(False), Var(False)
        self.tabbed_sideFrame, self.tabbed_sideFrame2 = MagicMock(), MagicMock()
        self._tracer_alarm = False

    def get_PH_mainGUI(self):
        raise AssertionError('direct core access')


class TestDxAlarmPath(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        core = self.core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        core.ui_jobs._ensure_worker = lambda *_a: None
        core.get_MH = SimpleNamespace(dx_alarm_trigger=False, last_dx_alarm=0.0)
        core.get_aprs_ais = lambda: None
        core.get_dx_mode = lambda: None
        core.api = CoreAPI(core)
        self.client = LocalClient(core, role='admin')
        self.addCleanup(self.client.close)
        frame = AlarmIconFrame.__new__(AlarmIconFrame)
        frame._status_frame = StatusFrame(tk.Frame(self.root), status_frame_cfg=STATUS_FRM_CFG)
        self.frame = frame
        self.main = Main(self.client, frame)
        self.main.set_dx_alarm()                    # the start: the switch on, the icon active, no alarm
        self.collector = TkUiCollector(self.main, core.ui_events)
        self.icons = frame._status_frame

    def pump(self):
        tasker_round(self.core)
        self.collector.drain()
        tasker_round(self.core)
        self.collector.drain()

    def blinking(self) -> bool:
        return bool(self.icons.get_icon_alarm_state('dx_alarm'))

    def test_core_alarm_makes_the_icon_blink(self):
        self.assertFalse(self.blinking())
        with patch('core.core_api.notify'):
            self.core.api.set_dxAlarm(True)
        self.pump()
        self.assertTrue(self.main.dx_alarm_on)
        self.assertTrue(self.blinking())
        shown = set()
        for _ in range(8):                          # the status bar tasker every 0.25 s
            self.icons.tasker()
            shown.add(self.icons.get_icon_state('dx_alarm'))
        self.assertEqual(shown, {True, False})      # it blinks

    def test_opening_the_mh_list_resets_it(self):
        with patch('core.core_api.notify'):
            self.core.api.set_dxAlarm(True)
        self.core.get_MH.dx_alarm_trigger = True
        self.pump()
        self.assertTrue(self.blinking())
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        tm = ToplevelManager.__new__(ToplevelManager)
        tm._gui_root, tm.mh_window = self.main, None
        with patch('gui.guiMain.guiMain_ToplevelManager._build_window') as build:
            tm.open_MH_win()
        build.assert_called_once()
        self.pump()
        self.assertFalse(self.core.get_MH.dx_alarm_trigger)        # the core's state
        self.assertFalse(self.blinking())                           # the icon
        self.assertFalse(self.main.dx_alarm_on)                     # the side MH marks
        self.assertTrue(self.icons.get_icon_state('dx_alarm'))      # the switch is still on: active, not blinking


class TestDxAlarmRemoteWindow(Base):
    """ the remote window (--remote, R71): its collector reads the events of the network client (RemoteBoot.ui_events)
        - the station's DX alarm makes the icon blink there, opening the MH list there resets it on the station """

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.remote_connect.remote_boot import RemoteBoot
        from gui.remote_connect.session import RemoteSession
        self.core.get_MH = SimpleNamespace(dx_alarm_trigger=False, last_dx_alarm=0.0)
        self.core.get_aprs_ais = lambda: None
        self.core.get_dx_mode = lambda: None
        self.core.api = CoreAPI(self.core)
        self.net = self.client()
        got = []
        self.net.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
        wait_for(self, self.net, lambda: got and self.net.state == 'connected')
        self.assertTrue(got[0][0], got)
        session = RemoteSession(self.net, {'host': '127.0.0.1', 'port': self.port, 'tls': False, 'call': ADMIN},
                                got[0][2])
        self.boot = RemoteBoot(session)
        frame = AlarmIconFrame.__new__(AlarmIconFrame)
        frame._status_frame = StatusFrame(tk.Frame(self.root), status_frame_cfg=STATUS_FRM_CFG)
        self.icons = frame._status_frame
        self.main = Main(self.net, frame)
        self.main.set_dx_alarm()
        events = self.boot.ui_events()
        self.assertIs(events, self.net)                 # the bug: None, no collector in the remote window
        self.collector = TkUiCollector(self.main, events)
        self.addCleanup(self.collector.close)

    def round(self):
        self.boot.core_round()                          # the window's tasker: poll, then the collector
        self.collector.drain()

    def until(self, cond):
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            self.round()
            if cond():
                return
            time.sleep(0.01)
        self.fail('condition not reached')

    def blinking(self) -> bool:
        return bool(self.icons.get_icon_alarm_state('dx_alarm'))

    def test_station_alarm_blinks_and_mh_resets_it(self):
        self.round()
        self.assertFalse(self.blinking())
        with patch('core.core_api.notify'):
            self.core.api.set_dxAlarm(True)             # in the station's core
        self.core.get_MH.dx_alarm_trigger = True
        self.until(self.blinking)
        self.assertTrue(self.main.dx_alarm_on)
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        tm = ToplevelManager.__new__(ToplevelManager)
        tm._gui_root, tm.mh_window = self.main, None
        with patch('gui.guiMain.guiMain_ToplevelManager._build_window'), patch('core.core_api.notify'):
            tm.open_MH_win()                            # alarm.reset over the network client
            self.until(lambda: not self.blinking())
        self.assertFalse(self.core.get_MH.dx_alarm_trigger)
        self.assertFalse(self.main.dx_alarm_on)
        self.assertTrue(self.icons.get_icon_state('dx_alarm'))


if __name__ == '__main__':
    unittest.main()
