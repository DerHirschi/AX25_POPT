"""Counters of the external process manager for the statistics window (DEV-Statistik, provider 'extproc'):
start / restart / crash / fail per instance from the state changes, runtime from tick(). Fake Popen and
fake clock as in test_ext_process_manager - nothing is started."""
import time
import unittest

from cfg.logger_config import logger
from core.ext_process.manager import ExtProcessManager
from core.statistics.extproc_provider import ExtProcStatProvider
from tests.test_ext_process_manager import _Clock, _FakePopen, _Probe, _spec


class TestExtProcStatHourly(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.popen = _FakePopen()
        self.probe = _Probe()
        self.mgr = ExtProcessManager(clock=self.clock, probe=self.probe, popen=self.popen)
        self.mgr.add_instance(_spec(restart_backoff=[5], restart_max=2, restart_window=600))
        self.ring = self.mgr.stat_hourly

    def count(self, key):
        return self.ring.total(key)

    def run_for(self, seconds, step=0.5):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            self.mgr.tick()

    def test_start_crash_restart_give_up(self):
        self.mgr.start('dw1')
        self.assertEqual(self.count('start:dw1'), 1)
        self.popen.last.returncode = 1          # crash
        self.mgr.tick()
        self.assertEqual(self.count('crash:dw1'), 1)
        self.run_for(6)                         # automatic restart after 5 s
        self.assertEqual((self.count('restart:dw1'), self.count('start:dw1')), (1, 1))
        for _ in range(2):
            self.popen.last.returncode = 1
            self.run_for(6)
        self.assertEqual(self.mgr.get_instance('dw1').state, 'given_up')
        self.assertEqual((self.count('crash:dw1'), self.count('restart:dw1')), (3, 2))
        self.mgr.start('dw1')                   # manual start from 'given_up' is a start
        self.assertEqual(self.count('start:dw1'), 2)

    def test_clean_end_and_stop_are_no_crash(self):
        self.mgr.start('dw1')
        self.popen.last.returncode = 0
        self.mgr.tick()
        self.mgr.start('dw1')
        self.mgr.stop('dw1', timeout=1)
        self.assertEqual(self.count('crash:dw1'), 0)
        self.assertEqual(self.count('start:dw1'), 2)

    def test_failed_start(self):
        self.popen.fail = OSError('no such file')
        self.mgr.start('dw1')
        self.assertEqual(self.count('fail:dw1'), 1)
        self.assertEqual(self.count('start:dw1'), 0)

    def test_runtime_only_while_own_process_runs(self):
        self.mgr.tick()
        self.run_for(10)
        self.assertEqual(self.count('up_s:dw1'), 0)
        self.mgr.start('dw1')
        self.run_for(30)
        self.assertAlmostEqual(self.count('up_s:dw1'), 30.0, delta=0.6)
        self.mgr.stop('dw1', timeout=1)
        self.run_for(10)
        self.assertAlmostEqual(self.count('up_s:dw1'), 30.0, delta=1.1)
        self.clock.t += 3600                    # supervisor stalled: gap not counted
        self.mgr.start('dw1')
        self.mgr.tick()
        self.assertLess(self.count('up_s:dw1'), 92.0)

    def test_foreign_instance_no_runtime(self):
        self.mgr.add_instance(_spec(name='dw2', ready_port=10093))
        self.probe.up = True                    # port already taken: foreign
        self.mgr.start('dw2')
        self.run_for(10)
        self.assertEqual(self.mgr.get_instance('dw2').state, 'foreign')
        self.assertEqual((self.count('start:dw2'), self.count('up_s:dw2')), (0, 0))

    def test_failing_counter_logged_once(self):
        """ AP-10 B13 (DEV-Cleanup): a counter that raises never stops the supervisor; one ERROR line """
        class _Broken:
            def add(self, *a, **kw):
                raise RuntimeError('ring broken')
        self.mgr.stat_hourly = _Broken()
        with self.assertLogs(logger, 'ERROR') as cm:
            self.mgr.start('dw1')
            self.run_for(3)
            self.popen.last.returncode = 1      # crash
            self.mgr.tick()
            self.run_for(6)                     # automatic restart
        self.assertEqual(self.mgr.get_instance('dw1').state, 'running')
        lines = [r for r in cm.output if 'statistics counter failed' in r]
        self.assertEqual(len(lines), 1, cm.output)
        self.assertIn('ring broken', lines[0])

    def test_provider_reads_the_real_manager(self):
        self.mgr.start('dw1')
        self.popen.last.returncode = 1
        self.run_for(6)
        prov = ExtProcStatProvider(get_manager=lambda: self.mgr)
        now = time.time()
        row = prov.table('instances', now - 3600, now).rows[0]
        self.assertEqual(row[0:3], ['dw1', 'direwolf', 'stat_ext_state_running'])
        self.assertEqual(row[4:8], [1, 1, 1, 0])
        self.assertEqual(row[9], '1')
        self.assertNotIn('/tmp/x.conf', repr(row))


if __name__ == '__main__':
    unittest.main()
