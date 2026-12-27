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
        self.assertRegex(names[0], r'^popt-remote\d{6}-\d{4}\.log$')

    def test_old_remote_logs_are_pruned_too(self):
        self.assertTrue(lc._is_popt_log_base('popt-remote261227-0300'))
        self.assertTrue(lc._is_popt_log_base('popt261227-0300'))
        self.assertFalse(lc._is_popt_log_base('popt-other261227'))


if __name__ == '__main__':
    unittest.main()
