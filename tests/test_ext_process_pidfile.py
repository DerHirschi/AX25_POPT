"""
Tests for core/ext_process/pidfile.py and its use in the manager (DEV-Direwolf):
programs left over from an earlier PoPT run are recognised (PID + start time +
program file name), reported, never ended (P-15).
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

from core.ext_process import core_setup, manager as m
from core.ext_process.manager import ExtProcessManager
from core.ext_process.pidfile import PidRegistry, proc_exe_name, proc_start_time
from test_ext_process_manager import _Clock, _FakePopen, _Probe, _spec


def _fake_proc(root, pid, start='12345', argv0='/usr/bin/direwolf', comm='direwolf'):
    d = os.path.join(root, str(pid))
    os.makedirs(d, exist_ok=True)
    # 52 fields like the kernel; field 22 = start time
    fields = ['S', '1'] + ['0'] * 17 + [start] + ['0'] * 30
    with open(os.path.join(d, 'stat'), 'w') as f:
        f.write(f"{pid} ({comm}) " + ' '.join(fields) + '\n')
    with open(os.path.join(d, 'cmdline'), 'w') as f:
        f.write(argv0 + '\0-c\0/x.conf\0')


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_pid_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.proc = os.path.join(self.tmp, 'proc')
        os.makedirs(self.proc)
        self.path = os.path.join(self.tmp, 'pids.json')
        self.reg = PidRegistry(self.path, proc_root=self.proc)


class TestProcHelpers(_Base):
    def test_start_time_comm_with_spaces(self):
        _fake_proc(self.proc, 4001, start='999', comm='dire (wolf) x')
        self.assertEqual(proc_start_time(4001, self.proc), '999')
        self.assertEqual(proc_exe_name(4001, self.proc), 'direwolf')

    def test_missing(self):
        self.assertIsNone(proc_start_time(4999, self.proc))
        self.assertIsNone(proc_exe_name(4999, self.proc))

    @unittest.skipUnless(os.path.exists('/proc/self/stat'), 'needs /proc')
    def test_real_proc(self):
        self.assertTrue(proc_start_time(os.getpid()))
        self.assertTrue(proc_exe_name(os.getpid()))


class TestRegistry(_Base):
    def test_record_and_leftover(self):
        _fake_proc(self.proc, 4001)
        self.reg.record('dw1', 4001, '/usr/bin/direwolf')
        self.assertEqual(self.reg.leftovers(), {'dw1': 4001})
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        if os.name == 'posix':
            self.assertEqual(mode, 0o600)

    def test_pid_reused_other_start_time(self):
        _fake_proc(self.proc, 4001, start='100')
        self.reg.record('dw1', 4001, '/usr/bin/direwolf')
        _fake_proc(self.proc, 4001, start='200')        # same PID, other process
        self.assertEqual(self.reg.leftovers(), {})
        self.assertFalse(os.path.exists(self.path))     # stale entry dropped, file gone

    def test_pid_reused_other_program(self):
        _fake_proc(self.proc, 4001)
        self.reg.record('dw1', 4001, '/usr/bin/direwolf')
        _fake_proc(self.proc, 4001, argv0='/usr/bin/vim')
        self.assertEqual(self.reg.leftovers(), {})

    def test_ended(self):
        _fake_proc(self.proc, 4001)
        self.reg.record('dw1', 4001, 'direwolf')
        shutil.rmtree(os.path.join(self.proc, '4001'))
        self.assertEqual(self.reg.leftovers(), {})

    def test_no_proc_no_claim(self):
        reg = PidRegistry(self.path, proc_root=os.path.join(self.tmp, 'none'))
        reg.record('dw1', 4001, 'direwolf')
        self.assertEqual(json.load(open(self.path))['entries']['dw1']['start'], '')
        self.assertEqual(reg.leftovers(), {})

    def test_forget(self):
        _fake_proc(self.proc, 4001)
        _fake_proc(self.proc, 4002)
        self.reg.record('dw1', 4001, 'direwolf')
        self.reg.record('dw2', 4002, 'direwolf')
        self.reg.forget(['dw1', 'nope'])
        self.assertEqual(set(self.reg.load()), {'dw2'})
        self.reg.forget()
        self.assertEqual(self.reg.load(), {})

    def test_garbage_file(self):
        for text in ('not json', '[]', '{"entries": 5}',
                     '{"entries": {"a": {"pid": true}, "b": {"pid": 1}, "c": 5, "d": {"pid": "7"}}}'):
            with open(self.path, 'w') as f:
                f.write(text)
            self.assertEqual(self.reg.load(), {})
            self.assertEqual(self.reg.leftovers(), {})

    def test_write_error_logged_not_raised(self):
        reg = PidRegistry(os.path.join(self.tmp, 'no', 'dir', 'pids.json'), proc_root=self.proc)
        with self.assertLogs(m.logger, 'WARNING'):
            reg.record('dw1', 4001, 'direwolf')


class TestEndLeftover(_Base):
    def setUp(self):
        super().setUp()
        _fake_proc(self.proc, 4001)
        self.reg.record('dw1', 4001, '/usr/bin/direwolf')
        self.kills = []

    def kill(self, pid, sig):
        self.kills.append((pid, sig))

    @unittest.skipUnless(os.name == 'posix', 'POSIX only')
    def test_ended_after_recheck(self):
        import signal
        with self.assertLogs(m.logger, 'WARNING') as cm:
            self.assertEqual(self.reg.end_leftover('dw1', 4001, kill=self.kill), 'ended')
        self.assertEqual(self.kills, [(4001, signal.SIGTERM)])
        self.assertIn('ended by the sysop', cm.output[-1])
        self.assertEqual(self.reg.load(), {})

    @unittest.skipUnless(os.name == 'posix', 'POSIX only')
    def test_changed_process_not_killed(self):
        for change in (dict(start='999'), dict(argv0='/usr/bin/vim')):
            _fake_proc(self.proc, 4001, **change)
            with self.assertLogs(m.logger, 'WARNING'):
                self.assertEqual(self.reg.end_leftover('dw1', 4001, kill=self.kill), 'changed')
            _fake_proc(self.proc, 4001)
        shutil.rmtree(os.path.join(self.proc, '4001'))
        with self.assertLogs(m.logger, 'WARNING'):
            self.assertEqual(self.reg.end_leftover('dw1', 4001, kill=self.kill), 'changed')
        self.assertEqual(self.kills, [])

    @unittest.skipUnless(os.name == 'posix', 'POSIX only')
    def test_wrong_pid_or_name(self):
        with self.assertLogs(m.logger, 'WARNING'):
            self.assertEqual(self.reg.end_leftover('dw1', 4002, kill=self.kill), 'changed')
        with self.assertLogs(m.logger, 'WARNING'):
            self.assertEqual(self.reg.end_leftover('dw2', 4001, kill=self.kill), 'changed')
        self.assertEqual(self.kills, [])

    @unittest.skipUnless(os.name == 'posix', 'POSIX only')
    def test_kill_error(self):
        def bad(pid, sig):
            raise PermissionError(1, 'Operation not permitted')
        with self.assertLogs(m.logger, 'ERROR'):
            self.assertEqual(self.reg.end_leftover('dw1', 4001, kill=bad), 'error')
        self.assertIn('dw1', self.reg.load())


class _MemRegistry:
    def __init__(self, left=None):
        self.left = dict(left or {})
        self.recorded = []
        self.forgotten = []
        self.entries = dict.fromkeys(self.left, 1)

    def leftovers(self):
        return dict(self.left)

    def record(self, name, pid, argv0):
        self.recorded.append((name, pid, argv0))
        self.entries[name] = pid

    def load(self):
        return dict(self.entries)

    def forget(self, names=None):
        self.forgotten.append(set(names))
        for n in names:
            self.entries.pop(n, None)


class TestManagerUse(unittest.TestCase):
    def _mgr(self, reg):
        self.clock, self.popen, self.probe = _Clock(), _FakePopen(), _Probe()
        return ExtProcessManager(clock=self.clock, probe=self.probe, popen=self.popen, pid_registry=reg)

    def test_own_start_recorded(self):
        reg = _MemRegistry()
        mgr = self._mgr(reg)
        mgr.add_instance(_spec(ready_port=10093))
        mgr.start('dw1')
        self.assertEqual(reg.recorded, [('dw1', self.popen.last.pid, '/usr/bin/direwolf')])

    def test_leftover_note_and_pid(self):
        reg = _MemRegistry({'dw1': 4711})
        mgr = self._mgr(reg)
        mgr.add_instance(_spec(ready_port=10093))
        self.assertEqual(mgr.load_leftovers(), {'dw1': 4711})
        self.probe.up = True                        # the old Dire Wolf still serves the port
        self.assertEqual(mgr.start('dw1'), m.STATE_FOREIGN)
        snap = mgr.snapshot()[0]
        self.assertEqual(snap['leftover_pid'], 4711)
        self.assertIsNone(snap['pid'])
        self.assertIn('PID 4711', snap['note'])
        self.assertEqual(self.popen.procs, [])      # never a second one, never killed
        mgr.shutdown(timeout=0.1, sleep=self.clock.sleep)
        self.assertEqual(self.popen.procs, [])
        self.assertIn('dw1', reg.entries)           # still known for the next run

    def test_leftover_survives_replace(self):
        reg = _MemRegistry({'dw1': 4711})
        mgr = self._mgr(reg)
        mgr.load_leftovers()
        mgr.add_instance(_spec(ready_port=10093))   # added after the check (GUI save)
        self.probe.up = True
        mgr.start('dw1')
        self.assertEqual(mgr.snapshot()[0]['leftover_pid'], 4711)

    def test_leftover_gone_then_own(self):
        reg = _MemRegistry({'dw1': 4711})
        mgr = self._mgr(reg)
        mgr.add_instance(_spec(ready_port=10093))
        mgr.load_leftovers()
        self.assertEqual(mgr.start('dw1'), m.STATE_STARTING)    # port free: own start
        self.assertIsNone(mgr.snapshot()[0]['leftover_pid'])
        self.assertEqual(len(reg.recorded), 1)

    def test_end_leftover(self):
        class Reg(_MemRegistry):
            def __init__(self):
                super().__init__({'dw1': 4711})
                self.ended = []

            def end_leftover(self, name, pid):
                self.ended.append((name, pid))
                return 'ended'
        reg = Reg()
        mgr = self._mgr(reg)
        mgr.add_instance(_spec(ready_port=10093))
        self.assertEqual(mgr.end_leftover('dw1', 4711), 'none')       # not foreign yet
        mgr.load_leftovers()
        self.probe.up = True
        mgr.start('dw1')
        self.assertEqual(mgr.end_leftover('dw1', 4711), 'ended')
        self.assertEqual(reg.ended, [('dw1', 4711)])
        snap = mgr.snapshot()[0]
        self.assertEqual(snap['state'], m.STATE_STOPPED)
        self.assertIsNone(snap['leftover_pid'])
        self.assertIn('ended by the sysop', mgr.get_log('dw1')[-1])
        self.assertEqual(mgr.end_leftover('dw1', 4711), 'none')
        self.assertEqual(mgr.end_leftover('nope', 4711), 'none')

    def test_end_leftover_changed_keeps_state(self):
        class Reg(_MemRegistry):
            def end_leftover(self, name, pid):
                return 'changed'
        mgr = self._mgr(Reg({'dw1': 4711}))
        mgr.add_instance(_spec(ready_port=10093))
        mgr.load_leftovers()
        self.probe.up = True
        mgr.start('dw1')
        self.assertEqual(mgr.end_leftover('dw1', 4711), 'changed')
        self.assertEqual(mgr.snapshot()[0]['state'], m.STATE_FOREIGN)

    def test_end_leftover_other_pid_refused(self):
        """ KOORDINATION R21c: the PID confirmed in the dialog must still be the leftover """
        class Reg(_MemRegistry):
            def end_leftover(self, name, pid):
                raise AssertionError('must not be called')
        mgr = self._mgr(Reg({'dw1': 4711}))
        mgr.add_instance(_spec(ready_port=10093))
        mgr.load_leftovers()
        self.probe.up = True
        mgr.start('dw1')
        self.assertEqual(mgr.end_leftover('dw1', 4712), 'changed')
        self.assertEqual(mgr.snapshot()[0]['state'], m.STATE_FOREIGN)
        self.assertEqual(mgr.snapshot()[0]['leftover_pid'], 4711)

    def test_plain_foreign_never_ended(self):
        mgr = self._mgr(_MemRegistry())
        mgr.add_instance(_spec(ready_port=10093))
        self.probe.up = True
        mgr.start('dw1')
        self.assertEqual(mgr.end_leftover('dw1', 4711), 'none')

    def test_not_reachable_remotely(self):
        from core.ext_process.remote import ACTIONS, ExtProcessRemote
        self.assertNotIn('end_leftover', ACTIONS)
        with self.assertRaises(ValueError):
            ExtProcessRemote(self._mgr(None)).control('end_leftover', 'dw1')

    def test_shutdown_forgets_own(self):
        reg = _MemRegistry()
        mgr = self._mgr(reg)
        mgr.add_instance(_spec(ready_port=0))
        mgr.start('dw1')
        self.popen.last.returncode = None
        mgr.shutdown(timeout=0.1, sleep=self.clock.sleep)
        self.assertEqual(reg.forgotten, [{'dw1'}])
        self.assertEqual(reg.entries, {})

    def test_registry_errors_never_raise(self):
        class Bad(_MemRegistry):
            def record(self, *a):
                raise OSError('x')

            def leftovers(self):
                raise RuntimeError('y')
        mgr = self._mgr(Bad())
        mgr.add_instance(_spec(ready_port=10093))
        with self.assertLogs(m.logger, 'ERROR'):
            self.assertEqual(mgr.load_leftovers(), {})
        with self.assertLogs(m.logger, 'ERROR'):
            self.assertEqual(mgr.start('dw1'), m.STATE_STARTING)

    def test_no_registry(self):
        mgr = self._mgr(None)
        mgr.add_instance(_spec(ready_port=10093))
        self.assertEqual(mgr.load_leftovers(), {})
        mgr.start('dw1')
        mgr.shutdown(timeout=0.1, sleep=self.clock.sleep)


@unittest.skipUnless(os.path.exists('/proc/self/stat') and os.name == 'posix', 'needs /proc')
class TestRealProcess(unittest.TestCase):
    """ A real fake program (tests/ext_process_fake.py) recorded and recognised. """
    def test_real(self):
        import subprocess
        tmp = tempfile.mkdtemp(prefix='popt_pid_')
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')
        proc = subprocess.Popen([sys.executable, fake, '--exit-after', '30'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            reg = PidRegistry(os.path.join(tmp, 'pids.json'))
            reg.record('dw1', proc.pid, sys.executable)
            self.assertEqual(PidRegistry(reg.path).leftovers(), {'dw1': proc.pid})
        finally:
            proc.kill()
            proc.wait(5)
        self.assertEqual(PidRegistry(reg.path).leftovers(), {})


class TestCoreSetup(unittest.TestCase):
    def test_create_uses_registry(self):
        mgr = core_setup.create_ext_process([])
        self.assertIsNotNone(mgr._pids)


if __name__ == '__main__':
    unittest.main()
