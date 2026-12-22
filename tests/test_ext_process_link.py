"""DEV-Direwolf S3: KISSTCP port <-> managed instance (port_link) and config normalizing."""
import unittest

from cfg.ext_process_cfg import EXT_PROCESS_MAX, normalize_ext_process_cfg
from core.ext_process import manager as m
from core.ext_process.manager import ExtProcessManager, ExtProcessSpec
from core.ext_process.core_setup import create_ext_process, shutdown_ext_process
from core.ext_process import core_setup, port_link
from core.ext_process.port_link import ensure_ready, ensure_ready_safe, port_mismatch
from test_ext_process_manager import _Clock, _FakePopen, _Probe


class TestNormalize(unittest.TestCase):
    def test_garbage(self):
        self.assertEqual(normalize_ext_process_cfg(None), [])
        self.assertEqual(normalize_ext_process_cfg('x'), [])
        self.assertEqual(normalize_ext_process_cfg([1, None, {}, {'name': ''}]), [])

    def test_types_fixed(self):
        out = normalize_ext_process_cfg([dict(name='dw1', exe=5, extra_args=['-q', 3, 'd'],
                                              kiss_port=True, autostart=1, ready_timeout='abc')])
        self.assertEqual(len(out), 1)
        o = out[0]
        self.assertEqual(o['exe'], '')
        self.assertEqual(o['extra_args'], ['-q', 'd'])
        self.assertEqual(o['kiss_port'], 0)
        self.assertIs(o['autostart'], False)     # 1 is no bool: factory value (CONFIG>DIREWOLF-2 S1)
        self.assertEqual(o['ready_timeout'], 10.0)
        self.assertEqual(o['profile'], 'direwolf')
        o = normalize_ext_process_cfg([dict(name='a', restart_backoff=[2, 4], restart_max=9,
                                             restart_window=120, stop_timeout=3)])[0]
        self.assertEqual((o['restart_backoff'], o['restart_max'], o['restart_window'], o['stop_timeout']),
                         ([2.0, 4.0], 9, 120.0, 3.0))
        o = normalize_ext_process_cfg([dict(name='a', restart_backoff=[0], restart_max=-1,
                                             restart_window='x', stop_timeout=float('nan'))])[0]
        self.assertEqual((o['restart_backoff'], o['restart_max'], o['restart_window'], o['stop_timeout']),
                         ([5.0, 10.0, 30.0, 60.0], 5, 600.0, 5.0))
        for bad in (float('nan'), float('inf'), 0.5, 500):
            self.assertEqual(normalize_ext_process_cfg([dict(name='a', ready_timeout=bad)])[0]['ready_timeout'], 10.0)

    def test_unique_and_max(self):
        raw = [dict(name='a'), dict(name='a')] + [dict(name=f'n{i}') for i in range(40)]
        out = normalize_ext_process_cfg(raw)
        self.assertEqual(len(out), EXT_PROCESS_MAX)
        self.assertEqual([o['name'] for o in out].count('a'), 1)

    def test_copy(self):
        raw = [dict(name='a', extra_args=['x'])]
        out = normalize_ext_process_cfg(raw)
        out[0]['extra_args'].append('y')
        self.assertEqual(raw[0]['extra_args'], ['x'])


