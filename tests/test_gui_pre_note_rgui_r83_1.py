import cli  # noqa: F401  (import order: avoids circular imports)
""" R83-1 C16 (user 02.01.): the pre-text line 'too long to share (1552 of at most 1000 characters)' showed in the
local window without remote GUI access too and took the height of the input field for nothing. Now it shows only
where the text is shared: always in the remote GUI, locally only while the access is on (the 'rgui' icon green or
orange); it follows the access going on or off. No layout change. Calls MD<n>xxx. Needs xvfb. """
import unittest
from types import SimpleNamespace

from gui.guiMain import pre_share as ps
from gui.guiMain import service_states as ss
from tests.test_gui_pre_share_a12 import TestField
from tests.test_gui_rgui_icon_p173 import TestRguiIcon, status

OFF = ss.rgui_of(status(0, running=False))
ON = ss.rgui_of(status(0))
BUSY = ss.rgui_of(status(1))


class TestWanted(unittest.TestCase):
    def test_local_follows_the_access(self):
        self.assertFalse(ss.pre_note_wanted(True, None))            # no answer yet: grey, no line
        self.assertFalse(ss.pre_note_wanted(True, OFF))
        self.assertTrue(ss.pre_note_wanted(True, ON))
        self.assertTrue(ss.pre_note_wanted(True, BUSY))

    def test_remote_gui_always(self):
        for rg in (None, OFF, ON):
            self.assertTrue(ss.pre_note_wanted(False, rg))

    def test_main_window_hook(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        gui = SimpleNamespace(Alarm_Frame=SimpleNamespace(_rgui_local_win=True, _rgui=OFF))
        self.assertFalse(PoPT_GUI_Main.pre_note_wanted(gui))
        gui.Alarm_Frame._rgui = BUSY
        self.assertTrue(PoPT_GUI_Main.pre_note_wanted(gui))
        gui.Alarm_Frame = SimpleNamespace(_rgui_local_win=False, _rgui=None)
        self.assertTrue(PoPT_GUI_Main.pre_note_wanted(gui))


class TestLine(unittest.TestCase):
    setUp = TestField.setUp

    def mapped(self):
        self.root.update()
        return bool(self.frame._note_lbl.winfo_ismapped())

    def test_local_without_access_no_line_then_on(self):
        rg = {'v': OFF}
        self.gui.pre_note_wanted = lambda: ss.pre_note_wanted(True, rg['v'])
        self.gui.pre_share.too_long = {1: 1552}
        self.frame.pre_note(1, 1552)
        self.assertFalse(self.mapped())
        rg['v'] = ON                                                # the access comes on: the line comes
        self.frame.show_hint_of(1)
        self.assertTrue(self.mapped())
        self.assertIn('1552', self.frame._note_var.get())
        rg['v'] = OFF                                               # and goes again
        self.frame.show_hint_of(1)
        self.assertFalse(self.mapped())

    def test_remote_gui_keeps_the_line(self):
        self.gui.pre_note_wanted = lambda: ss.pre_note_wanted(False, None)
        self.frame.pre_note(1, ps.BAD_CHAR)
        self.assertTrue(self.mapped())


class TestIconSwitch(unittest.TestCase):
    setUp = TestRguiIcon.setUp
    tearDown = TestRguiIcon.tearDown

    def test_refresh_only_when_on_off_changes(self):
        calls = []
        self.frame._main_gui.pre_note_refresh = lambda: calls.append(1)
        self.frame.show_rgui(OFF)
        self.assertEqual(calls, [])                                 # grey before, grey now
        self.frame.show_rgui(ON)
        self.assertEqual(calls, [1])
        self.frame.show_rgui(BUSY)
        self.assertEqual(calls, [1])                                # green -> orange: still on
        self.frame.show_rgui(OFF)
        self.assertEqual(calls, [1, 1])


if __name__ == '__main__':
    unittest.main()
