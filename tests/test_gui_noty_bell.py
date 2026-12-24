import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain
from gui.guiMain.guiMain import PoPT_GUI_Main
from gui_fake_client import FakeUiClient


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
            ui_client=FakeUiClient({3: {'to_call': 'MD2ABC'}, 1: {}} if conn else {}),    # S2: the channel row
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
        fake = SimpleNamespace(_quit=True, ui_client=FakeUiClient({1: {}}))
        with mock.patch.object(guiMain.messagebox, 'askokcancel') as ask:
            PoPT_GUI_Main._noty_bell(fake, 1, 'x')
        ask.assert_not_called()
        self.assertEqual(fake.ui_client.queries, [])

    def test_dialog_switches_channel_on_ok(self):
        fake = SimpleNamespace(
            _quit=False,
            ui_client=FakeUiClient({2: {'to_call': 'MD2ABC'}}),
            main_win=object(),
            switch_channel=mock.Mock(),
            _getTabStr=lambda k: k,
        )
        with mock.patch.object(guiMain.messagebox, 'askokcancel', return_value=True):
            PoPT_GUI_Main._noty_bell(fake, 2, 'x')
        fake.switch_channel.assert_called_once_with(2)

    def test_dialog_names_the_station_without_text(self):
        fake = SimpleNamespace(_quit=False, ui_client=FakeUiClient({2: {'to_call': 'MD2ABC'}}), main_win=object(),
                               switch_channel=mock.Mock(), _getTabStr=lambda k: k)
        with mock.patch.object(guiMain.messagebox, 'askokcancel', return_value=False) as ask:
            PoPT_GUI_Main._noty_bell(fake, 2, '')
        self.assertEqual(ask.call_args[0][1], 'MD2ABC cmd_bell_gui_msg')
        fake.switch_channel.assert_not_called()

    def test_no_connection_no_bell(self):
        fake, after_calls = self._fake_gui(conn=False)
        PoPT_GUI_Main.set_noty_bell_task(fake, (3, 'hello'))
        self.assertEqual(after_calls, [])
        fake.Alarm_Frame.set_Bell_alarm.assert_not_called()


if __name__ == '__main__':
    unittest.main()
