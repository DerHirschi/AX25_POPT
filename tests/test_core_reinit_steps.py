"""DEV-Core: teardown steps at port reinit, warning about dropped monitor frames."""
import types
import unittest
from unittest import mock

from core.core_buffers import BoundedBuffer
from core.port_manager import PortManager
from core import popt_core as popt_core_mod


class _Coord:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def run(self, port_id=None, deadline=None):
        self.calls.append(port_id)
        if self.fail:
            raise RuntimeError('boom')
        return dict(done=['bbs_fwd'], forced=[], seconds=0.5)


def _pm(handler, ports=(1,)):
    return types.SimpleNamespace(_popt_handler=handler, is_lent=lambda pid: False,     # 45c: PortManager.is_lent
                                 ax25_ports={p: object() for p in ports})


class TestReinitShutdownSteps(unittest.TestCase):

    def test_runs_for_port(self):
        coord = _Coord()
        handler = types.SimpleNamespace(get_shutdown_coordinator=lambda: coord)
        PortManager._run_shutdown_steps(_pm(handler), 1)
        self.assertEqual(coord.calls, [1])

    def test_unknown_port_skipped(self):
        coord = _Coord()
        handler = types.SimpleNamespace(get_shutdown_coordinator=lambda: coord)
        PortManager._run_shutdown_steps(_pm(handler), 7)
        self.assertEqual(coord.calls, [])

    def test_handler_without_coordinator(self):
        PortManager._run_shutdown_steps(_pm(types.SimpleNamespace()), 1)

    def test_failing_coordinator_does_not_stop_reinit(self):
        coord = _Coord(fail=True)
        handler = types.SimpleNamespace(get_shutdown_coordinator=lambda: coord)
        PortManager._run_shutdown_steps(_pm(handler), 1)
        self.assertEqual(coord.calls, [1])

    def test_reinit_calls_steps_before_close(self):
        order = []
        handler = types.SimpleNamespace(api=mock.Mock())
        pm = types.SimpleNamespace(
            _popt_handler=handler, ax25_ports={}, is_lent=lambda pid: False,
            _run_shutdown_steps=lambda pid: order.append(('steps', pid)),
            close_port=lambda pid: order.append(('close', pid)),
            init_port=lambda port_id: False)
        pm._reinit_port = lambda pid: PortManager._reinit_port(pm, pid)
        pm._reinit_lock = __import__('threading').RLock()
        with mock.patch('core.port_manager.time.sleep'), \
                mock.patch('core.port_manager.POPT_CFG.get_port_CFGs', return_value={}):
            PortManager._reinit_port_th(pm, 2)
        self.assertEqual(order, [('steps', 2), ('close', 2)])


