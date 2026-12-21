"""
PRIO 39 G1 / X3b: device restart after a device loss (base class ax25Port + drivers, device_reopen.py).
Real port classes against the device fakes of G0 (tests/device_fakes.py), the real port loop in a thread.
Backoff shortened to 0.05 s per attempt (RECONNECT_BACKOFF_S patched).
"""
import logging
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25Error import AX25DeviceERROR
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING, DEVICE_RECONNECTING, DEVICE_FAILED, DEVICE_CLOSED
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from device_fakes import FakeKissTnc, FakeAgwpe, make_port, minimal_handler, port_cfg, tx_frame, ui_frame_bytes, \
    wait_for

FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'g1 test')


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _LoopCase(unittest.TestCase):
    """ a port with its loop running in a thread; the fake device server n_from """

    def setUp(self):
        patcher = mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (0.05,))
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, port):
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()
        self.addCleanup(self._stop, port, thread)
        return thread

    @staticmethod
    def _stop(port, thread):
        port.close()
        thread.join(3)

    def kiss_port(self, n_from=0, **cfg):
        tnc = FakeKissTnc(n_from)
        self.addCleanup(tnc.close)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, **cfg))
        return tnc, port

    @staticmethod
    def quiet_tx(port):
        """ tx()/tx_out() with the stub frame of device_fakes: no monitor, MH, port group """
        port._update_monitor = lambda **_k: None
        port._dualPort_monitor_input = lambda **_k: None
        port._mh = mock.Mock()
        return port

    def lose(self, port, tnc):
        """ the TNC side closes and accepts nobody for a while: the port goes into the backoff """
        self.assertTrue(tnc.wait_client())
        tnc.refuse()                         # no TNC any more: every reopen fails
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RECONNECTING, 3))


class TestRestart(_LoopCase):
    def test_kiss_tcp_peer_close_restarts(self):
        """ M2: the TNC/soundmodem closes the TCP link -> reconnecting -> running again, links stay """
        tnc, port = self.kiss_port(0)
        self.start(port)
        self.assertTrue(tnc.wait_client())
        self.assertEqual(port.device_state, DEVICE_RUNNING)
        old = port.device
        tnc.close_client()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and port.device is not old, 3))
        self.assertEqual(old.fileno(), -1)                  # old socket closed (no leak)
        self.assertEqual(port.device_status()['retries'], 1)
        self.assertEqual(port.device_status()['error'], '')
        # the new link carries frames
        self.quiet_tx(port).tx(tx_frame(FRAME))
        self.assertTrue(wait_for(lambda: tnc.frames))
        self.assertEqual(tnc.frames[-1], (0, FRAME))

    def test_kiss_parameters_sent_again(self):
        tnc, port = self.kiss_port(10)
        self.start(port)
        self.assertTrue(tnc.wait_client())
        self.assertTrue(wait_for(lambda: len(tnc.params) >= 5))
        tnc.close_client()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: len(tnc.params) >= 10, 3))

    def test_agwpe_server_close_restarts(self):
        agw = FakeAgwpe(20)
        self.addCleanup(agw.close)
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', agw.address))
        self.start(port)
        self.assertTrue(agw.wait_client())
        agw.close_client()
        self.assertTrue(agw.wait_client(count=2))
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and port.device_retries == 1, 3))

    def test_tx_error_branch(self):
        """ a device error in TX (tx_out) ends the loop round and restarts the device as well """
        tnc, port = self.kiss_port(30)
        self.start(port)
        self.assertTrue(tnc.wait_client())
        real = port._tx_device
        calls = []

        def broken_once(frame, tnc_channel=0):
            if not calls:
                calls.append(1)
                raise AX25DeviceERROR('send failed (test)', port)
            return real(frame, tnc_channel)

        port._tx_device = broken_once
        self.quiet_tx(port).tx(tx_frame(FRAME))
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and port.device_retries == 1, 3))
        self.assertFalse(port.ende)

    def test_backoff_attempts_counted_and_error_kept(self):
        tnc, port = self.kiss_port(40)
        self.start(port)
        self.lose(port, tnc)
        self.assertTrue(wait_for(lambda: port.device_retries >= 3, 3))
        status = port.device_status()
        self.assertEqual(status['state'], DEVICE_RECONNECTING)
        self.assertIn('connect', status['error'].lower())
        self.assertGreater(status['next_try'], 0)


