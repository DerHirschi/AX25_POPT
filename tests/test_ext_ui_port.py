"""
S2 facade, area ext (core/ext_process/ext_ui_port.py): Dire Wolf instance state and release for the port settings.
Fake core and manager, no Tk, no program started. Inventions only (MD<n>xxx, port 10093+n).
"""
import threading
import unittest
from unittest import mock

from core.ext_process import ext_ui_port
from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
from test_ui_port_s2_facade import Rec, fake_core, tasker_round
from ui_port_area_check import AreaContract


class FakeInst:
    def __init__(self, name):
        self.name = name
        self.log = [f'line {i}' for i in range(30)]

    def snapshot(self):
        return dict(name=self.name, profile='direwolf', state='running', own=True, ready=True, pid=4711,
                    uptime=12.5, last_rc=None, last_error='', restarts=0, ready_port=10093)

    def get_log(self, last=None):
        return list(self.log[-last:]) if last else []


class FakeManager:
    def __init__(self, *names):
        self.inst = {n: FakeInst(n) for n in names}
        self.removed = []

    def get_instance(self, name):
        return self.inst.get(name)

    def remove_instance(self, name):
        self.removed.append(name)
        self.inst.pop(name, None)


class FakeCfg:
    def __init__(self, instances, ports):
        self.ext = [dict(name=n) for n in instances]
        self.ports = ports

    def get_ext_process_cfg(self):
        return list(self.ext)

    def set_ext_process_cfg(self, new):
        self.ext = list(new)

    def get_port_CFGs(self):
        return dict(self.ports)


def _core(mgr):
    core = fake_core()
    core.get_ext_process = lambda: mgr
    return core


class TestExtUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ext_process.ext_ui_port'
    AREA = 'ext'
    SAMPLE_ARGS = {'name': 'dw1', 'lines': 5, 'path': '/nonexistent-popt-test/direwolf.conf', 'inst': {},
                   'call': 'MD1ABC', 'port': 1}

    def setUp(self):
        from core.ext_process import direwolf_conf
        ext_ui_port._AUDIO.clear()
        patcher = mock.patch.object(direwolf_conf, 'list_audio_devices', return_value=([], 'not_found'))
        patcher.start()             # ext.dw_audio: no arecord in the contract run
        self.addCleanup(patcher.stop)
        self.addCleanup(ext_ui_port._AUDIO.clear)

    def make_core(self):
        return _core(FakeManager('dw1'))


class Base(unittest.TestCase):
    def setUp(self):
        self.mgr = FakeManager('dw1', 'dw2')
        self.cfg = FakeCfg(['dw1', 'dw2'], {1: {'parm_ext_instance': 'dw1'}, 2: {}})
        patcher = mock.patch.object(ext_ui_port, '_cfg', lambda: self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.core = _core(self.mgr)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, cmd, **args):
        self.admin.call(cmd, **args)
        for _ in range(300):                # slow: the worker thread runs it, the tasker round sends job_done
            tasker_round(self.core)
            done = [f for k, f in self.rec.got if k == 'job_done']
            if done:
                return done[-1]
            threading.Event().wait(0.01)
        self.fail('no job_done')


class TestInstance(Base):
    def test_state_and_last_lines(self):
        got = self.admin.query('ext.instance', name='dw1', lines=3)
        self.assertTrue(got['found'])
        self.assertEqual(got['state']['state'], 'running')
        self.assertEqual(list(got['log']), ['line 27', 'line 28', 'line 29'])

    def test_unknown_and_no_manager(self):
        got = self.admin.query('ext.instance', name='nope')
        self.assertEqual((got['found'], got['state'], len(got['log'])), (False, None, 0))
        self.core.get_ext_process = lambda: None
        self.assertFalse(self.admin.query('ext.instance', name='dw1')['found'])

    def test_lines_bounds(self):
        for bad in (-1, ext_ui_port.LOG_LINES_MAX + 1):
            with self.subTest(bad), self.assertRaises(Exception):
                self.admin.query('ext.instance', name='dw1', lines=bad)


