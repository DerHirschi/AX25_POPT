"""R71 (KOORDINATION GUI-437): the menu item starts a second process `PoPT --remote` (exe and sources alike), the
local PoPT runs on; two remote windows share remote_gui.json without losing a pin; the remote GUI writes its own main
log popt-remote<date>.log, the local name stays as it was. Values invented (192.0.2.x, ports 10093+n)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

from cfg import logger_config as lc
from gui.remote_connect import connect_model as cm
from gui.remote_connect import remote_launch as rl

FP = 'ab' * 32
FP2 = 'cd' * 32
FP3 = 'ef' * 32
A, B = '192.0.2.5:10094', '192.0.2.6:10095'


class TestLaunch(unittest.TestCase):
    def test_argv_exe_and_sources(self):
        exe = '/opt/PoPT/PoPT.exe'
        self.assertEqual(rl.remote_argv(frozen=True, executable=exe), [exe, '--remote'])
        argv = rl.remote_argv(frozen=False, executable='/usr/bin/python3')
        self.assertEqual(argv[0], '/usr/bin/python3')
        self.assertEqual(argv[2], '--remote')
        self.assertTrue(os.path.isfile(argv[1]), argv[1])          # PoPT.py of this tree
        self.assertEqual(os.path.basename(argv[1]), 'PoPT.py')

    def test_posix_own_session_windows_not(self):
        for os_name, new_session in (('posix', True), ('nt', False)):
            popen = MagicMock()
            self.assertTrue(rl.launch(popen=popen, os_name=os_name, frozen=True, executable='PoPT.exe', cwd='/x'))
            args, kw = popen.call_args
            self.assertEqual(args[0], ['PoPT.exe', '--remote'])
            self.assertEqual(kw.get('start_new_session', False), new_session, os_name)
            self.assertEqual((kw['cwd'], kw['close_fds']), ('/x', True))

    def test_windows_own_group_without_console_posix_unchanged(self):
        # KOORDINATION R72: Ctrl+C or closing the console of the local PoPT must not end the remote window
        import subprocess
        popen = MagicMock()
        rl.launch(popen=popen, os_name='nt', frozen=False, executable='python.exe', cwd='/x')
        kw = popen.call_args[1]
        self.assertEqual(kw['creationflags'], 0x200 | 0x8)              # CREATE_NEW_PROCESS_GROUP | DETACHED
        self.assertEqual((kw['stdin'], kw['stdout'], kw['stderr']), (subprocess.DEVNULL,) * 3)
        self.assertNotIn('start_new_session', kw)
        popen = MagicMock()
        rl.launch(popen=popen, os_name='posix', frozen=False, executable='/usr/bin/python3', cwd='/x')
        kw = popen.call_args[1]
        self.assertEqual(kw, {'close_fds': True, 'cwd': '/x', 'start_new_session': True})

    def test_start_failure_is_said(self):
        popen = MagicMock(side_effect=OSError('no exe'))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(rl.launch(popen=popen, os_name='posix', frozen=True, executable='PoPT.exe'))


class TestTwoWindows(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, cm.FILE_NAME)

    def store(self):
        st = cm.ProfileStore(self.path)
        st.load()
        return st

    def test_pins_of_both_windows_kept(self):
        one, two = self.store(), self.store()           # both opened before either wrote
        one.set_pin(A, FP)
        one.put({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})
        one.save()
        two.set_pin(B, FP2)
        two.save()                                      # must not drop the pin window one took
        st = self.store()
        self.assertEqual(st.pins, {A: FP, B: FP2})
        self.assertIn(A, st.profiles)
        self.assertEqual(st.last, A)                    # window two chose no profile

    def test_own_change_wins_and_drop_stays_dropped(self):
        first = self.store()
        first.set_pin(A, FP)
        first.set_pin(B, FP2)
        first.save()
        one, two = self.store(), self.store()
        one.set_pin(A, FP3)                             # one took a renewed certificate
        one.save()
        two.drop_pin(B)
        two.save()
        self.assertEqual(self.store().pins, {A: FP3})   # two's stale A did not come back, B stays dropped
        self.assertEqual(os.listdir(self.dir), [cm.FILE_NAME])


class TestStoreLock(unittest.TestCase):
    """ SECURITY-450 KANN 1/2: reading again and replacing run under <file>.lock """

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.st = cm.ProfileStore(os.path.join(self.dir, cm.FILE_NAME))
        self.st.set_pin(A, FP)

    def test_merge_and_replace_under_the_lock_then_freed(self):
        seen = []
        merge = self.st._merge_disk

        def checked():
            seen.append(os.path.exists(self.st.lock_path))
            merge()
        self.st._merge_disk = checked
        self.st.save()
        self.assertEqual(seen, [True])
        self.assertEqual(sorted(os.listdir(self.dir)), [cm.FILE_NAME])

    def test_lock_of_another_window_waited_for_then_saved_anyway(self):
        open(self.st.lock_path, 'w').close()                     # the other window holds it
        from unittest.mock import patch
        with patch.object(cm, 'LOCK_WAIT_S', 0.1), patch.object(cm.time, 'sleep') as slept:
            self.st.save()
        self.assertTrue(slept.called)
        self.assertTrue(os.path.exists(self.st.lock_path))       # not ours: left alone
        other = cm.ProfileStore(self.st.path)
        other.load()
        self.assertEqual(other.pins, {A: FP})

    def test_stale_lock_taken_over(self):
        open(self.st.lock_path, 'w').close()
        old = os.path.getmtime(self.st.lock_path) - cm.LOCK_STALE_S - 5
        os.utime(self.st.lock_path, (old, old))
        self.st.save()
        self.assertFalse(os.path.exists(self.st.lock_path))
        other = cm.ProfileStore(self.st.path)
        other.load()
        self.assertEqual(other.pins, {A: FP})

    def test_lock_freed_when_writing_fails(self):
        from unittest.mock import patch
        with patch('gui.remote_connect.connect_model.json.dump', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                self.st.save()
        self.assertEqual(os.listdir(self.dir), [])


class TestLogName(unittest.TestCase):
    """ the probe of tests/test_logger_setup runs PoPT.py in a fresh process and folder """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_remote_log_')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def logs(self, argv):
        from tests.test_logger_setup import run_probe
        code = ('import runpy, sys\nsys.argv = [ROOT + "/PoPT.py"] + %r\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")' % (argv,))
        out = run_probe(code, self.tmp, again=False)
        folder = os.path.join(self.tmp, 'data', 'logs')
        names = sorted(n for n in os.listdir(folder) if n.startswith('popt'))
        shutil.rmtree(os.path.join(self.tmp, 'data'))
        return out['setup_app'], names

    def test_local_name_unchanged_remote_own(self):
        app, names = self.logs(['--help'])
        self.assertEqual(app, 'popt')
        self.assertEqual(len(names), 1, names)
        self.assertRegex(names[0], r'^popt\d{6}-\d{4}\.log$')
        app, names = self.logs(['--remote', '--help'])
        self.assertEqual(app, 'remote')
        self.assertEqual(len(names), 1, names)
        self.assertRegex(names[0], r'^popt-remote\d{6}-\d{6}-\d+\.log$')    # KOORDINATION>CORE-247

    def test_two_remote_guis_at_once_two_files(self):
        # KOORDINATION>CORE-247: two remote GUIs started in the same minute (here at once) write two files.
        # Counter-check: with the old name (minute only) both write and rotate one file - red
        import threading
        from tests.test_logger_setup import run_probe
        code = ('import runpy, sys\nsys.argv = [ROOT + "/PoPT.py", "--remote", "--help"]\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")')
        outs = []
        runs = [threading.Thread(target=lambda: outs.append(run_probe(code, self.tmp, again=False)))
                for _ in range(2)]
        for run in runs:
            run.start()
        for run in runs:
            run.join(300)
        self.assertEqual([o['setup_app'] for o in outs], ['remote', 'remote'])
        folder = os.path.join(self.tmp, 'data', 'logs')
        names = sorted(n for n in os.listdir(folder) if n.startswith('popt'))
        self.assertEqual(len(names), 2, names)
        for name in names:
            self.assertRegex(name, r'^popt-remote\d{6}-\d{6}-\d+\.log$')
            self.assertTrue(lc._is_popt_log_base(name[:-4]))        # old ones are pruned as before

    def test_data_folder_made_by_the_other_one_meanwhile(self):
        # KOORDINATION>GUI-317 (ws2): of two remote GUIs started at once in a new folder, the second one saw no
        # data/ and then failed to create it (FileExistsError, it ended before its window). Here the other one wins
        # every time: data/ is there, the first check of it still says no. Counter-check: without exist_ok - red
        from tests.test_logger_setup import run_probe
        code = ('import os, runpy, sys\nos.makedirs("data")\n_seen, _exists = [], os.path.exists\n'
                'def exists(p):\n'
                '    if p.rstrip("/") == "data" and not _seen:\n'
                '        _seen.append(p)\n        return False\n'
                '    return _exists(p)\n'
                'os.path.exists = exists\n'
                'sys.argv = [ROOT + "/PoPT.py", "--remote", "--help"]\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")')
        out = run_probe(code, self.tmp, again=False)
        self.assertEqual(out['setup_app'], 'remote')
        folder = os.path.join(self.tmp, 'data', 'logs')
        self.assertEqual(len([n for n in os.listdir(folder) if n.startswith('popt-remote')]), 1)

    def test_old_remote_logs_are_pruned_too(self):
        self.assertTrue(lc._is_popt_log_base('popt-remote261227-0300'))
        self.assertTrue(lc._is_popt_log_base('popt-remote261227-030012-4711'))
        self.assertTrue(lc._is_popt_log_base('popt261227-0300'))
        self.assertFalse(lc._is_popt_log_base('popt-other261227'))



class TestMenuItem(unittest.TestCase):
    """ 'Connections > Connect to a remote PoPT …' starts the process; the local PoPT is never stopped """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def menu(self):
        from unittest import mock
        from fnc.str_fnc import get_strTab
        from gui.guiMain import menubar_model as mb
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        from test_gui_restart_menu import _Client
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, 0)
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=None)
        u._root_cl.ui_client = _Client(mock.Mock(can_restart=True))
        u._guiChannels = mock.MagicMock()
        u.init_menubar()
        heads = [h for h, _i in mb.MENUBAR]
        menu = self.root.nametowidget(u.menubar.entrycget(heads.index('connections'), 'menu'))
        labels = [menu.entrycget(i, 'label') if menu.type(i) != 'separator' else ''
                  for i in range(menu.index('end') + 1)]
        return u, menu, labels.index('Mit entferntem PoPT verbinden …')

    def test_starts_the_process_only(self):
        from unittest import mock
        from gui.gui_modules import OWNER
        self.assertEqual(OWNER['menu']['remote_connect'], 'term')
        u, menu, index = self.menu()
        with mock.patch('gui.remote_connect.remote_launch.launch', return_value=True) as launch, \
                mock.patch('tkinter.messagebox.showerror') as error:
            menu.invoke(index)
        launch.assert_called_once_with()
        error.assert_not_called()
        u._root_cl.quit_popt.assert_not_called()
        self.assertFalse(u._root_cl.core_boot.close_core.called)

    def test_failure_is_shown_and_this_popt_runs_on(self):
        from unittest import mock
        u, menu, index = self.menu()
        with mock.patch('gui.remote_connect.remote_launch.launch', return_value=False), \
                mock.patch('tkinter.messagebox.showerror') as error:
            menu.invoke(index)
        self.assertIn('läuft weiter', error.call_args[0][1])
        u._root_cl.quit_popt.assert_not_called()


if __name__ == '__main__':
    unittest.main()