class TestBackoff(_LoopCase):
    def test_close_in_backoff_is_quick(self):
        """ close() in the backoff: only flag + event, the port thread closes itself in < 0.5 s """
        tnc, port = self.kiss_port(50)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            thread = self.start(port)
            self.lose(port, tnc)
            t0 = time.monotonic()
            port.close()
            thread.join(2)
            self.assertLess(time.monotonic() - t0, 0.5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(port.ende)
        self.assertEqual(port.device_state, DEVICE_CLOSED)
        self.assertIsNone(port.device)
        port.close_device()                                 # any number of times
        port.close_device()

    def test_conn_task_runs_in_backoff(self):
        """ D6: a job from another thread (core, digi, NET/ROM) is done in the backoff, in the port thread """
        tnc, port = self.kiss_port(60)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            self.start(port)
            self.lose(port, tnc)
            done = []
            conn = SimpleNamespace(uid='MD1ABC:MD2XYZ')
            self.assertTrue(port.request_conn_task(conn, lambda: done.append(threading.current_thread())))
            self.assertTrue(wait_for(lambda: done, 1.0))
            self.assertIs(done[0], port._loop_thread)
            # the watchdog goes on as well
            port._loop_watchdog = 0
            self.assertTrue(wait_for(lambda: time.time() - port._loop_watchdog < 1, 1.0))

    def test_tx_in_backoff_is_dropped(self):
        tnc, port = self.kiss_port(70)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            self.start(port)
            self.lose(port, tnc)
            port._tx_device = mock.Mock(side_effect=AssertionError('no TX into a dead device'))
            port.tx_out(tx_frame(FRAME))
            port._tx_device.assert_not_called()
            self.assertFalse(port._group_port_running())     # no route of a port group


class TestPortGroup(unittest.TestCase):
    def test_reconnecting_member_is_no_tx_route(self):
        """ the group chooses a member that is restarting its device: the primary sends instead """
        primary, member = object.__new__(KissTCP), object.__new__(KissTCP)
        for port, port_id in ((primary, 1), (member, 2)):
            port.port_id = port_id
            port._loop_is_running = True
            port.ende = False
            port.connections = {}
        group = SimpleNamespace(choose_tx=lambda call, busy=False: (2, 'test'))
        primary.port_group, primary.dualPort_primaryPort = group, primary
        primary.portGroup_ports = {1: primary, 2: member}
        self.assertIs(primary.get_dualPort_txPort('MD2XYZ'), member)
        member._device_state = DEVICE_RECONNECTING
        self.assertIs(primary.get_dualPort_txPort('MD2XYZ'), primary)


class TestReconnectNow(_LoopCase):
    def test_skips_the_backoff(self):
        """ D2 (Dire Wolf runs again, port_relink): reconnect_now() ends the backoff wait at once """
        tnc, port = self.kiss_port(140)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            self.start(port)
            self.assertTrue(tnc.wait_client())
            tnc.close_client()
            self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RECONNECTING, 3))
            t0 = time.monotonic()
            self.assertTrue(port.reconnect_now())
            self.assertTrue(tnc.wait_client(count=2, timeout=2))
            self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 2))
            self.assertLess(time.monotonic() - t0, 1.5)

    def test_false_without_restart(self):
        tnc, port = self.kiss_port(150, parm_dev_reconnect=False)
        self.addCleanup(port.close_device)
        self.assertFalse(port.reconnect_now())
        port.close()
        tnc2, port2 = self.kiss_port(160)
        port2.close()
        self.assertFalse(port2.reconnect_now())             # closing / closed


class TestGroupReport(_LoopCase):
    def test_member_down_and_up_reported(self):
        """ AX25 review SOLL 2: the port group learns the loss at once and the restart """
        tnc, port = self.kiss_port(180)
        reports = []
        port.port_group = SimpleNamespace(set_member_up=lambda port_id, up: reports.append(up))
        self.start(port)
        self.assertTrue(tnc.wait_client())
        tnc.close_client()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING and reports and reports[-1], 3))
        self.assertIn(False, reports)
        port.port_group = None


class TestNoRestart(_LoopCase):
    def test_reconnect_off_fails(self):
        tnc, port = self.kiss_port(80, parm_dev_reconnect=False)
        thread = self.start(port)
        self.assertTrue(tnc.wait_client())
        tnc.close_client()
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(port.device_state, DEVICE_FAILED)
        self.assertIn('closed by the KISS TCP peer', port.device_error)

    def test_driver_without_restart(self):
        tnc, port = self.kiss_port(90)
        port.supports_reconnect = False
        thread = self.start(port)
        self.assertTrue(tnc.wait_client())
        tnc.close_client()
        thread.join(3)
        self.assertEqual(port.device_state, DEVICE_FAILED)

    def test_normal_close_is_closed(self):
        tnc, port = self.kiss_port(100)
        thread = self.start(port)
        self.assertTrue(tnc.wait_client())
        port.close()
        thread.join(3)
        self.assertEqual(port.device_state, DEVICE_CLOSED)

    def test_start_failure(self):
        """ U2c B1: the first open fails -> with parm_dev_reconnect the port starts in the backoff
            (tests/test_dev_start_reconnect_u2c.py); without it the port does not run (as before) """
        tnc = FakeKissTnc(110)
        tnc.close()
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address))
        self.assertTrue(port._loop_is_running)
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_dev_reconnect=False))
        self.assertFalse(port._loop_is_running)
        self.assertEqual(port.device_state, DEVICE_CLOSED)


