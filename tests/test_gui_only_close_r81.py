import cli  # noqa: F401  (import order: avoids circular imports)
""" R81 'close GUI only' (user order, PLAN-HEADLESS>GUI-18/19): the window goes, the core runs on. The menu entry
next to Quit (missing in a remote GUI and without a value, greyed with its reason), close_gui_only() (asks, no port
block, no close_popt, no end of the sound), the GUI tasker's end without waiting for the core and the hand-over
core_boot.hand_core_over() (the core's gui_detached) before the Tk root goes; built and closed twice with a real
core without a leak. """
import json
import os
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import core_boot as cb
from log_assert import assert_no_logs
from gui.guiMain import menubar_model as mb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HAS_DISPLAY = bool(os.environ.get('DISPLAY'))


class TestMenuModel(unittest.TestCase):
    def test_next_to_quit_only_in_the_window_of_this_station(self):
        file_menu = dict(mb.MENUBAR)['connections']
        actions = [item[1] for item in file_menu if item is not mb.SEP]
        self.assertEqual(actions[actions.index('quit') - 2:actions.index('quit')], [mb.GUI_ONLY, mb.RESTART])
        self.assertTrue(mb.for_window(mb.GUI_ONLY, False))
        self.assertFalse(mb.for_window(mb.GUI_ONLY, True))          # remote GUI: missing

    def test_texts_in_11_languages(self):
        from fnc.str_fnc import get_strTab
        for key in ('gui_only_quit', 'gui_only_off_no_console', 'gui_only_off_no_prompt', 'gui_only_ask_title',
                    'gui_only_ask_text'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
            self.assertEqual(len(set(texts[2:])), 9, key)          # the 9 translations differ from each other


@unittest.skipUnless(HAS_DISPLAY, 'needs a display (xvfb)')
class TestMenuEntry(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def entry(self, value):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        from fnc.str_fnc import get_strTab
        utils = GuiUtilities.__new__(GuiUtilities)
        utils._root_cl = SimpleNamespace(gui_only=value)
        utils._getTabStr = lambda key: get_strTab(key, 1)
        menu = tk.Menu(self.root, tearoff=False)
        GuiUtilities._add_gui_only_entry(utils, menu, lambda: None)
        if menu.index('end') is None:
            return None
        return menu.entrycget(0, 'label'), menu.entrycget(0, 'state')

    def test_active_greyed(self):
        self.assertEqual(self.entry(None), ('Close GUI only (no console)', 'disabled'))     # no console loop
        self.assertEqual(self.entry(mock.Mock()), ('Close GUI only (no console)', 'disabled'))
        self.assertEqual(self.entry('ok'), ('Close GUI only', 'normal'))
        self.assertEqual(self.entry('no_console'), ('Close GUI only (no console)', 'disabled'))
        self.assertEqual(self.entry('no_prompt'), ('Close GUI only (--no-prompt)', 'disabled'))


class FakeMain:
    """ the parts of PoPT_GUI_Main close_gui_only touches """
    def __init__(self, gui_only='ok'):
        self.gui_only, self.gui_only_closed, self._gui_only_closing, self._quit = gui_only, False, False, False
        self._logTag = 'GUI: '
        self.main_win = object()
        self._GuiTasker = SimpleNamespace(quit=False)
        self.done = []
        self.dw_monitor = SimpleNamespace(stop=lambda: self.done.append('dw_stop'))
        self.toplevel_manager = SimpleNamespace(destroy_win=lambda: self.done.append('windows'))
        self.save_all_data = lambda: self.done.append('save')
        self.splash = SimpleNamespace(close=lambda: self.done.append('splash_off'))
        self.core_boot = mock.Mock()
        self._block_ports_for_closing = lambda: self.done.append('block_ports')


class TestCloseGuiOnly(unittest.TestCase):
    def close(self, main, answer=True):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        asked = []
        result = PoPT_GUI_Main.close_gui_only(main, ask=lambda title, text, parent: asked.append(title) or answer)
        return result, asked

    def test_yes_the_window_goes_the_core_stays(self):
        main = FakeMain()
        result, asked = self.close(main)
        self.assertTrue(result)
        self.assertEqual(len(asked), 1)
        self.assertEqual(main.done, ['dw_stop', 'windows', 'splash_off', 'save'])
        self.assertTrue(main.gui_only_closed and main._gui_only_closing and main._quit and main._GuiTasker.quit)
        self.assertEqual(main.core_boot.mock_calls, [])          # no close_core, no close_sound, no port block

    def test_no_nothing_happens(self):
        main = FakeMain()
        self.assertEqual(self.close(main, answer=False)[0], False)
        self.assertEqual(main.done, [])
        self.assertFalse(main.gui_only_closed or main._quit)

    def test_not_offered_or_greyed_or_closing_already(self):
        for main in (FakeMain(None), FakeMain('no_console')):
            self.assertEqual(self.close(main), (False, []))
        main = FakeMain()
        main._quit = True
        self.assertEqual(self.close(main), (False, []))

    def test_a_failing_step_closes_anyway(self):
        main = FakeMain()

        def fails():
            raise RuntimeError('half gone')
        main.toplevel_manager = SimpleNamespace(destroy_win=fails)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(self.close(main)[0])
        self.assertEqual(main.done, ['dw_stop', 'splash_off', 'save'])


class TestTaskerEnd(unittest.TestCase):
    def tasker(self, gui_only):
        from gui.guiMain.guiMain_Tasker import GuiTasker
        order = []
        tasker = GuiTasker.__new__(GuiTasker)
        tasker._logTag = 'GUI-Tasker: '
        tasker._core_boot = SimpleNamespace(ended=lambda: order.append('ended?') or False,
                                            hand_core_over=lambda: order.append('gui_detached'))
        tasker._thread_gc = SimpleNamespace(buffer_get=[])
        tasker._gui_root = SimpleNamespace(_gui_only_closing=gui_only, ui_collector=None,
                                           close_ui_client=lambda: order.append('client'))
        tasker._gui_main_win = SimpleNamespace(quit=lambda: order.append('quit'),
                                               destroy=lambda: order.append('destroy'))
        tasker._tk_gc = SimpleNamespace(release=lambda: order.append('tk_gc'))
        tasker._cancel_pending_after = lambda: order.append('after_cancel')
        tasker._drop_tcl_commands = lambda: order.append('tcl_commands')
        return tasker, order

    def test_gui_only_hands_the_core_over_before_tk_goes(self):
        tasker, order = self.tasker(True)
        self.assertTrue(tasker._tasker_quit())
        self.assertEqual(order, ['client', 'gui_detached', 'after_cancel', 'quit', 'destroy', 'tcl_commands', 'tk_gc'])

    def test_a_full_quit_waits_for_the_core_and_hands_nothing(self):
        tasker, order = self.tasker(False)
        self.assertFalse(tasker._tasker_quit())                 # close_popt not done yet
        self.assertEqual(order, ['ended?'])


@unittest.skipUnless(HAS_DISPLAY, 'needs a display (xvfb)')
class TestTclLetsGo(unittest.TestCase):
    """ the process goes on: Tcl must not keep the old window's callbacks (and with them the window) """
    def test_after_jobs_and_callbacks_go(self):
        import gc
        from gui.guiMain.guiMain_Tasker import GuiTasker
        root = tk.Tk()
        root.withdraw()
        tasker = GuiTasker.__new__(GuiTasker)
        tasker._logTag = 'GUI-Tasker: '
        tasker._gui_main_win = root
        var = tk.StringVar(root)
        var.trace_add('write', lambda *_a: None)
        tk.Button(root, command=lambda: None)
        root.after(60000, lambda: None)
        self.assertEqual(tasker._cancel_pending_after(), 1)
        self.assertEqual(root.tk.splitlist(root.tk.call('after', 'info')), ())
        root.destroy()
        self.assertGreaterEqual(tasker._drop_tcl_commands(), 1)
        left = [n for n in root.tk.splitlist(root.tk.call('info', 'commands')) if n[:1].isdigit()]
        self.assertEqual(left, [])
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            del var                                 # its __del__ does not delete the command a second time
            gc.collect()


class TestCoreBoot(unittest.TestCase):
    def test_remote_boot_has_nothing_to_hand_over(self):
        """ the remote window: same methods as CoreBoot (test_gui_remote_connect_r71), no core in its process """
        from gui.remote_connect.remote_boot import RemoteBoot
        self.assertFalse(RemoteBoot.hand_core_over(RemoteBoot.__new__(RemoteBoot)))

    def test_gui_detached_passes_on(self):
        handler = mock.Mock(spec=['gui_detached'])
        self.assertTrue(cb.CoreBoot(handler).hand_core_over())
        handler.gui_detached.assert_called_once_with()
        self.assertIn('gui_detached', cb.BOOT_NAMES)

    def test_a_core_without_it(self):
        self.assertFalse(cb.CoreBoot(SimpleNamespace()).hand_core_over())


def _work_dir(base: str) -> str:
    """ a fresh PoPT folder: the code by link, data/ new with help, image and sound only (as PRIO 176) """
    work = os.path.join(base, 'w')
    os.makedirs(os.path.join(work, 'data'))
    for entry in os.listdir(ROOT):
        if entry not in ('data', '.git') and not entry.startswith('.'):
            os.symlink(os.path.join(ROOT, entry), os.path.join(work, entry))
    for sub in ('help', 'image', 'sound'):
        if os.path.isdir(os.path.join(ROOT, 'data', sub)):
            os.symlink(os.path.join(ROOT, 'data', sub), os.path.join(work, 'data', sub))
    return work


@unittest.skipUnless(HAS_DISPLAY, 'needs a display (xvfb)')
class TestTwiceWithARealCore(unittest.TestCase):
    """ PLAN-HEADLESS>GUI-18: built and closed twice, the core alive, no Tk and no thread left behind """
    def test_twice(self):
        with tempfile.TemporaryDirectory(prefix='gui_only_') as base:
            proc = subprocess.run([sys.executable, os.path.join(HERE, 'gui_only_twice_r81.py')],
                                  cwd=_work_dir(base), env=dict(os.environ, GO_ROOT=ROOT), stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=280)     # the script ends itself at 200 s
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('RESULT ')]
        self.assertEqual(proc.returncode, 0, proc.stdout[-3000:] + proc.stderr[-3000:])
        self.assertEqual(len(lines), 1, proc.stdout[-3000:] + proc.stderr[-3000:])
        first, second = json.loads(lines[0][len('RESULT '):])
        held = '\n'.join(ln for ln in proc.stdout.splitlines() if ln.startswith('ROOTPATH'))
        # the core's config writer starts with the first save of the GUI state and stays (one, the core's own)
        grown = sorted(set(second['threads']) - set(first['threads']) - {'CFG-Writer'})
        self.assertEqual(grown, [], 'threads left behind by the second window')
        self.assertEqual(len(second['threads']), len(set(second['threads'])), second['threads'])
        for one in (first, second):
            self.assertTrue(one['closed'])
            self.assertFalse(one['ended'])                       # close_popt never ran: the core runs on
            self.assertEqual(one['tk'], 0, held + '\n' + json.dumps([dict(r, threads=len(r['threads']))
                                                                    for r in (first, second)]))
        self.assertNotIn('Traceback', proc.stdout + proc.stderr)


if __name__ == '__main__':
    unittest.main()
