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
    return types.SimpleNamespace(_popt_handler=handler,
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
            _popt_handler=handler, ax25_ports={},
            _run_shutdown_steps=lambda pid: order.append(('steps', pid)),
            close_port=lambda pid: order.append(('close', pid)),
            init_port=lambda port_id: False)
        with mock.patch('core.port_manager.time.sleep'):
            PortManager._reinit_port_th(pm, 2)
        self.assertEqual(order, [('steps', 2), ('close', 2)])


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
