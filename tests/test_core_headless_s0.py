"""
Headless S0 (DEV-Plan-Headless): sign of life in the log, no GUI monitor buffer without GUI.
"""
import unittest
from unittest import mock

from core.core_buffers import BoundedBuffer


class _Port:
    def __init__(self, running, conns):
        self.device_is_running = running
        self.connections = conns


class _Core:
    def __init__(self):
        self.is_running = True
        self.port_manager = mock.Mock()
        self.port_manager.ax25_ports = {
            0: _Port(True, {'a': object(), 'b': None}),
            1: _Port(False, {}),
            2: _Port(True, {'c': object()}),
        }
        self.connection_manager = mock.Mock()
        self.connection_manager.l4_sessions = {'x': object()}


class TestHeartbeat(unittest.TestCase):

    def test_status_counts(self):
        from core.headless_status import collect_status
        st = collect_status(_Core())
        self.assertEqual(st['ports'], 3)
        self.assertEqual(st['ports_running'], 2)
        self.assertEqual(st['connections'], 3)     # 2 port connections + 1 L4 session
        self.assertGreaterEqual(st['threads'], 1)

    def test_status_without_managers(self):
        from core.headless_status import collect_status
        st = collect_status(object())
        self.assertEqual((st['ports'], st['ports_running'], st['connections']), (0, 0, 0))

    def test_interval(self):
        from core.headless_status import Heartbeat
        now = [1000.0]
        lines = []
        hb = Heartbeat(15, clock=lambda: now[0], log=lines.append)
        self.assertIsNone(hb.tick(_Core()))
        now[0] += 14 * 60
        self.assertIsNone(hb.tick(_Core()))
        now[0] += 61
        line = hb.tick(_Core())
        self.assertIn('ports 2/3', line)
        self.assertIn('connections 3', line)
        self.assertIn('running 00h15m', line)
        self.assertEqual(len(lines), 1)
        self.assertIsNone(hb.tick(_Core()))         # next one only after another 15 min

    def test_off(self):
        from core.headless_status import Heartbeat
        now = [0.0]
        hb = Heartbeat(0, clock=lambda: now[0], log=self.fail)
        now[0] += 10 ** 6
        self.assertFalse(hb.enabled)
        self.assertIsNone(hb.tick(_Core()))

    def test_broken_core_does_not_raise(self):
        from core.headless_status import Heartbeat
        now = [0.0]
        hb = Heartbeat(1, clock=lambda: now[0], log=self.fail)

        class _Bad:
            @property
            def port_manager(self):
                raise RuntimeError('boom')

        now[0] += 120
        self.assertIsNone(hb.tick(_Bad()))

    def test_uptime_fmt(self):
        from core.headless_status import fmt_uptime
        self.assertEqual(fmt_uptime(59), '00h00m')
        self.assertEqual(fmt_uptime(3 * 3600 + 5 * 60), '03h05m')
        self.assertEqual(fmt_uptime(2 * 86400 + 3600), '2d 01h00m')

    def test_run_core_ticks(self):
        import threading
        from core.headless import ShutdownRequest, run_core

        class _HB:
            n = 0

            def tick(self, _core):
                self.n += 1

        class _C(_Core):
            def close_popt(self):
                pass

        hb = _HB()
        req = ShutdownRequest(exit_fnc=lambda c: None)
        threading.Timer(0.2, req.request, args=('test',)).start()
        run_core(_C(), req, poll=0.02, heartbeat=hb)
        self.assertGreater(hb.n, 0)


class TestMonitorBufferWithoutGui(unittest.TestCase):

    def _core(self, gui_app, gui=None):
        from core.popt_core import PoPTCore
        core = PoPTCore.__new__(PoPTCore)       # no init: only the monitor path is tested
        core._gui_app = gui_app
        core._gui = gui
        core._monitor_buffer = BoundedBuffer(5)
        core._remote_monitor_buffer_tx = BoundedBuffer(5)
        core._cliMon_manager = mock.Mock()
        return core

    def _feed(self, core, n):
        with mock.patch('core.popt_core.MON_DECODER'):
            for i in range(n):
                core.update_monitor({'nr': i})

    def test_no_gui_no_monitor_buffer(self):
        core = self._core(gui_app=False)
        self._feed(core, 20)
        self.assertEqual(core._monitor_buffer.length, 0)
        self.assertEqual(core._monitor_buffer.get_dropped(), 0)
        # the CLI monitor still gets the frames; the remote (PRP) monitor only while a connection reads it (N174 R2)
        self.assertEqual(core._remote_monitor_buffer_tx.length, 0)
        core._remote_mon_wanted = True
        self._feed(core, 20)
        self.assertEqual(core._remote_monitor_buffer_tx.length, 5)
        core._cliMon_manager.add_mon_to_buffer.reset_mock()
        self._feed(core, 20)
        self.assertEqual(core._cliMon_manager.add_mon_to_buffer.call_count, 20)

    def test_gui_app_keeps_buffer(self):
        core = self._core(gui_app=True)
        self._feed(core, 3)
        self.assertEqual(core._monitor_buffer.length, 3)

    def test_attached_gui_keeps_buffer(self):
        core = self._core(gui_app=False, gui=object())
        self._feed(core, 3)
        self.assertEqual(core._monitor_buffer.length, 3)


class TestArgs(unittest.TestCase):

    def test_heartbeat_arg(self):
        from PoPT import parse_args
        self.assertIsNone(parse_args([]).heartbeat)
        self.assertEqual(parse_args(['--heartbeat', '0']).heartbeat, 0)
        self.assertEqual(parse_args(['--nogui', '--heartbeat', '5']).heartbeat, 5)


if __name__ == '__main__':
    unittest.main()
