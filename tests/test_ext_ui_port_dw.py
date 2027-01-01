import cli  # noqa: F401
"""
CONFIG-95/97: the Dire Wolf page's file and program access over the core (core/ext_process/ext_ui_port.py):
ext.dw_conf (F1), ext.dw_env (F2), ext.dw_check (F6), ext.dw_audio (F7). Admin and local only, answers carry
reasons, never resolved paths or file contents. Paths in a temporary folder; no program is started.
"""
import os
import stat
import io
import sys
import time
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from core.ext_process import direwolf_conf, ext_ui_port
from core.ui_port import QUERIES, LocalClient, NetSession, QueryRefused
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core

NEW = ('ext.dw_conf', 'ext.dw_env', 'ext.dw_check', 'ext.dw_audio')
CONF = "MYCALL MD1ABC\nKISSPORT 10095\nPTT GPIO 17\nPBEACON delay=1 every=30\nADEVICE plughw:1,0\nACHANNELS 2\n"


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = self.path('dw.conf', CONF)

    def path(self, name, text=None):
        p = os.path.join(self.tmp.name, name)
        if text is not None:
            with open(p, 'w') as f:
                f.write(text)
        return p


class TestRegistration(unittest.TestCase):
    def test_admin_local_only(self):
        for name in NEW:
            with self.subTest(name):
                q = QUERIES[name]
                self.assertEqual((q.role, q.local_only), ('admin', True))
        self.assertEqual([n for n in NEW if QUERIES[n].slow], ['ext.dw_conf', 'ext.dw_check', 'ext.dw_audio'])

    def test_operator_and_net_refused(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        args = {'ext.dw_conf': {'path': '/x'}, 'ext.dw_check': {'inst': {}}}
        for name in NEW:
            with self.subTest(name):
                with self.assertRaises(QueryRefused):
                    LocalClient(core, role='operator').query(name, **args.get(name, {}))
                with self.assertRaises(QueryRefused):
                    NetSession(core, 'operator').query(name, **args.get(name, {}))


class TestDwConf(_Tmp):
    def test_parsed_fields_only(self):
        with assert_no_logs(self):
            ans = ext_ui_port._dw_conf(None, self.conf)
        self.assertTrue(ans['ok'])
        self.assertEqual(ans['kiss_port'], 10095)
        self.assertEqual(ans['conf_channels'], [0, 1])
        self.assertEqual([g[1] for g in ans['gpio_pins']], [17])
        self.assertTrue(any('PBEACON' in w for w in ans['warnings']))
        text = repr(ans)
        for word in ('MD1ABC', 'plughw', 'every=30', self.tmp.name):
            self.assertNotIn(word, text)            # no content, no path

    def test_refused_files_name_the_reason_only(self):
        big = self.path('big.conf', 'x' * (ext_ui_port.CONF_MAX_BYTES + 1))
        link = os.path.join(self.tmp.name, 'link.conf')
        cases = {self.path('missing.conf'): 'not found', self.tmp.name: 'not a plain file', big: 'too large'}
        try:
            os.symlink(self.conf, link)
            cases[link] = 'a link'
        except OSError:
            # Windows without the symlink right (WinError 1314): no one but an admin or a developer can make one
            self.assertEqual(os.name, 'nt')
        if os.name == 'nt':
            # a junction (reparse point, any user may make one) points to a folder only: never a plain file
            import _winapi
            junction = os.path.join(self.tmp.name, 'junction.conf')
            sub = os.path.join(self.tmp.name, 'sub')
            os.mkdir(sub)
            _winapi.CreateJunction(sub, junction)
            self.addCleanup(os.rmdir, junction)
            cases[junction] = 'a link' if stat.S_ISLNK(os.lstat(junction).st_mode) else 'not a plain file'
        if hasattr(os, 'mkfifo'):
            fifo = self.path('fifo.conf')
            os.mkfifo(fifo)
            cases[fifo] = 'not a plain file'
        for path, reason in cases.items():
            with self.subTest(reason):
                ans = ext_ui_port._dw_conf(None, path)
                self.assertFalse(ans['ok'])
                self.assertIn(reason, ans['error'])
                self.assertNotIn(self.tmp.name, ans['error'])
        # counter-check: the link's target itself is read
        self.assertTrue(ext_ui_port._dw_conf(None, self.conf)['ok'])

    def test_path_checked(self):
        for bad in ('', 'relative/dw.conf', '/x\x00y', '/' + 'a' * ext_ui_port.PATH_MAX):
            with self.subTest(bad[:20]):
                with self.assertRaises(ValueError):
                    ext_ui_port._dw_conf(None, bad)


class TestDwEnv(unittest.TestCase):
    def test_ptt_types_of_the_core(self):
        with mock.patch.object(direwolf_conf.sys, 'platform', 'win32'):
            self.assertNotIn('gpio', ext_ui_port._dw_env(None)['ptt_types'])
        with mock.patch.object(direwolf_conf.sys, 'platform', 'linux'):
            ans = ext_ui_port._dw_env(None)
        self.assertIn('gpio', ans['ptt_types'])
        self.assertEqual(ans['platform'], 'linux')


class TestDwCheck(_Tmp):
    def inst(self, **kw):
        d = dict(name='dw-port1', exe=self.path('direwolf', '#!/bin/sh\n'), conf=self.conf)
        d.update(kw)
        return d

    def test_files_checked_reasons_only(self):
        inst = self.inst()
        ans = ext_ui_port._dw_check(None, inst)
        self.assertIn('exe: not executable', ans['errors'])
        if os.name == 'nt':
            # Windows: no X bit, the ending decides (direwolf.WIN_EXE_ENDINGS); no mode bits, no folder warning
            inst = self.inst(exe=self.path('direwolf.exe', 'MZ'))
            self.assertEqual(ext_ui_port._dw_check(None, inst)['errors'], [])
        else:
            os.chmod(inst['exe'], 0o755)
            ans = ext_ui_port._dw_check(None, inst)
            self.assertEqual(ans['errors'], [])
            os.chmod(self.tmp.name, os.stat(self.tmp.name).st_mode | stat.S_IWOTH)
            self.addCleanup(os.chmod, self.tmp.name, 0o700)
            ans = ext_ui_port._dw_check(None, inst)
            self.assertTrue(any('folder of the program' in w for w in ans['warnings']), ans)
        self.assertNotIn(self.tmp.name, repr(ans))      # no folder, no resolved path
        ans = ext_ui_port._dw_check(None, self.inst(exe=self.path('gone')))
        self.assertEqual(ans['errors'], ['exe: file not found'])

    def test_windows_program_by_its_ending(self):
        """ Windows (played on every computer): os.access(X_OK) is True there for any file, CreateProcess starts by
            the ending; a file without one fails at the start (WinError 193), so it is 'not executable' here """
        from core.ext_process import direwolf as dw
        for name, ok in (('direwolf', False), ('direwolf.conf', False), ('direwolf.exe', True), ('DIREWOLF.EXE', True),
                         ('dw.bat', True), ('dw.cmd', True)):
            with self.subTest(name):
                errors, _warn = dw._exe_files(self.path(name, 'x'), name='nt')
                self.assertEqual(errors == [], ok, errors)
                if not ok:
                    self.assertTrue(errors[0].startswith('exe: not executable'), errors)

    def test_strict_types_and_size(self):
        bad = [{'unknown': 1}, {'exe': 5}, {'autostart': 'yes'}, {'extra_args': ['x'] * 65},
               {'restart_max': True}, {'exe': '/' + 'a' * ext_ui_port.PATH_MAX},
               {'gen': {str(i): 'x' * 300 for i in range(60)}}]
        for inst in bad:
            with self.subTest(sorted(inst)):
                with self.assertRaises(ValueError):
                    ext_ui_port._dw_check(None, inst)
        self.assertIn('errors', ext_ui_port._dw_check(None, {}))      # counter-check: defaults are fine


class TestDwAudio(unittest.TestCase):
    def setUp(self):
        ext_ui_port._AUDIO.clear()
        self.addCleanup(ext_ui_port._AUDIO.clear)

    def test_fixed_argv_no_shell(self):
        out = b'card 1: USB [USB Audio], device 0: X [Y]\n' * 200
        calls = []

        class FakePopen:
            def __init__(self, argv, **kw):
                calls.append((argv, kw))
                self.stdout, self.returncode = io.BytesIO(out), 0

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                raise AssertionError('not killed: it ended')
        with mock.patch.object(ext_ui_port.shutil, 'which', side_effect=lambda name: f'/usr/bin/{name}'), \
                mock.patch.object(ext_ui_port.subprocess, 'Popen', FakePopen), \
                mock.patch.object(ext_ui_port.subprocess, 'run', side_effect=AssertionError('no run')):
            ans = ext_ui_port._dw_audio(None)
        argv, kw = calls[0]
        self.assertEqual(argv, ['/usr/bin/arecord', '-l'])
        self.assertIs(kw['shell'], False)
        self.assertEqual(len(ans['devices']), ext_ui_port.AUDIO_DEVICES_MAX)
        self.assertEqual(ans['error'], '')
        # R77: the playback devices for the TX device, the same fixed argv and limits
        self.assertEqual([a for a, _kw in calls], [['/usr/bin/arecord', '-l'], ['/usr/bin/aplay', '-l']])
        self.assertIs(calls[1][1]['shell'], False)
        self.assertEqual(len(ans['out_devices']), ext_ui_port.AUDIO_DEVICES_MAX)
        self.assertEqual(ans['out_error'], '')

    def test_reads_at_most_the_limit(self):
        """ SECURITY-296 KANN: more output than AUDIO_OUT_MAX is not read, the tool is killed """
        with mock.patch.object(ext_ui_port, 'AUDIO_OUT_MAX', 4096):
            res = ext_ui_port._bounded_run(
                [sys.executable, '-c', 'import sys\nwhile True: sys.stdout.write("x" * 65536 + "\\n")'])
        self.assertLessEqual(len(res.stdout), 4096)
        self.assertNotEqual(res.returncode, 0)                          # killed, it never ends by itself
        res = ext_ui_port._bounded_run([sys.executable, '-c', 'print("card 1: A")'])
        self.assertEqual((res.returncode, res.stdout), (0, b'card 1: A'))   # counter-check: small output whole

    def test_time_limit(self):
        with mock.patch.object(ext_ui_port, 'AUDIO_TIMEOUT_S', 0.3):
            t0 = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                ext_ui_port._bounded_run([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.assertLess(time.monotonic() - t0, 5)

    def test_time_limit_ends_the_whole_tree(self):
        """ CORE-322 (Win VM): a tool that started a child of its own (the venv python on Windows is such a
            launcher) - after the time limit the child is gone too and the call does not wait for it """
        from test_direwolf_setup import _alive
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pidfile = os.path.join(tmp.name, 'child.pid')
        code = ('import subprocess, sys, time; '
                'c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]); '
                'open(sys.argv[1], "w").write(str(c.pid)); time.sleep(30)')
        with mock.patch.object(ext_ui_port, 'AUDIO_TIMEOUT_S', 1.5):
            t0 = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                ext_ui_port._bounded_run([sys.executable, '-c', code, pidfile])
        self.assertLess(time.monotonic() - t0, 8)
        with open(pidfile) as f:
            child = int(f.read())
        end = time.monotonic() + 5
        while _alive(child) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(_alive(child), 'the child of the tool still runs after the time limit')

    def test_one_at_a_time_and_cached(self):
        calls = []
        gate = threading.Event()

        def scan(**_kw):
            calls.append(1)
            gate.wait(2)
            return [('plughw:1,0', 'X')], ''
        with mock.patch.object(direwolf_conf, 'list_audio_devices', side_effect=scan):
            th = threading.Thread(target=ext_ui_port._dw_audio, args=(None,))
            th.start()
            while not calls:
                threading.Event().wait(0.01)
            second = []
            th2 = threading.Thread(target=lambda: second.append(ext_ui_port._dw_audio(None)))
            th2.start()
            threading.Event().wait(0.1)
            self.assertEqual(len(calls), 1)         # the second waits for the first
            gate.set()
            th.join(3)
            th2.join(3)
        self.assertEqual(len(calls), 2)             # and takes its answer (arecord and aplay of the first)
        self.assertEqual(second[0]['devices'], [['plughw:1,0', 'X']])
        # counter-check: an old answer is asked again
        ext_ui_port._audio_scan().at -= ext_ui_port.AUDIO_CACHE_S + 1
        with mock.patch.object(direwolf_conf, 'list_audio_devices', return_value=([], 'not_found')) as scan2:
            self.assertEqual(ext_ui_port._dw_audio(None)['error'], 'not_found')
        self.assertEqual([c.kwargs['tool'] for c in scan2.call_args_list], ['arecord', 'aplay'])


if __name__ == '__main__':
    unittest.main()
