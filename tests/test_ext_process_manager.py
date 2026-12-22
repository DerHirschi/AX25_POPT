"""DEV-Direwolf S1: generic external process manager (core/ext_process/manager.py).

Part 1 drives the state machine with a fake Popen and a fake clock (restart
waits, give-up, foreign instance). Part 2 starts a real fake program
(tests/ext_process_fake.py, plain Python) - no Dire Wolf, nothing on air.
"""
import io
import os
import socket
import sys
import threading
import time
import unittest
from unittest import mock

from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessManager, ExtProcessSpec

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _FakeProc:
    _next_pid = 4000

    def __init__(self, argv, **kw):
        _FakeProc._next_pid += 1
        self.pid = _FakeProc._next_pid
        self.argv = argv
        self.kw = kw
        self.returncode = None
        self.stdout = None
        self.terminated = False
        self.killed = False
        self.term_ends = True

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        if self.term_ends:
            self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


class _FakePopen:
    def __init__(self):
        self.procs = []
        self.fail = None

    def __call__(self, argv, **kw):
        if self.fail is not None:
            raise self.fail
        p = _FakeProc(argv, **kw)
        self.procs.append(p)
        return p

    @property
    def last(self):
        return self.procs[-1]


class _Probe:
    def __init__(self):
        self.up = False
        self.calls = 0

    def __call__(self, host, port):
        self.calls += 1
        return self.up


def _spec(**kw):
    d = dict(name='dw1', argv=['/usr/bin/direwolf', '-c', '/tmp/x.conf'], profile='direwolf')
    d.update(kw)
    return ExtProcessSpec(**d)