class TestPortLink(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.popen = _FakePopen()
        self.probe = _Probe()
        self.mgr = ExtProcessManager(clock=self.clock, probe=self.probe, popen=self.popen)
        self.inst = self.mgr.add_instance(ExtProcessSpec(name='dw1', argv=['/opt/dw/direwolf'],
                                                         ready_port=10093, ready_timeout=2, autostart=True))
        port_link._timed_out.clear()
        self.addCleanup(port_link._timed_out.clear)

    def _cfg(self, **kw):
        d = dict(parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', 10093), parm_ext_instance='dw1')
        d.update(kw)
        return d

    def _wait_ok(self, cfg):
        # wait_ready with the fake clock: sleep moves the clock
        orig = self.inst.wait_ready

        def wr(timeout, sleep=None):
            return orig(timeout, sleep=self.clock.sleep)
        self.inst.wait_ready = wr
        return ensure_ready(self.mgr, 1, cfg)

    def test_no_instance_configured(self):
        self.assertTrue(ensure_ready(self.mgr, 1, dict(parm_PortTyp='KISSTCP')))
        self.assertTrue(ensure_ready(None, 1, dict(parm_ext_instance='')))
        self.assertEqual(self.popen.procs, [])

    def test_unknown_instance(self):
        self.assertFalse(ensure_ready(self.mgr, 1, self._cfg(parm_ext_instance='nope')))
        self.assertFalse(ensure_ready(None, 1, self._cfg()))

    def test_start_and_ready(self):
        seq = iter([False, False, True])   # foreign check, first ready check, then up
        self.inst._probe = lambda h, p: next(seq, True)
        self.assertTrue(self._wait_ok(self._cfg()))
        self.assertEqual(self.inst.state, m.STATE_RUNNING)
        self.assertEqual(len(self.popen.procs), 1)

    def test_not_ready_in_time(self):
        self.assertFalse(self._wait_ok(self._cfg()))
        self.assertEqual(self.inst.state, m.STATE_STARTING)

    def test_info_before_wait(self):
        with self.assertLogs(port_link.logger, 'INFO') as cm:
            self._wait_ok(self._cfg())
        self.assertTrue(any("Port 1: waiting for instance 'dw1' (max 2 s)" in ln for ln in cm.output))

    def test_no_second_wait_same_start(self):
        # AX25>DIREWOLF-2: one timeout per instance start, not one per port
        self.assertFalse(self._wait_ok(self._cfg()))
        t0 = self.clock.t
        with self.assertLogs(port_link.logger, 'WARNING') as cm:
            self.assertFalse(ensure_ready(self.mgr, 2, self._cfg()))
        self.assertEqual(self.clock.t, t0)                  # did not wait
        self.assertIn('not waiting again', cm.output[-1])
        self.assertEqual(len(self.popen.procs), 1)

    def test_wait_again_after_new_start(self):
        self.assertFalse(self._wait_ok(self._cfg()))
        self.mgr.stop('dw1')
        self.mgr.start('dw1')                               # new process -> new generation
        t0 = self.clock.t
        self.assertFalse(self._wait_ok(self._cfg()))
        self.assertGreater(self.clock.t, t0)
        self.assertEqual(len(self.popen.procs), 2)

    def test_ready_later_clears_mark(self):
        self.assertFalse(self._wait_ok(self._cfg()))
        self.probe.up = True
        self.inst.tick()
        self.assertEqual(self.inst.state, m.STATE_RUNNING)
        self.assertTrue(self._wait_ok(self._cfg()))
        self.assertNotIn('dw1', port_link._timed_out)

    def test_generation_counts_spawns(self):
        self.assertEqual(self.inst.generation, 0)
        self.mgr.start('dw1')
        self.assertEqual(self.inst.generation, 1)

    def test_foreign_ok_no_start(self):
        self.probe.up = True
        self.assertTrue(self._wait_ok(self._cfg()))
        self.assertEqual(self.popen.procs, [])
        self.assertEqual(self.inst.state, m.STATE_FOREIGN)

    def test_running_not_started_twice(self):
        self.probe.up = False
        self.inst.start()
        self.probe.up = True
        self.inst.tick()
        self.assertTrue(self._wait_ok(self._cfg()))
        self.assertEqual(len(self.popen.procs), 1)

    def _no_autostart(self, **kw):
        self.mgr.remove_instance('dw1')
        self.inst = self.mgr.add_instance(ExtProcessSpec(name='dw1', argv=['/opt/dw/direwolf'],
                                                         ready_port=10093, ready_timeout=2, **kw))

    def test_no_autostart_port_does_not_start(self):
        # R18 D-S1: a port (e.g. imported) must not start an instance without autostart
        self._no_autostart()
        with self.assertLogs(port_link.logger, 'WARNING') as cm:
            self.assertFalse(self._wait_ok(self._cfg()))
        # a chosen setting, announced before (PLAN-HEADLESS>DIREWOLF-3): WARNING, no ERROR
        self.assertTrue(any('has no autostart' in r.getMessage() and r.levelname == 'WARNING' for r in cm.records))
        self.assertFalse([r for r in cm.records if r.levelno >= 40], [r.getMessage() for r in cm.records])
        self.assertEqual(self.popen.procs, [])
        self.assertEqual(self.inst.state, m.STATE_STOPPED)

    def test_no_autostart_after_local_start(self):
        self._no_autostart()
        self.probe.up = False
        self.mgr.start('dw1')                       # sysop 'Start' in the port settings
        self.probe.up = True
        self.inst.tick()
        self.assertTrue(self._wait_ok(self._cfg()))
        self.assertEqual(len(self.popen.procs), 1)

    def test_no_autostart_after_stop_stays_off(self):
        self._no_autostart()
        self.mgr.start('dw1')
        self.mgr.stop('dw1')
        self.assertFalse(self._wait_ok(self._cfg()))
        self.assertEqual(len(self.popen.procs), 1)

    def test_no_autostart_waits_for_planned_restart(self):
        self._no_autostart(restart=True, restart_backoff=(1,))
        self.probe.up = False
        self.mgr.start('dw1')
        self.popen.last.returncode = 1
        self.inst.tick()
        self.assertEqual(self.inst.state, m.STATE_CRASHED)
        self.assertFalse(self._wait_ok(self._cfg()))    # port stays silent: no ready probe here
        self.assertEqual(len(self.popen.procs), 2)      # the planned restart ran, the port refused nothing
        self.assertEqual(self.inst.state, m.STATE_STARTING)

    def test_failed_program(self):
        self.popen.fail = FileNotFoundError(2, 'No such file')
        self.assertFalse(self._wait_ok(self._cfg()))
        self.assertEqual(self.inst.state, m.STATE_FAILED)

    def test_port_mismatch(self):
        self.assertIsNone(port_mismatch(self._cfg(), self.inst))
        self.assertIn('10094', port_mismatch(self._cfg(parm_PortParm=('127.0.0.1', 10094)), self.inst))
        self.assertIsNone(port_mismatch(self._cfg(parm_PortParm=None), self.inst))
        self.assertIsNone(port_mismatch(self._cfg(parm_PortParm=('x',)), self.inst))


class TestCoreGlue(unittest.TestCase):
    def test_create_with_garbage_never_raises(self):
        mgr = create_ext_process([dict(name='x', profile='direwolf', exe='rel', conf='rel'), 'junk'])
        self.assertEqual(mgr.get_names(), [])
        self.assertIsNone(mgr._supervisor)
        shutdown_ext_process(mgr)
        shutdown_ext_process(None)

    def test_create_manager_error_returns_none(self):
        # CORE>DIREWOLF-3 H1: the core start never breaks on the manager
        orig = core_setup.ExtProcessManager

        def boom():
            raise RuntimeError('x')
        core_setup.ExtProcessManager = boom
        try:
            with self.assertLogs(core_setup.logger, 'ERROR'):
                self.assertIsNone(create_ext_process([]))
        finally:
            core_setup.ExtProcessManager = orig

    def test_create_empty(self):
        self.assertEqual(create_ext_process(None).get_names(), [])

    def test_ensure_ready_safe(self):
        class NoMgr:
            pass

        class Boom:
            def get_ext_process(self):
                raise RuntimeError('x')
        cfg = dict(parm_ext_instance='dw1')
        self.assertFalse(ensure_ready_safe(NoMgr(), 1, cfg))
        self.assertFalse(ensure_ready_safe(Boom(), 1, cfg))
        self.assertTrue(ensure_ready_safe(NoMgr(), 1, dict(parm_ext_instance='')))

    def test_port_manager_and_core_use_hooks(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, 'core', 'port_manager.py'), encoding='utf-8') as f:
            pm = f.read()
        with open(os.path.join(root, 'core', 'popt_core.py'), encoding='utf-8') as f:
            pc = f.read()
        self.assertIn('ensure_ready_safe(self._popt_handler, port_id, new_cfg)', pm)
        # programs end after the ports are closed
        # close_popt runs its parts as step(...) since the restart work (R42): ports first, then the programs
        self.assertLess(pc.index("step('ports', self.port_manager.close_all_ports)"),
                        pc.index("step('external programs', shutdown_ext_process"))
        # instances are created before the ports
        self.assertLess(pc.index('create_ext_process('), pc.index('self.port_manager.init_port(port_id=port_id)'))


if __name__ == '__main__':
    unittest.main()
