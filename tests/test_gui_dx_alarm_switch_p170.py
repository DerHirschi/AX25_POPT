import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 170 (CORE>GUI-53): the DX alarm switch of the main window (side frame Global, MH window) is the station's -
mh_cfg.parm_dx_alarm_on in the core (DEV-Core 97e211a64), no longer the GUI's own gui_cfg_dx_alarm.
Read over the mirror (area mh_cfg, locally and in the remote GUI alike), set locally with mh.set_alarm_cfg, in the
remote GUI with cfg.set of the area (mh.set_alarm_cfg is local only); refused, the switch shows the station's value
again; changed elsewhere, the switches follow. gui_cfg_dx_alarm is not written any more (the core's migration
reads it once). Calls MD<n>xxx."""
import inspect
import threading
import unittest
from types import MappingProxyType, SimpleNamespace as NS
from unittest import mock

from gui.guiMain import dx_alarm_switch as sw


class Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Mirror:
    def __init__(self, area, fail=None):
        self.area, self.fail, self.sets = area, fail, []

    def get_CFG_MH(self):
        if self.fail:
            raise self.fail
        return self.area

    def set(self, area, value):
        self.sets.append((area, value))
        return 7


def patched(mirror, origin='local', called=None, job=5):
    calls = called if called is not None else []
    return (mock.patch.object(sw, 'mirror_of', return_value=mirror),
            mock.patch.object(sw, 'client_of', return_value=NS(origin=origin)),
            mock.patch.object(sw, 'core_call', side_effect=lambda owner, name, **a: calls.append((name, a)) or job))


class TestSwitchModel(unittest.TestCase):
    def run_with(self, mirror, fnc, origin='local', called=None, job=5):
        a, b, c = patched(mirror, origin, called, job)
        with a, b, c:
            return fnc()

    def test_read_frozen_area_missing_key_on(self):
        frozen = MappingProxyType({'parm_dx_alarm_on': False, 'parm_distance_alarm': 50})
        self.assertIs(self.run_with(Mirror(frozen), lambda: sw.read(None)), False)
        self.assertIs(self.run_with(Mirror(MappingProxyType({})), lambda: sw.read(None)), True)    # factory: on
        self.assertIsNone(self.run_with(Mirror(None, fail=KeyError('not read')), lambda: sw.read(None)))
        self.assertIsNone(self.run_with(Mirror(None), lambda: sw.read(None)))

    def test_write_locally_over_mh_set_alarm_cfg(self):
        mirror, calls = Mirror(MappingProxyType({})), []
        self.assertTrue(self.run_with(mirror, lambda: sw.write(None, False), called=calls))
        self.assertEqual(calls, [('mh.set_alarm_cfg', {'cfg': {'parm_dx_alarm_on': False}})])
        self.assertEqual(mirror.sets, [])
        self.assertFalse(self.run_with(mirror, lambda: sw.write(None, True), job=0))           # refused

    def test_write_remote_over_the_area(self):
        frozen = MappingProxyType({'parm_dx_alarm_on': True, 'parm_alarm_ports': (1, 2)})
        mirror, calls = Mirror(frozen), []
        self.assertTrue(self.run_with(mirror, lambda: sw.write(None, False), origin='net', called=calls))
        self.assertEqual(calls, [])                                                # local only there
        self.assertEqual(mirror.sets, [('mh_cfg', {'parm_dx_alarm_on': False, 'parm_alarm_ports': [1, 2]})])
        self.assertIsInstance(mirror.sets[0][1], dict)                             # thawed, the rest kept

    def test_write_remote_refused(self):
        mirror = Mirror(MappingProxyType({}))
        mirror.set = mock.Mock(side_effect=RuntimeError('needs role admin'))
        self.assertFalse(self.run_with(mirror, lambda: sw.write(None, False), origin='net'))
        self.assertFalse(self.run_with(Mirror(None), lambda: sw.write(None, False), origin='net'))  # no copy


class TestMainWindowSwitch(unittest.TestCase):
    """ the mixin's switch with the alarm bar and the auto tracer """
    def win(self, on=True):
        from gui.guiMain.guiMain_AlarmMixin import GuiAlarmMixin as AlarmMixin
        shown = []
        win = NS(setting_dx_alarm=Var(on), setting_auto_tracer=Var(True), set_auto_tracer=lambda: None,
                 Alarm_Frame=NS(set_dxAlarm_active=shown.append))
        for name in ('set_dx_alarm', 'sync_dx_alarm', '_show_dx_alarm'):
            setattr(win, name, getattr(AlarmMixin, name).__get__(win))
        return win, shown

    def test_switch_off_goes_to_the_core(self):
        win, shown = self.win(on=False)
        with mock.patch.object(sw, 'write', return_value=True) as write:
            win.set_dx_alarm()
        write.assert_called_once_with(win, False)
        self.assertEqual(shown, [False])
        self.assertFalse(win.setting_auto_tracer.get())                            # as before: auto tracer off

    def test_refused_shows_the_station_value_again(self):
        win, shown = self.win(on=False)
        with mock.patch.object(sw, 'write', return_value=False), mock.patch.object(sw, 'read', return_value=True):
            win.set_dx_alarm()
        self.assertTrue(win.setting_dx_alarm.get())
        self.assertEqual(shown, [True])

    def test_follows_a_change_elsewhere_tk_only_on_a_change(self):
        win, shown = self.win(on=True)
        with mock.patch.object(sw, 'read', return_value=True):
            win.sync_dx_alarm()
        self.assertEqual(shown, [])
        with mock.patch.object(sw, 'read', return_value=False):
            win.sync_dx_alarm()
        self.assertEqual((win.setting_dx_alarm.get(), shown), (False, [False]))
        with mock.patch.object(sw, 'read', return_value=None):                    # unreadable: stays
            win.sync_dx_alarm()
        self.assertEqual(shown, [False])

    def test_alarm_bar_asks_every_second(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        src = inspect.getsource(AlarmIconFrame.statusbar_tasker)
        self.assertIn('self._sync_dx_alarm()', src)
        bar = NS(_main_gui=NS(sync_dx_alarm=mock.Mock(side_effect=RuntimeError('x'))))
        AlarmIconFrame._sync_dx_alarm(bar)                                         # never breaks the bar


class TestGuiCfgNotWritten(unittest.TestCase):
    def test_save_and_load(self):
        try:
            from gui.guiMain.guiMain import PoPT_GUI_Main
        except ImportError as ex:           # aprslib and friends: the test hosts have them
            self.skipTest(f'main window not importable here: {ex}')
        src = inspect.getsource(PoPT_GUI_Main)
        self.assertNotIn("guiCfg['gui_cfg_dx_alarm']", src)                        # not written any more
        self.assertIn('dx_alarm_switch.read(self)', src)                           # loaded from the station


class TestRealClient(unittest.TestCase):
    """ mh.set_alarm_cfg over the real LocalClient reaches the MH list with the key (core 97e211a64) """
    def test_command_reaches_the_mh_list(self):
        import ax25.ax25_util.mh_ui_port  # noqa: F401  (registers mh.*)
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core, tasker_round
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        got = []
        core.get_mh = lambda: NS(set_alarm_cfg=lambda cfg: got.append(cfg) or True,
                                 get_alarm_cfg=lambda: {'parm_dx_alarm_on': True},
                                 output_sort_entr=lambda *_a, **_k: [])           # the snapshot mh_recent
        client = LocalClient(core, role='admin')
        self.addCleanup(client.close)
        owner = NS(ui_client=client)
        with mock.patch.object(sw, 'client_of', return_value=client), \
                mock.patch('gui.guiMain.ui_access.main_of', return_value=owner):
            self.assertTrue(sw.write(owner, False))
        for _ in range(5):
            tasker_round(core)
            if got:
                break
        self.assertEqual(got, [{'parm_dx_alarm_on': False}])


if __name__ == '__main__':
    unittest.main()