class TestMultiChReinit(unittest.TestCase):
    """ R17 C4: a Multi-CH master restart takes its slaves along (close first, start after). """

    CFGS = {
        0: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 0},     # master
        1: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 0},     # slave
        2: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 0},     # slave, not running
        3: {'parm_kiss_multi_ch': False, 'parm_kiss_multi_master': 0},    # no Multi-CH
        4: {'parm_kiss_multi_ch': True, 'parm_kiss_multi_master': 5},     # other master
    }

    def test_slave_ids(self):
        from core.port_manager import multi_ch_slave_ids
        self.assertEqual(multi_ch_slave_ids(self.CFGS, 0), [1, 2])
        self.assertEqual(multi_ch_slave_ids(self.CFGS, 1), [])
        self.assertEqual(multi_ch_slave_ids(None, 0), [])

    def test_master_reinit_order(self):
        order = []
        port = mock.Mock()
        pm = types.SimpleNamespace(_popt_handler=types.SimpleNamespace(api=mock.Mock()),
                                   ax25_ports={0: port, 1: port}, is_lent=lambda pid: False)

        def close(pid):
            order.append(('close', pid))
            pm.ax25_ports.pop(pid, None)

        def init(port_id):
            order.append(('init', port_id))
            pm.ax25_ports[port_id] = port
            return True
        pm._run_shutdown_steps = lambda pid: order.append(('steps', pid))
        pm.close_port = close
        pm.init_port = init
        pm._start_reinit_port = lambda pid: PortManager._start_reinit_port(pm, pid)
        with mock.patch('core.port_manager.time.sleep'), \
                mock.patch('core.port_manager.POPT_CFG.get_port_CFGs', return_value=self.CFGS):
            PortManager._reinit_port(pm, 0)
        self.assertEqual(order, [('steps', 1), ('close', 1), ('steps', 0), ('close', 0), ('init', 0),
                                 ('init', 1), ('init', 2)])
        self.assertEqual(sorted(pm.ax25_ports), [0, 1, 2])

    def test_slave_only_reinit_leaves_master(self):
        # K2 (AX25>CORE-7, fixed in ax25Port_MultiCH_TNC 68080993): a slave restarts alone
        order = []
        master, slave = mock.Mock(), mock.Mock()
        # R43: a reinit takes the global incoming mode (_glb_port_blocking, here 'allow' = 0), never 0 by itself
        pm = types.SimpleNamespace(_popt_handler=types.SimpleNamespace(api=mock.Mock()),
                                   ax25_ports={0: master, 1: slave}, is_lent=lambda pid: False,
                                   _glb_port_blocking=0)

        def close(pid):
            order.append(('close', pid))
            pm.ax25_ports.pop(pid, None)

        def init(port_id):
            order.append(('init', port_id))
            pm.ax25_ports[port_id] = mock.Mock()
            return True
        pm._run_shutdown_steps = lambda pid: order.append(('steps', pid))
        pm.close_port = close
        pm.init_port = init
        pm._start_reinit_port = lambda pid: PortManager._start_reinit_port(pm, pid)
        with mock.patch('core.port_manager.time.sleep'), \
                mock.patch('core.port_manager.POPT_CFG.get_port_CFGs', return_value=self.CFGS):
            PortManager._reinit_port(pm, 1)
        self.assertEqual(order, [('steps', 1), ('close', 1), ('init', 1)])
        self.assertIs(pm.ax25_ports[0], master)
        pm.ax25_ports[1].set_block_incoming_conn.assert_called_once_with(0)

    def test_reinits_run_one_at_a_time(self):
        import threading
        inside, overlap = [], []

        def work(pid):
            if inside:
                overlap.append(pid)
            inside.append(pid)
            threading.Event().wait(0.05)
            inside.remove(pid)
        pm = types.SimpleNamespace(_reinit_lock=threading.RLock(), _reinit_port=work)
        ths = [threading.Thread(target=PortManager._reinit_port_th, args=(pm, i)) for i in range(3)]
        for th in ths:
            th.start()
        for th in ths:
            th.join(5)
        self.assertEqual(overlap, [])


class TestMonDropReport(unittest.TestCase):

    def _core(self):
        mon = BoundedBuffer(2)
        rmon = BoundedBuffer(2)
        return types.SimpleNamespace(_monitor_buffer=mon, _remote_monitor_buffer_tx=rmon,
                                     _mon_drop_report_t=0.0)

    def test_warns_once_per_minute_only_if_dropped(self):
        core = self._core()
        task = popt_core_mod.PoPTCore.mon_drop_report_task
        with mock.patch.object(popt_core_mod.time, 'monotonic', return_value=100.0), \
                mock.patch.object(popt_core_mod.logger, 'warning') as warn:
            task(core)                       # nothing dropped
            self.assertEqual(warn.call_count, 0)
        for i in range(5):
            core._monitor_buffer.buffer_write(i)
        with mock.patch.object(popt_core_mod.time, 'monotonic', return_value=130.0), \
                mock.patch.object(popt_core_mod.logger, 'warning') as warn:
            task(core)                       # within the minute: silent
            self.assertEqual(warn.call_count, 0)
        with mock.patch.object(popt_core_mod.time, 'monotonic', return_value=161.0), \
                mock.patch.object(popt_core_mod.logger, 'warning') as warn:
            task(core)
            self.assertEqual(warn.call_count, 1)
            self.assertIn('3 frames dropped', warn.call_args[0][0])
        self.assertEqual(core._monitor_buffer.get_dropped(), 0)


if __name__ == '__main__':
    unittest.main()
