"""DEV-Direwolf: KISSTCP port reinit when its instance comes back (AX25>DIREWOLF-1 a, c)."""
import threading
import unittest

from cfg.logger_config import logger
from core.ext_process import manager as m
from core.ext_process import port_link
from core.ext_process.core_setup import shutdown_ext_process, start_port_relink
from core.ext_process.manager import ExtProcessManager
from core.ext_process.port_link import ensure_ready, ensure_ready_safe
from core.ext_process.port_relink import PortRelinker, ports_of
from test_ext_process_manager import _Clock, _FakePopen, _Probe, _spec

PORTS = {
    0: dict(parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', 10093), parm_ext_instance='dw1'),
    1: dict(parm_PortTyp='KISSSER', parm_ext_instance=''),
    3: dict(parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', 10094), parm_ext_instance='dw2'),
    2: dict(parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', 10093), parm_ext_instance='dw1'),
    4: 'garbage',
}


class _Reinit:
    def __init__(self):
        self.calls = []
        self.event = threading.Event()
        self.fail_on = None

    def __call__(self, port_id):
        if port_id == self.fail_on:
            raise RuntimeError('boom')
        self.calls.append(port_id)
        self.event.set()


class TestPortsOf(unittest.TestCase):
    def test_ports_of(self):
        self.assertEqual(ports_of(PORTS, 'dw1'), [0, 2])
        self.assertEqual(ports_of(PORTS, 'dw2'), [3])
        self.assertEqual(ports_of(PORTS, ''), [])
        self.assertEqual(ports_of(None, 'dw1'), [])

    def test_ports_of_skips_multi_ch_slaves(self):
        # CORE>DIREWOLF-2 S1: the master reinit rebuilds its slaves
        ports = {
            1: dict(parm_ext_instance='dw1'),
            4: dict(parm_ext_instance='dw1', parm_kiss_multi_ch=True, parm_kiss_multi_master=1),
            5: dict(parm_ext_instance='dw1', parm_kiss_multi_ch=True, parm_kiss_multi_master=1),
            6: dict(parm_ext_instance='dw1', parm_kiss_multi_ch=True, parm_kiss_multi_master=9),
            7: dict(parm_ext_instance='dw1', parm_kiss_multi_ch=False, parm_kiss_multi_master=1),
            8: dict(parm_ext_instance='dw2', parm_kiss_multi_ch=True, parm_kiss_multi_master=1),
        }
        self.assertEqual(ports_of(ports, 'dw1'), [1, 6, 7])    # 6: master not bound to dw1
        self.assertEqual(ports_of(ports, 'dw2'), [8])


class TestRelinker(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.popen = _FakePopen()
        self.mgr = ExtProcessManager(clock=self.clock, probe=_Probe(), popen=self.popen)
        self.inst = self.mgr.add_instance(_spec(restart=True, autostart=True))       # no ready port: running at once
        self.reinit = _Reinit()
        self.running = True
        self.rl = PortRelinker(self.mgr, self.reinit, lambda n: ports_of(PORTS, n),
                               is_running=lambda: self.running, delay=0)

    def tearDown(self):
        self.rl.stop()

    def test_listener_only_queues_running_once(self):
        self.rl.on_state('dw1', m.STATE_CRASHED)
        self.rl.on_state('dw1', m.STATE_STARTING)
        self.assertTrue(self.rl._queue.empty())
        self.rl.on_state('dw1', m.STATE_RUNNING)
        self.rl.on_state('dw1', m.STATE_RUNNING)        # crash loop: queued once
        self.assertEqual(self.rl._queue.qsize(), 1)
        self.assertEqual(self.reinit.calls, [])         # the listener itself does nothing

    def test_relink_all_ports_of_instance(self):
        self.assertEqual(self.rl.relink('dw1'), [0, 2])
        self.assertEqual(self.reinit.calls, [0, 2])

    def test_reconnect_now_instead_of_reinit(self):
        """ PRIO 39 D2: a driver with its own reconnect (G1) only gets reconnect_now() """
        class _Port:
            def __init__(self, ok):
                self.ok, self.calls = ok, 0

            def reconnect_now(self):
                self.calls += 1
                return self.ok
        ports = {0: _Port(True), 2: _Port(False)}             # 2: reconnect off / closing -> reinit
        rl = PortRelinker(self.mgr, self.reinit, lambda n: ports_of(PORTS, n),
                          is_running=lambda: True, delay=0, get_port=ports.get)
        self.assertEqual(rl.relink('dw1'), [0, 2])
        self.assertEqual((ports[0].calls, ports[2].calls), (1, 1))
        self.assertEqual(self.reinit.calls, [2])
        old = {0: object(), 2: None}                           # before the X3b diff: no method, no port
        rl = PortRelinker(self.mgr, self.reinit, lambda n: ports_of(PORTS, n),
                          is_running=lambda: True, delay=0, get_port=old.get)
        self.assertEqual(rl.relink('dw1'), [0, 2])
        self.assertEqual(self.reinit.calls, [2, 0, 2])

    def test_reconnect_now_error_does_not_stop_others(self):
        class _Bad:
            def reconnect_now(self):
                raise RuntimeError('x')
        rl = PortRelinker(self.mgr, self.reinit, lambda n: ports_of(PORTS, n),
                          is_running=lambda: True, delay=0, get_port={0: _Bad()}.get)
        self.assertEqual(rl.relink('dw1'), [2])
        self.assertEqual(self.reinit.calls, [2])

    def test_relink_error_does_not_stop_others(self):
        self.reinit.fail_on = 0
        self.assertEqual(self.rl.relink('dw1'), [2])

    def test_no_relink_when_popt_closing(self):
        self.running = False
        self.assertEqual(self.rl.relink('dw1'), [])

    def test_bad_port_list(self):
        rl = PortRelinker(self.mgr, self.reinit, lambda n: 1 / 0, delay=0)
        self.assertEqual(rl.relink('dw1'), [])

    def test_stop_during_delay(self):
        rl = PortRelinker(self.mgr, self.reinit, lambda n: [0], delay=5, wait=lambda s: True)
        self.assertEqual(rl.relink('dw1'), [])
        self.assertEqual(self.reinit.calls, [])

    def test_crash_restart_reinits_ports(self):
        self.inst.start()                               # before the relinker: initial start
        self.rl.start()
        self.assertEqual(self.inst.state, m.STATE_RUNNING)
        self.popen.last.returncode = 1
        self.inst.tick()
        self.assertEqual(self.inst.state, m.STATE_CRASHED)
        self.clock.t += 5
        self.inst.tick()
        self.assertEqual(self.inst.state, m.STATE_RUNNING)
        self.assertTrue(self.reinit.event.wait(5))
        for _ in range(50):
            if len(self.reinit.calls) == 2:
                break
            self.reinit.event.clear()
            self.reinit.event.wait(0.1)
        self.assertEqual(self.reinit.calls, [0, 2])

    def test_stopped_relinker_ignores(self):
        self.rl.start()
        self.rl.stop()
        self.inst.start()
        self.assertEqual(self.inst.state, m.STATE_RUNNING)
        self.assertTrue(self.rl._queue.qsize() <= 1)    # only the stop marker
        self.assertEqual(self.reinit.calls, [])

    def test_start_by_port_init_no_relink(self):
        # the port waits for the instance itself: no extra reinit
        self.rl.start()
        seen = []
        self.mgr.add_state_listener(lambda n, s: seen.append((s, port_link.port_init_running(n))))
        self.assertTrue(ensure_ready(self.mgr, 0, PORTS[0], timeout=1))
        self.assertIn((m.STATE_RUNNING, True), seen)
        self.assertFalse(port_link.port_init_running('dw1'))
        self.assertTrue(self.rl._queue.empty())

    def test_safe_hook_guard_covers_sync(self):
        class _PH:
            def get_ext_process(ph):
                return self.mgr
        flags = []
        orig = port_link.sync_instance

        def spy(manager, name, cfg_list, port_cfg=None):
            flags.append(port_link.port_init_running(name))
            return orig(manager, name, cfg_list, port_cfg)
        port_link.sync_instance = spy
        try:
            ensure_ready_safe(_PH(), 0, PORTS[0], cfg_list=[])
        finally:
            port_link.sync_instance = orig
        self.assertEqual(flags, [True])
        self.assertFalse(port_link.port_init_running('dw1'))


class TestMismatchLog(unittest.TestCase):
    def test_warning_without_ports(self):
        mgr = ExtProcessManager(clock=_Clock(), probe=_Probe(), popen=_FakePopen())
        mgr.add_instance(_spec(ready_port=10093, ready_timeout=1))
        cfg = dict(PORTS[0], parm_PortParm=('127.0.0.1', 10094))
        with self.assertLogs(logger, 'DEBUG') as cm:
            ensure_ready(mgr, 0, cfg, timeout=0)
        warn = [r.getMessage() for r in cm.records if r.levelname == 'WARNING' and 'differs' in r.getMessage()]
        self.assertEqual(len(warn), 1)
        self.assertNotIn('10094', warn[0])
        self.assertNotIn('127.0.0.1', warn[0])
        self.assertTrue(any('10094' in r.getMessage() for r in cm.records if r.levelname == 'DEBUG'))


class TestCoreSetup(unittest.TestCase):
    def test_start_and_shutdown(self):
        reinit = _Reinit()

        class _PM:
            reinit_port = reinit

        class _PH:
            port_manager = _PM()
            is_running = True
        mgr = ExtProcessManager(clock=_Clock(), probe=_Probe(), popen=_FakePopen())
        self.assertIsNone(start_port_relink(mgr, _PH(), port_cfgs=lambda: PORTS))
        self.assertIsNone(start_port_relink(None, _PH()))
        mgr.add_instance(_spec())
        rl = start_port_relink(mgr, _PH(), port_cfgs=lambda: PORTS)
        self.assertIsInstance(rl, PortRelinker)
        rl._delay = 0
        rl.on_state('dw1', m.STATE_RUNNING)
        self.assertTrue(reinit.event.wait(5))
        shutdown_ext_process(mgr, timeout=1, relinker=rl)
        self.assertIsNone(rl._thread)
        self.assertNotIn(rl.on_state, mgr._state_listeners)


if __name__ == '__main__':
    unittest.main()