class TestSpec(unittest.TestCase):
    def test_ready_timeout_range(self):
        for bad in (float('nan'), float('inf'), 0, 0.5, 121, 1e9, True, 'x', None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ExtProcessSpec(name='a', argv=['x'], ready_timeout=bad)
        self.assertEqual(ExtProcessSpec(name='a', argv=['x'], ready_timeout='15').ready_timeout, 15.0)

    def test_restart_params(self):
        sp = ExtProcessSpec(name='a', argv=['x'], restart_backoff=[1, 2], restart_max=3,
                            restart_window=60, stop_timeout=2)
        self.assertEqual((sp.restart_backoff, sp.restart_max, sp.restart_window, sp.stop_timeout),
                         ((1.0, 2.0), 3, 60.0, 2.0))
        bad = [dict(restart_backoff=[]), dict(restart_backoff='5'), dict(restart_backoff=[1] * 9),
               dict(restart_backoff=[float('nan')]), dict(restart_backoff=[5000]),
               dict(restart_max=0), dict(restart_max=101), dict(restart_max=True), dict(restart_max=2.5),
               dict(restart_window=1), dict(restart_window=float('inf')),
               dict(stop_timeout=0), dict(stop_timeout=31), dict(stop_timeout=float('nan'))]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                ExtProcessSpec(name='a', argv=['x'], **kw)

    def test_argv_must_be_list_of_str(self):
        with self.assertRaises(ValueError):
            ExtProcessSpec(name='a', argv='direwolf -c x')
        with self.assertRaises(ValueError):
            ExtProcessSpec(name='a', argv=[])
        with self.assertRaises(ValueError):
            ExtProcessSpec(name='a', argv=['x', 1])
        with self.assertRaises(ValueError):
            ExtProcessSpec(name='', argv=['x'])


class TestStateMachine(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.popen = _FakePopen()
        self.probe = _Probe()
        self.mgr = ExtProcessManager(clock=self.clock, probe=self.probe, popen=self.popen)
        self.states = []
        self.mgr.add_state_listener(lambda n, s: self.states.append((n, s)))

    def test_popen_never_uses_shell(self):
        self.mgr.add_instance(_spec())
        self.mgr.start('dw1')
        kw = self.popen.last.kw
        self.assertIs(kw['shell'], False)
        self.assertEqual(self.popen.last.argv, ['/usr/bin/direwolf', '-c', '/tmp/x.conf'])
        self.assertNotIn('sudo', self.popen.last.argv)

    def test_windows_no_console_window(self):
        with mock.patch.object(m.os, 'name', 'nt'):
            kw = self.mgr.add_instance(_spec())._popen_kwargs()
        self.assertEqual(kw['creationflags'] & 0x08000000, 0x08000000)     # CREATE_NO_WINDOW
        self.assertEqual(kw['creationflags'] & 0x00000200, 0x00000200)     # CREATE_NEW_PROCESS_GROUP
        self.assertNotIn('start_new_session', kw)
        self.assertIs(kw['shell'], False)

    def test_without_port_running_at_once(self):
        self.mgr.add_instance(_spec())
        self.assertEqual(self.mgr.start('dw1'), m.STATE_RUNNING)
        snap = self.mgr.snapshot()[0]
        self.assertTrue(snap['own'])
        self.assertTrue(snap['ready'])
        self.assertEqual(snap['pid'], self.popen.last.pid)

    def test_ready_only_when_port_accepts(self):
        self.mgr.add_instance(_spec(ready_port=10393))
        self.assertEqual(self.mgr.start('dw1'), m.STATE_STARTING)
        self.mgr.tick()
        self.assertEqual(self.mgr.get_instance('dw1').state, m.STATE_STARTING)
        self.probe.up = True
        self.mgr.tick()
        self.assertEqual(self.mgr.get_instance('dw1').state, m.STATE_RUNNING)
        self.assertTrue(self.mgr.get_instance('dw1').is_ready())

    def test_ready_timeout_warns_once_keeps_waiting(self):
        inst = self.mgr.add_instance(_spec(ready_port=10393, ready_timeout=10))
        inst.start()
        self.clock.t += 11
        inst.tick()
        inst.tick()
        self.assertEqual(inst.state, m.STATE_STARTING)
        self.assertEqual(sum('not ready' in l for l in inst.get_log()), 1)

    def test_foreign_instance_not_started(self):
        self.probe.up = True
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        self.assertEqual(inst.start(), m.STATE_FOREIGN)
        self.assertEqual(self.popen.procs, [])
        self.assertFalse(inst.is_own())
        self.assertTrue(inst.is_ready())
        self.assertTrue(self.mgr.wait_ready('dw1', 0))

    def test_restart_backoff_and_give_up(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        waits = []
        for i in range(m.RESTART_MAX):
            self.popen.last.returncode = 1
            inst.tick()
            self.assertEqual(inst.state, m.STATE_CRASHED)
            waits.append(round(inst.snapshot()['next_restart_in']))
            # not before the wait has passed
            self.clock.t += waits[-1] - 0.5
            inst.tick()
            self.assertEqual(inst.state, m.STATE_CRASHED)
            self.clock.t += 0.5
            inst.tick()
            self.assertEqual(inst.state, m.STATE_RUNNING)
        self.assertEqual(waits, [5, 10, 30, 60, 60])
        self.assertEqual(len(self.popen.procs), m.RESTART_MAX + 1)
        self.popen.last.returncode = 1
        inst.tick()
        self.assertEqual(inst.state, m.STATE_GIVEN_UP)
        self.clock.t += 3600
        inst.tick()
        self.assertEqual(inst.state, m.STATE_GIVEN_UP)
        self.assertEqual(inst.snapshot()['restarts'], m.RESTART_MAX)
        # manual start leaves given_up and resets the window
        self.assertEqual(inst.start(), m.STATE_RUNNING)
        self.popen.last.returncode = 1
        inst.tick()
        self.assertEqual(round(inst.snapshot()['next_restart_in']), 5)

    def test_own_restart_params(self):
        inst = self.mgr.add_instance(_spec(restart_backoff=[2, 7], restart_max=2, restart_window=60))
        inst.start()
        waits = []
        for _ in range(2):
            self.popen.last.returncode = 1
            inst.tick()
            waits.append(round(inst.snapshot()['next_restart_in']))
            self.clock.t += waits[-1]
            inst.tick()
        self.assertEqual(waits, [2, 7])
        self.popen.last.returncode = 1
        inst.tick()
        self.assertEqual(inst.state, m.STATE_GIVEN_UP)

    def test_own_stop_timeout(self):
        inst = self.mgr.add_instance(_spec(stop_timeout=2))
        inst.start()
        p = self.popen.last
        p.term_ends = False
        t0 = self.clock.t
        inst.stop(sleep=self.clock.sleep)
        self.assertTrue(p.killed)
        self.assertAlmostEqual(self.clock.t - t0, 2.0, delta=0.1)

    def test_restarts_outside_window_do_not_count(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        for _ in range(20):
            self.popen.last.returncode = 1
            inst.tick()
            self.assertEqual(inst.state, m.STATE_CRASHED)
            self.clock.t += m.RESTART_WINDOW / 4
            inst.tick()
            self.assertEqual(inst.state, m.STATE_RUNNING)

    def test_clean_exit_no_restart(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        self.popen.last.returncode = 0
        inst.tick()
        self.assertEqual(inst.state, m.STATE_EXITED)
        self.clock.t += 100
        inst.tick()
        self.assertEqual(len(self.popen.procs), 1)

    def test_restart_disabled(self):
        inst = self.mgr.add_instance(_spec(restart=False))
        inst.start()
        self.popen.last.returncode = 2
        inst.tick()
        self.clock.t += 100
        inst.tick()
        self.assertEqual(inst.state, m.STATE_CRASHED)
        self.assertEqual(len(self.popen.procs), 1)

    def test_restart_finds_foreign_on_port(self):
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        inst.start()
        self.popen.last.returncode = 1
        inst.tick()
        self.probe.up = True    # someone else took the port meanwhile
        self.clock.t += 5
        inst.tick()
        self.assertEqual(inst.state, m.STATE_FOREIGN)
        self.assertEqual(len(self.popen.procs), 1)

    def test_start_failure(self):
        self.popen.fail = FileNotFoundError(2, 'No such file', '/usr/bin/direwolf')
        inst = self.mgr.add_instance(_spec())
        self.assertEqual(inst.start(), m.STATE_FAILED)
        self.assertIn('No such file', inst.snapshot()['last_error'])
        self.assertIn('start failed', inst.get_log()[-1])

    def test_needed_file_missing_no_start(self):
        """ Dire Wolf 1.6 without its conf runs with defaults (default sound card, AGW 8000 and KISS 8001
            on all interfaces): a missing or unreadable needed file means no start at all """
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, 'dw.conf')
            inst = self.mgr.add_instance(_spec(need_files=(conf,)))
            self.assertEqual(inst.start(), m.STATE_FAILED)
            self.assertEqual(self.popen.procs, [])
            self.assertIn(conf, inst.snapshot()['last_error'])
            self.assertIn('start failed', inst.get_log()[-1])
            os.mkdir(conf)                      # a directory is no file either
            self.assertEqual(inst.start(), m.STATE_FAILED)
            self.assertEqual(self.popen.procs, [])
            os.rmdir(conf)
            with open(conf, 'w') as f:
                f.write('KISSPORT 10093\n')
            self.assertEqual(inst.start(), m.STATE_RUNNING)
            self.assertEqual(len(self.popen.procs), 1)

    def test_needed_file_gone_before_auto_restart(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            conf = os.path.join(d, 'dw.conf')
            with open(conf, 'w') as f:
                f.write('KISSPORT 10093\n')
            inst = self.mgr.add_instance(_spec(need_files=(conf,), restart_backoff=[5]))
            inst.start()
            os.remove(conf)
            self.popen.last.returncode = 1
            inst.tick()
            self.assertEqual(inst.state, m.STATE_CRASHED)
            self.clock.t += 5
            inst.tick()
            self.assertEqual(inst.state, m.STATE_FAILED)    # no endless restarts either
            self.assertEqual(len(self.popen.procs), 1)
            self.clock.t += 60
            inst.tick()
            self.assertEqual(len(self.popen.procs), 1)

    def test_needed_files_in_key(self):
        self.assertNotEqual(_spec().key(), _spec(need_files=('/tmp/x.conf',)).key())
        self.assertEqual(_spec(need_files=['/tmp/x.conf']).need_files, ('/tmp/x.conf',))

    def test_stop_terminate(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        p = self.popen.last
        self.assertEqual(inst.stop(sleep=self.clock.sleep), m.STATE_STOPPED)
        self.assertTrue(p.terminated)
        self.assertFalse(p.killed)
        self.clock.t += 100
        inst.tick()
        self.assertEqual(len(self.popen.procs), 1)

    def test_stop_kill_after_deadline(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        p = self.popen.last
        p.term_ends = False
        self.assertEqual(inst.stop(timeout=5, sleep=self.clock.sleep), m.STATE_STOPPED)
        self.assertTrue(p.terminated)
        self.assertTrue(p.killed)

    def test_stop_foreign_touches_nothing(self):
        self.probe.up = True
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        inst.start()
        self.assertEqual(inst.stop(sleep=self.clock.sleep), m.STATE_STOPPED)

    def test_stop_while_crashed_cancels_restart(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        self.popen.last.returncode = 1
        inst.tick()
        inst.stop(sleep=self.clock.sleep)
        self.clock.t += 100
        inst.tick()
        self.assertEqual(inst.state, m.STATE_STOPPED)
        self.assertEqual(len(self.popen.procs), 1)

    def test_start_twice_no_second_process(self):
        inst = self.mgr.add_instance(_spec())
        inst.start()
        inst.start()
        self.assertEqual(len(self.popen.procs), 1)

    def test_shutdown_only_own(self):
        self.mgr.add_instance(_spec(name='own'))
        self.mgr.add_instance(_spec(name='foreign', ready_port=10394))
        self.mgr.start('own')
        self.probe.up = True
        self.mgr.start('foreign')
        own_proc = self.popen.last
        self.assertEqual(len(self.popen.procs), 1)
        self.mgr.shutdown(sleep=self.clock.sleep)
        self.assertTrue(own_proc.terminated)
        self.assertEqual({s['name']: s['state'] for s in self.mgr.snapshot()},
                         {'own': m.STATE_STOPPED, 'foreign': m.STATE_STOPPED})

    def test_probe_runs_without_lock(self):
        # DEV-Core R1: the TCP probe must not hold the instance lock
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        seen = []

        def probe(host, port):
            # another thread must get the lock while the probe runs
            got = []

            def other():
                ok = inst._lock.acquire(timeout=1)
                if ok:
                    inst._lock.release()
                got.append(ok)
            th = threading.Thread(target=other)
            th.start()
            th.join(3)
            seen.append(bool(got and got[0]))
            return False
        inst._probe = probe
        inst.start()
        inst.tick()
        self.assertTrue(seen)
        self.assertTrue(all(seen))

    def test_stop_while_popen_runs(self):
        inst = self.mgr.add_instance(_spec())
        orig = self.popen.__call__

        def slow_popen(argv, **kw):
            inst.begin_stop()   # stop comes in while Popen runs (no lock held)
            return orig(argv, **kw)
        inst._popen = slow_popen
        inst.start()
        self.assertTrue(self.popen.last.terminated)
        inst.tick()
        self.assertEqual(inst.state, m.STATE_STOPPED)
        self.clock.t += 100
        inst.tick()
        self.assertEqual(len(self.popen.procs), 1)

    def test_foreign_note(self):
        self.probe.up = True
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        inst.start()
        self.assertIn('earlier PoPT run', inst.snapshot()['note'])
        inst.stop(sleep=self.clock.sleep)
        self.assertEqual(inst.snapshot()['note'], '')

    def test_wait_ready_nan_does_not_hang(self):
        inst = self.mgr.add_instance(_spec(ready_port=10393))
        inst.start()
        self.assertFalse(inst.wait_ready(float('nan'), sleep=self.clock.sleep))
        self.assertFalse(inst.wait_ready('x', sleep=self.clock.sleep))

    def test_force_shutdown_kills_all_before_waiting(self):
        order = []
        for n in ('a', 'b', 'c'):
            self.mgr.add_instance(_spec(name=n))
            self.mgr.start(n)
        for p in self.popen.procs:
            p.term_ends = False
            p.kill = (lambda p=p: (order.append(('kill', p.pid)), setattr(p, 'returncode', -9)))
            p.wait = (lambda timeout=None, p=p: (order.append(('wait', p.pid)), p.returncode)[1])
        self.mgr.shutdown(sleep=self.clock.sleep)
        kinds = [k for k, _ in order]
        self.assertEqual(kinds, ['kill'] * 3 + ['wait'] * 3)
        self.assertTrue(all(s['state'] == m.STATE_STOPPED for s in self.mgr.snapshot()))

    def test_no_restart_note(self):
        inst = self.mgr.add_instance(_spec(restart=False))
        inst.start()
        self.popen.last.returncode = 1
        inst.tick()
        self.assertIn('no automatic restart', inst.snapshot()['note'])

    def test_long_line_cut(self):
        inst = self.mgr.add_instance(_spec())
        inst._add_log('y' * 5000)
        self.assertEqual(len(inst.get_log()[-1]), m.LOG_LINE_MAX + len(' [...]'))

    def test_autostart(self):
        self.mgr.add_instance(_spec(name='a', autostart=True))
        self.mgr.add_instance(_spec(name='b'))
        self.assertEqual(self.mgr.start_autostart(), ['a'])
        self.assertEqual(len(self.popen.procs), 1)

    def test_unknown_name(self):
        self.assertIsNone(self.mgr.start('nope'))
        self.assertIsNone(self.mgr.stop('nope'))
        self.assertEqual(self.mgr.get_log('nope'), [])
        self.assertFalse(self.mgr.wait_ready('nope', 0))
        self.assertFalse(self.mgr.remove_instance('nope'))

    def test_duplicate_name(self):
        self.mgr.add_instance(_spec())
        with self.assertRaises(ValueError):
            self.mgr.add_instance(_spec())

    def test_log_ring_buffer(self):
        mgr = ExtProcessManager(clock=self.clock, probe=self.probe, popen=self.popen, log_lines=3)
        inst = mgr.add_instance(_spec())
        for i in range(10):
            inst._add_log(f"l{i}")
        self.assertEqual(inst.get_log(), ['l7', 'l8', 'l9'])
        self.assertEqual(inst.get_log(2), ['l8', 'l9'])
        self.assertEqual(inst.get_log(0), [])

    def test_listener_error_does_not_break(self):
        def bad(*_):
            raise RuntimeError('x')
        self.mgr.add_log_listener(bad)
        self.mgr.add_state_listener(bad)
        self.mgr.add_instance(_spec())
        self.assertEqual(self.mgr.start('dw1'), m.STATE_RUNNING)

    def test_listener_error_logged_once_a_minute(self):
        """ N1 (B-0318): a listener that fails on every line logs one ERROR per minute and instance """
        def bad(*_):
            raise RuntimeError('x')
        self.mgr.add_log_listener(bad)
        self.mgr.add_instance(_spec())
        self.mgr.add_instance(_spec(name='dw2'))
        with mock.patch.object(m.logger, 'error') as err:
            for _ in range(50):
                self.mgr._emit_log('dw1', 'line')
            self.mgr._emit_log('dw2', 'line')
            self.assertEqual(err.call_count, 2)                     # dw1 once, dw2 once
            self.clock.t += m.LISTENER_ERROR_EVERY_S
            self.mgr._emit_log('dw1', 'line')
            self.assertEqual(err.call_count, 3)
            self.assertIn('49 more left out', err.call_args[0][0])

    def test_rest_of_a_long_line_is_no_line(self):
        """ S1 (review SECURITY>DIREWOLF-1): a line over LOG_LINE_READ bytes is cut off in the log; its rest
            (here 'PTT 0 = 0') never comes as a line of its own, the next line does """
        inst = self.mgr.add_instance(_spec())
        got = []
        self.mgr.add_log_listener(lambda n, line: got.append(line))
        head = b'[0] MD5XYZ>APRS:'
        cut_at_read = head + b'x' * (m.LOG_LINE_READ - len(head)) + b'PTT 0 = 0\n'     # rest = exactly the line
        very_long = head + b'x' * (3 * m.LOG_LINE_READ) + b'PTT 0 = 0\n'
        inst._read_output(mock.Mock(stdout=io.BytesIO(cut_at_read + very_long + b'PTT 0 = 1\n')))
        self.assertEqual(len(got), 3, [g[:30] for g in got])
        self.assertTrue(all(g.startswith('[0] MD5XYZ>APRS:x') and g.endswith(' [...]') for g in got[:2]))
        self.assertEqual(got[2], 'PTT 0 = 1')


def _free_port(start=10393):
    for port in range(start, start + 200):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(('127.0.0.1', port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise unittest.SkipTest('no free test port')


def _wait(cond, timeout=10.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


class TestRealFakeProgram(unittest.TestCase):
    """ Real subprocess (Python fake program), real clock """
    def setUp(self):
        self.mgr = ExtProcessManager()
        self.lines = []
        self._llock = threading.Lock()

        def on_log(name, line):
            with self._llock:
                self.lines.append((name, line))
        self.mgr.add_log_listener(on_log)

    def tearDown(self):
        self.mgr.shutdown(timeout=3)

    def _add(self, name, *args, **kw):
        return self.mgr.add_instance(ExtProcessSpec(name=name, argv=[sys.executable, FAKE] + list(args), **kw))

    def test_start_log_ready_stop(self):
        # parallel suite (ws): another test may grab the free port between _free_port() and the
        # fake's bind(); the probe then sees that listener. Retry with a new port in that case.
        for attempt in range(3):
            port = _free_port()
            name = f'fake{attempt}'
            inst = self._add(name, '--port', str(port), '--lines', '3', '--ready-delay', '0.3',
                             ready_port=port, ready_timeout=10)
            self.assertIn(inst.start(), (m.STATE_STARTING, m.STATE_RUNNING))
            self.assertTrue(self.mgr.wait_ready(name, 10))
            if _wait(lambda: any('Ready to accept' in l or 'in use' in l for l in inst.get_log())) \
                    and not any('in use' in l for l in inst.get_log()):
                break
            inst.stop(timeout=5)
        self.assertEqual(inst.state, m.STATE_RUNNING, inst.get_log())
        self.assertTrue(any('Ready to accept' in l for l in inst.get_log()), inst.get_log())
        log = inst.get_log()
        self.assertIn('Fake TNC version 0.1', log)
        self.assertIn('line 2', log)
        with self._llock:
            self.assertTrue(any(n == name and l == 'line 0' for n, l in self.lines))
        pid = inst.get_pid()
        self.assertTrue(pid)
        self.assertEqual(inst.stop(timeout=5), m.STATE_STOPPED)
        self.assertFalse(tcp_alive(port))

    def test_argv_passed_verbatim_no_shell(self):
        inst = self._add('argv', '--argv-dump', '--', 'a b', '$HOME', ';', 'echo', 'x')
        inst.start()
        self.assertTrue(_wait(lambda: any(l.startswith('ARGV') for l in inst.get_log())))
        line = [l for l in inst.get_log() if l.startswith('ARGV')][0]
        self.assertIn('a b|$HOME|;|echo|x', line)

    def test_crash_detected_and_restart_scheduled(self):
        inst = self._add('crash', '--exit-after', '0.1', '--rc', '3')
        inst.start()
        self.assertTrue(_wait(lambda: (inst.tick() or inst.state) == m.STATE_CRASHED))
        snap = inst.snapshot()
        self.assertEqual(snap['last_rc'], 3)
        self.assertGreater(snap['next_restart_in'], 4)

    def test_kill_when_term_ignored(self):
        if os.name == 'nt':
            self.skipTest('SIGTERM semantics')
        inst = self._add('stubborn', '--ignore-term', '--lines', '1')
        inst.start()
        self.assertTrue(_wait(lambda: 'line 0' in inst.get_log()))
        t0 = time.monotonic()
        self.assertEqual(inst.stop(timeout=1.0), m.STATE_STOPPED)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(inst.snapshot()['last_rc'], -9)

    def test_foreign_port_in_use(self):
        port = _free_port()
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', port))
        srv.listen(1)
        try:
            inst = self._add('dup', '--port', str(port), ready_port=port)
            self.assertEqual(inst.start(), m.STATE_FOREIGN)
            self.assertIsNone(inst.get_pid())
        finally:
            srv.close()

    def test_long_output_line_bounded(self):
        inst = self._add('long', '--long', '20000')
        inst.start()
        self.assertTrue(_wait(lambda: any(l.startswith('x') for l in inst.get_log())))
        time.sleep(0.3)
        # one line, cut off: the rest of the 20000 bytes is no line of its own (S1, SECURITY>DIREWOLF-1)
        xs = [l for l in inst.get_log() if l.startswith('x')]
        self.assertEqual([len(l) for l in xs], [m.LOG_LINE_MAX + len(' [...]')])

    def test_stop_ends_whole_process_group(self):
        if os.name == 'nt':
            self.skipTest('POSIX process groups')
        port = _free_port(10593)
        inst = self._add('wrap', '--child-port', str(port), ready_port=port, ready_timeout=10)
        inst.start()
        self.assertTrue(self.mgr.wait_ready('wrap', 10))
        self.assertTrue(tcp_alive(port))
        inst.stop(timeout=3)
        # the grandchild (the real 'direwolf' behind a start script) must be gone too
        self.assertTrue(_wait(lambda: not tcp_alive(port), timeout=5))

    def test_start_fail_line_ends_a_useless_start(self):
        """ Dire Wolf with its KISS port taken runs on without it (measured): the line ends the start,
            it counts as a crash (restart with backoff); the text inside another line does nothing """
        port = _free_port()
        busy = f'Some other application is probably already using port {port}.'
        inst = self._add('busy', '--say', busy, '--say-delay', '0.3', ready_port=port, ready_timeout=10,
                         restart_backoff=[60], start_fail_lines=(busy,))
        inst.start()
        self.mgr.start_supervisor(interval=0.05)
        try:
            self.assertTrue(_wait(lambda: inst.state == m.STATE_CRASHED, timeout=10), inst.state)
        finally:
            self.mgr.stop_supervisor()
        self.assertEqual(inst.snapshot()['last_error'], busy)
        self.assertTrue(any('start failed' in line for line in inst.get_log()))
        inst.stop(timeout=3)

        quoted = self._add('quoted', '--say', '[0.3] MD1XX>APDW16:' + busy, '--say-delay', '0.3',
                           ready_port=port, ready_timeout=10, start_fail_lines=(busy,))
        quoted.start()
        self.assertTrue(_wait(lambda: any(busy in line for line in quoted.get_log())))
        time.sleep(0.3)
        quoted.tick()
        self.assertEqual(quoted.state, m.STATE_STARTING)
        quoted.stop(timeout=3)

    def test_start_fail_line_when_running_does_nothing(self):
        for attempt in range(3):
            port = _free_port()
            busy = f'Some other application is probably already using port {port}.'
            inst = self._add(f'run{attempt}', '--port', str(port), '--say', busy, '--say-delay', '0.5',
                             ready_port=port, ready_timeout=10, start_fail_lines=(busy,))
            inst.start()
            if self.mgr.wait_ready(f'run{attempt}', 10) and inst.state == m.STATE_RUNNING:
                break
            inst.stop(timeout=3)
        self.assertTrue(_wait(lambda: any(line == busy for line in inst.get_log())))
        time.sleep(0.3)
        inst.tick()
        self.assertEqual(inst.state, m.STATE_RUNNING)

    def test_missing_program(self):
        inst = self.mgr.add_instance(ExtProcessSpec(
            name='missing', argv=[os.path.join(os.path.dirname(FAKE), 'no_such_program_xyz')]))
        self.assertEqual(inst.start(), m.STATE_FAILED)

    def test_supervisor_thread_restarts(self):
        inst = self._add('sv', '--exit-after', '0.1', '--rc', '1', restart_backoff=[0.2])
        try:
            inst.start()
            self.mgr.start_supervisor(interval=0.05)
            self.assertTrue(_wait(lambda: inst.snapshot()['restarts'] >= 2, timeout=15))
        finally:
            self.mgr.stop_supervisor()


def tcp_alive(port):
    return m.tcp_probe('127.0.0.1', port, timeout=0.3)


class TestNoTk(unittest.TestCase):
    def test_module_has_no_gui_imports(self):
        import core.ext_process.manager as mod
        src = open(mod.__file__, encoding='utf-8').read()
        for bad in ('tkinter', 'gui.', 'matplotlib'):
            self.assertNotIn(bad, src)


if __name__ == '__main__':
    unittest.main()