class TestMultiChannel(_LoopCase):
    def test_master_restarts_slave_mirrors(self):
        tnc = FakeKissTnc(120)
        self.addCleanup(tnc.close)
        master = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True))
        handler = minimal_handler()
        handler.get_port_by_index = lambda port_id: master if port_id == 7 else None
        slave = make_port(KissTCP, port_cfg(8, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True,
                                            parm_kiss_multi_master=7, parm_kiss_channel=1), handler)
        self.assertIs(slave.device, master.device)
        self.assertEqual(master.multi_ch_tnc.slave_ports(), [slave])
        self.start(master)
        self.assertTrue(tnc.wait_client())
        raw_before = len(tnc.raw_in)
        old = master.device
        tnc.close_client()
        self.assertTrue(tnc.wait_client(count=2))
        self.assertTrue(wait_for(lambda: master.device_state == DEVICE_RUNNING and master.device is not old, 3))
        self.assertEqual(slave.device_state, DEVICE_RUNNING)
        self.assertIs(slave.device, master.device)            # slave uses the new handle
        self.assertFalse(slave.ende)
        # TXD frame of the slave channel (0x11) again on the new link
        self.assertTrue(wait_for(lambda: b'\xc0\x11' in bytes(tnc.raw_in[raw_before:]), 2))

    def test_slave_tx_in_master_backoff_dropped_slave_stays_open(self):
        """ AX25 review MUSS 1: a slave's tx_out in the master's backoff is dropped (property device_state),
            the slave is not closed; after the restart it sends on the new handle """
        tnc = FakeKissTnc(170)
        self.addCleanup(tnc.close)
        master = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True))
        handler = minimal_handler()
        handler.get_port_by_index = lambda port_id: master if port_id == 7 else None
        slave = self.quiet_tx(make_port(KissTCP, port_cfg(8, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True,
                                                          parm_kiss_multi_master=7, parm_kiss_channel=1), handler))
        self.quiet_tx(master)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (0.6,)):
            self.start(master)
            self.assertTrue(tnc.wait_client())
            tnc.close_client()
            self.assertTrue(wait_for(lambda: master.device_state == DEVICE_RECONNECTING, 3))
            sent = []
            real = slave._tx_device
            slave._tx_device = lambda frame, ch=0: sent.append(frame) or real(frame, ch)
            slave.tx_out(tx_frame(FRAME), 1)
            self.assertEqual(sent, [])                          # dropped, not into the old handle
            self.assertTrue(slave._loop_is_running)
            self.assertFalse(slave.ende)
            self.assertTrue(tnc.wait_client(count=2))
            self.assertTrue(wait_for(lambda: master.device_state == DEVICE_RUNNING, 3))
            slave.tx_out(tx_frame(FRAME), 1)
            self.assertEqual(len(sent), 1)
            self.assertTrue(wait_for(lambda: (1, FRAME) in tnc.frames, 2))

    def test_slave_mirrors_reconnecting(self):
        tnc = FakeKissTnc(130)
        self.addCleanup(tnc.close)
        master = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True))
        handler = minimal_handler()
        handler.get_port_by_index = lambda port_id: master if port_id == 7 else None
        slave = make_port(KissTCP, port_cfg(8, 'KISSTCP', tnc.address, parm_kiss_multi_ch=True,
                                            parm_kiss_multi_master=7, parm_kiss_channel=1), handler)
        self.assertFalse(slave._reconnect_enabled())             # the master restarts the device
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            self.start(master)
            self.lose(master, tnc)
            self.assertEqual(slave.device_state, DEVICE_RECONNECTING)
            self.assertEqual(slave.device_status()['state'], DEVICE_RECONNECTING)
            done = []
            conn = SimpleNamespace(uid='MD1ABC:MD2XYZ')
            slave.request_conn_task(conn, lambda: done.append(1))
            self.assertTrue(wait_for(lambda: done, 1.0))       # slave jobs go on in the master's backoff


if __name__ == '__main__':
    unittest.main()
