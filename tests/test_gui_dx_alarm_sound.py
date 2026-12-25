import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-29 (user N16): the DX alarm rings with the existing sound switch - at most every DX_SOUND_MIN_GAP s,
at once again after acknowledging, never with the sound switch or the DX alarm off."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain_AlarmMixin as am


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _Win(am.GuiAlarmMixin):
    def __init__(self, sound=True, dx=True):
        self.setting_sound = _Var(sound)
        self.setting_dx_alarm = _Var(dx)
        self.Alarm_Frame = mock.MagicMock()
        self.tabbed_sideFrame = mock.MagicMock()
        self.tabbed_sideFrame2 = mock.MagicMock()


class TestDxSound(unittest.TestCase):
    def run_alarms(self, win, times, ack_after=None):
        clock = SimpleNamespace(t=0.0)
        with mock.patch.object(am.sound_access, 'cue') as cue, mock.patch.object(am.time, 'time', lambda: clock.t):
            for i, t in enumerate(times):
                clock.t = t
                win.dx_alarm_task()
                if ack_after is not None and i == ack_after:
                    win.reset_dx_alarm_task()
            self.assertEqual({c.args for c in cue.call_args_list} - {(win, am.sound_access.CUE_BELL)}, set())
            return cue.call_count

    def test_series_rings_once_per_gap(self):
        self.assertEqual(self.run_alarms(_Win(), [1000, 1005, 1030, 1059]), 1)
        self.assertEqual(self.run_alarms(_Win(), [1000, 1005, 1061]), 2)

    def test_after_acknowledge_rings_at_once(self):
        self.assertEqual(self.run_alarms(_Win(), [1000, 1005], ack_after=0), 2)

    def test_switches_off(self):
        self.assertEqual(self.run_alarms(_Win(sound=False), [1000, 2000]), 0)
        win = _Win(dx=False)
        self.assertEqual(self.run_alarms(win, [1000]), 0)
        win.Alarm_Frame.set_dxAlarm.assert_not_called()


if __name__ == '__main__':
    unittest.main()