class TestRelease(Base):
    def test_free_instance_goes(self):
        done = self.run_job('ext.release', name='dw2')
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.mgr.removed, ['dw2'])
        self.assertEqual([i['name'] for i in self.cfg.ext], ['dw1'])

    def test_in_use_refused(self):
        done = self.run_job('ext.release', name='dw1')
        self.assertFalse(done['ok'])
        self.assertIn('still used by a port', done['error'])
        self.assertEqual(self.mgr.removed, [])

    def test_unknown_refused(self):
        done = self.run_job('ext.release', name='dw9')
        self.assertFalse(done['ok'])
        self.assertIn('no instance dw9', done['error'])


class TestControl(Base):
    """ R56 (DEV-Config): the buttons of the Dire Wolf tab - start/stop/restart and ending a leftover """

    def setUp(self):
        super().setUp()
        self.mgr.done = []
        for verb in ('start', 'stop', 'restart'):
            setattr(self.mgr, verb, lambda name, verb=verb: self.mgr.done.append((verb, name)))
        self.mgr.end_leftover = lambda name, pid: self.mgr.done.append(('end', name, pid)) or (
            'ended' if pid == 4711 else 'changed')

    def run_job(self, cmd, **args):
        self.rec.got.clear()                # Base.run_job answers with the last job_done received
        return super().run_job(cmd, **args)

    def test_buttons(self):
        for verb in ('start', 'stop', 'restart'):
            done = self.run_job(f'ext.{verb}', name='dw1')
            self.assertTrue(done['ok'], done)
        self.assertEqual(self.mgr.done, [('start', 'dw1'), ('stop', 'dw1'), ('restart', 'dw1')])

    def test_unknown_instance(self):
        """ counter-check: an instance the manager does not have is refused, nothing runs """
        done = self.run_job('ext.start', name='dw9')
        self.assertFalse(done['ok'])
        self.assertIn('no instance dw9', done['error'])
        self.assertEqual(self.mgr.done, [])

    def test_end_leftover(self):
        self.assertTrue(self.run_job('ext.end_leftover', name='dw1', pid=4711)['ok'])
        done = self.run_job('ext.end_leftover', name='dw1', pid=4712)          # no longer the leftover
        self.assertFalse(done['ok'])
        self.assertIn('changed', done['error'])
        self.assertFalse(self.run_job('ext.end_leftover', name='dw1', pid=1)['ok'])   # never init
        self.assertEqual(self.mgr.done, [('end', 'dw1', 4711), ('end', 'dw1', 4712)])

    def test_admin_local_slow(self):
        for name in ('ext.start', 'ext.stop', 'ext.restart', 'ext.end_leftover'):
            cmd = COMMANDS[name]
            self.assertEqual((cmd.role, cmd.local_only, cmd.slow), ('admin', True, True), name)
        with self.assertRaises(CommandRefused):
            LocalClient(self.core, role='operator').call('ext.stop', name='dw1')


class TestRoles(unittest.TestCase):
    def test_admin_local_only(self):
        self.assertEqual((QUERIES['ext.instance'].role, COMMANDS['ext.release'].role), ('admin', 'admin'))
        self.assertTrue(COMMANDS['ext.release'].slow)

    def test_operator_and_net_refused(self):
        core = _core(FakeManager('dw1'))
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        op = LocalClient(core, role='operator')
        with self.assertRaises(QueryRefused):
            op.query('ext.instance', name='dw1')
        with self.assertRaises(CommandRefused):
            op.call('ext.release', name='dw1')
        net = NetSession(core, 'operator')
        with self.assertRaises(QueryRefused):
            net.query('ext.instance', name='dw1')
        with self.assertRaises(CommandRefused):
            net.call('ext.release', name='dw1')


if __name__ == '__main__':
    unittest.main()
