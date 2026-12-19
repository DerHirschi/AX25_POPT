import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain
from gui.guiMain.guiMain import PoPT_GUI_Main


class _Var:
    def __init__(self, v):
        self._v = v

    def get(self):
        return self._v


class TestNotyBell(unittest.TestCase):
    """ The bell dialog must run in the Tk thread (after()), never in its own thread. """

    def _fake_gui(self, bell_on=True, conn=True):
        after_calls = []
        fake = SimpleNamespace(
            get_conn=lambda ch_id: SimpleNamespace(to_call_str='TEST-1') if conn else None,
            Alarm_Frame=mock.Mock(),
            setting_noty_bell=_Var(bell_on),
            setting_sound=_Var(False),
            main_win=SimpleNamespace(after=lambda *a: after_calls.append(a)),
            add_thread_gc=mock.Mock(side_effect=AssertionError('no thread expected')),
            _quit=False,
        )
        fake._noty_bell = lambda *a: None
        return fake, after_calls

    def test_dialog_scheduled_in_tk_thread(self):
        fake, after_calls = self._fake_gui()
        threads_before = threading.active_count()
        PoPT_GUI_Main.set_noty_bell_task(fake, (3, 'hello'))
        self.assertEqual(threading.active_count(), threads_before)
        self.assertEqual(len(after_calls), 1)
        delay, fnc, ch_id, msg = after_calls[0]
        self.assertEqual((delay, ch_id, msg), (0, 3, 'hello'))
        self.assertIs(fnc, fake._noty_bell)
        fake.Alarm_Frame.set_Bell_alarm.assert_called_once_with()

    def test_bell_off_no_dialog(self):
        fake, after_calls = self._fake_gui(bell_on=False)
        PoPT_GUI_Main.set_noty_bell_task(fake, (1, ''))
        self.assertEqual(after_calls, [])

    def test_no_dialog_after_quit(self):
        fake = SimpleNamespace(_quit=True, get_conn=mock.Mock())
        with mock.patch.object(guiMain.messagebox, 'askokcancel') as ask:
            PoPT_GUI_Main._noty_bell(fake, 1, 'x')
        ask.assert_not_called()
        fake.get_conn.assert_not_called()

    def test_dialog_switches_channel_on_ok(self):
        fake = SimpleNamespace(
            _quit=False,
            get_conn=lambda ch_id: SimpleNamespace(to_call_str='TEST-1'),
            main_win=object(),
            switch_channel=mock.Mock(),
            _getTabStr=lambda k: k,
        )
        with mock.patch.object(guiMain.messagebox, 'askokcancel', return_value=True):
            PoPT_GUI_Main._noty_bell(fake, 2, 'x')
        fake.switch_channel.assert_called_once_with(2)


if __name__ == '__main__':
    unittest.main()
