"""
R41 blocker: TelnetPort and TNC2EMUPort kept the ident of their loop thread in an attribute named _port_thread,
which hid the method AX25Port._port_thread(); request_conn_task (CLI quit via request_conn_disco) then failed with
"TypeError: 'int' object is not callable". The attribute is now _port_thread_ident on both port types.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import threading
import unittest

import tests.test_telnet_port as tp
import tests.test_tnc_emu_port as ep


def _telnet_port():
    from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
    tp.setup_popt_cfg(tp.TestTelnetPort.PORT_ID)
    return TelnetPort(tp.TestTelnetPort.PORT_ID, tp.make_handler(), server_factory=tp.FakeServer)


def _emu_port():
    from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
    ep.setup_port_cfg()
    return TNC2EMUPort(ep.PORT_ID, ep.make_handler())


class _Base:
    def make_port(self):
        raise NotImplementedError

    def setUp(self):
        self.port = self.make_port()
        self.port._rx()             # the first round stores the ident of the loop thread
        self.jobs = []

    def tearDown(self):
        self.port.close_device()

    def job(self, *args):
        self.jobs.append(args)

    def test_port_thread_is_still_the_method(self):
        self.assertTrue(callable(self.port._port_thread))
        self.assertEqual(self.port._port_thread_ident, threading.get_ident())

    def test_request_conn_task_runs_at_once_without_loop(self):
        self.assertTrue(self.port.request_conn_task('c', self.job, (1,)))
        self.assertEqual(self.jobs, [(1,)])

    def test_request_conn_task_in_the_loop_thread(self):
        self.port._loop_thread = threading.current_thread()
        self.port._loop_is_running = True
        try:
            self.assertTrue(self.port.request_conn_task('c', self.job, (2,)))
        finally:
            self.port._loop_is_running = False
        self.assertEqual(self.jobs, [(2,)])

    def test_request_conn_task_from_another_thread_is_queued(self):
        self.port._loop_thread = threading.Thread(target=lambda: None)     # a loop thread that is not ours
        self.port._loop_is_running = True
        try:
            self.assertTrue(self.port.request_conn_task('c', self.job, (3,)))
            self.assertEqual(self.jobs, [])
            self.port._conn_task_drain()
        finally:
            self.port._loop_is_running = False
        self.assertEqual(self.jobs, [(3,)])


class TestTelnetPortThread(_Base, unittest.TestCase):
    def make_port(self):
        return _telnet_port()


class TestTnc2EmuPortThread(_Base, unittest.TestCase):
    def make_port(self):
        return _emu_port()


if __name__ == '__main__':
    unittest.main()
