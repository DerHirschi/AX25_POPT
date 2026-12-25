"""
R63 S2 guiMain (DEV-GUI, plan PLAN_R63_GUIMAIN_S2.md): what the main window no longer reads from the core.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from unittest import mock

from gui.guiMain import sound_access

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _functions(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


class TestMainWindowWithoutGetConn(unittest.TestCase):
    """ R63 step 1: get_conn() read the live connections of the handler; nothing in gui/ called it """

    def test_gone(self):
        names = _functions('gui', 'guiMain', 'guiMain.py')
        self.assertNotIn('get_conn', names)
        self.assertIn('get_ch_var', names)



class TestTaskerAsksSoundState(unittest.TestCase):
    """ R63 step 3: the 1 s tasker plans the rx beep and the speech buffer after the snapshot sound.state
        (before: SOUND.master_sound_on / master_sprech_on of the live singleton) """

    def planned(self, st):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        tasker = GuiTasker.__new__(GuiTasker)
        tasker._gui_root = mock.MagicMock()
        tasker._non_non_prio_task_timer = 0
        tasker._parm_non_non_prio_task_timer = 1
        got = []
        tasker.add_tasker_q = lambda fnc, arg=None, prio=True: got.append(fnc)
        with mock.patch.object(sound_access, 'state', return_value=st) as state:
            self.assertTrue(tasker._tasker_1_sec())
        state.assert_called_once_with(tasker._gui_root)
        root = tasker._gui_root
        return [n for n, f in (('beep', root.rx_beep_sound), ('speech', root.check_sprech_ch_buf)) if f in got]

    def test_by_the_state(self):
        off = dict(sound_access.STATE_OFF)
        self.assertEqual(self.planned(off), [])
        self.assertEqual(self.planned(dict(off, sound_on=True)), ['beep'])
        self.assertEqual(self.planned(dict(off, sound_on=True, speech_on=True)), ['beep', 'speech'])

    def test_no_live_sound(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'guiMain_Tasker.py'), encoding='utf-8') as fh:
            self.assertNotIn('popt_sound', fh.read())


if __name__ == '__main__':
    unittest.main()
