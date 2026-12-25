"""
R63 S2 guiMain (DEV-GUI, plan PLAN_R63_GUIMAIN_S2.md): what the main window no longer reads from the core.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import unittest
from types import SimpleNamespace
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



class TestMainWindowWithoutAprsAis(unittest.TestCase):
    """ R63 step 6: get_AIS_mainGUI() handed out the live APRS-IS object of the core; the user DB overview reads
        the symbols over userdb.symbols (DEV-UserDB), nothing in gui/ calls it """

    def test_gone(self):
        self.assertNotIn('get_AIS_mainGUI', _functions('gui', 'guiMain', 'guiMain.py'))
        for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in (f for f in files if f.endswith('.py')):
                with open(os.path.join(folder, name), encoding='utf-8') as fh:
                    self.assertNotIn('get_AIS_mainGUI', fh.read(), os.path.join(folder, name))


class TestHandlerOnlyInCoreBoot(unittest.TestCase):
    """ R64 S2 step 2: the main window keeps no handler of its own; get_PH_mainGUI() (for the windows of other
        areas not moved yet) gives core_boot's """

    def test_get_ph_from_core_boot(self):
        from gui.guiMain.core_boot import CoreBoot
        from gui.guiMain.guiMain import PoPT_GUI_Main
        core = object()
        win = SimpleNamespace(core_boot=CoreBoot(core))
        self.assertIs(PoPT_GUI_Main.get_PH_mainGUI(win), core)

    def test_who_still_asks_the_live_core(self):
        """ R64: only the windows whose facades are with their owners (KOORDINATION R64 step 3); the route audit
            window takes the statistics over stats.* now, get_hub of the statistics window is gone """
        users = set()
        for folder, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
            for name in (f for f in files if f.endswith('.py')):
                path = os.path.join(folder, name)
                with open(path, encoding='utf-8') as fh:
                    if 'get_PH_mainGUI' in fh.read():
                        users.add(os.path.relpath(path, ROOT).replace(os.sep, '/'))
        # the planner's rules tab (automation.rules_*) no longer takes it (R64)
        self.assertEqual(users, {'gui/guiMain/guiMain.py', 'gui/guiMain/core_boot.py',
                                 'gui/guiMain/guiMain_ToplevelManager.py',       # RoutingWindow (DEV-NetRom)
                                 'gui/converse_win/window.py'})

    def test_no_handler_attribute(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'guiMain.py'), encoding='utf-8') as fh:
            self.assertNotIn('_popt_handler', fh.read())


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



class TestVoiceMenu(unittest.TestCase):
    """ R63 step 4: Set > GL voice menu - the Google voice is offered after sound.state (gtts_ok; before:
        SOUND.is_gTTS() once at build time); GUI-195: its tooltip says the texts go to Google """

    def test_google_entry_follows_gtts_ok(self):
        from gui.guiMain.frames.side_global import GlobalTab
        menu = mock.Mock()
        tab = SimpleNamespace(_root=object())
        for ok, want in ((True, 'normal'), (False, 'disabled')):
            with mock.patch.object(sound_access, 'state', return_value=dict(sound_access.STATE_OFF, gtts_ok=ok)):
                GlobalTab._voice_menu_state(tab, menu)
            menu.entryconfigure.assert_called_with(1, state=want)

    def test_hint_in_every_language(self):
        from fnc.str_fnc import get_strTab
        texts = [get_strTab('gtab_glb_voice_google', lang) for lang in range(11)]
        self.assertTrue(all('Google' in t for t in texts), texts)
        self.assertEqual(len(set(texts)), 11)

    def test_tooltip_and_no_live_sound(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'frames', 'side_global.py'), encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn("self._tr('gtab_glb_voice_google')", src)
        self.assertNotIn('popt_sound', src)
        self.assertIn('postcommand=', src)


if __name__ == '__main__':
    unittest.main()
