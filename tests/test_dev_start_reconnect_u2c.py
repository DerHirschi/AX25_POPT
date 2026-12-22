"""
U2c (DIREWOLF>TNC-5), device ports in long operation:
* B1: the device is not there when PoPT starts (e.g. Direwolf after a VM boot). With parm_dev_reconnect the
  port starts in the backoff (DEVICE_RECONNECTING), PortManager keeps it, the port thread opens the device when
  it comes. Nothing is sent and nothing piles up meanwhile; closing the port or PoPT ends the backoff at once.
  Without parm_dev_reconnect the port does not run (as before).
* B2: 'no KISS frame' is logged throttled, the bytes only at DEBUG.
* B4: the INIT lines of the drivers are DEBUG while restarting.
Real port classes against the device fakes (tests/device_fakes.py); backoff shortened to 0.05 s except in the
long test (POPT_LONG_TESTS=1: the server comes 30 s after the start, real backoff with cap 5 s).
"""
import logging
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2 import ax25Kiss as kiss_mod
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports import ax25Port_AX25Kernel as kernel_mod
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_AX25Kernel import AX25KernelDEV
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING, DEVICE_RECONNECTING, DEVICE_CLOSED
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial
from core import port_manager as pm_mod
from core.port_manager import PortManager
from device_fakes import FakeKissTnc, FakeAgwpe, make_port, minimal_handler, port_cfg, tx_frame, ui_frame_bytes, wait_for
from gui.settings.port_settings import model as pset_model

FRAME = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'u2c test')
LONG = os.environ.get('POPT_LONG_TESTS') == '1'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def free_address(fake_cls, n_from):
    """ an address where nothing listens now, and a factory for the server that comes later on it """
    probe = fake_cls(n_from)
    address = probe.address
    probe.close()
    return address


class _Case(unittest.TestCase):
    backoff = (0.05,)

    def setUp(self):
        if self.backoff is not None:
            patcher = mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', self.backoff)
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

    def later_server(self, fake_cls, n_from, address):
        server = fake_cls(n_from)
        self.addCleanup(server.close)
        if server.address != address:
            self.skipTest('test port taken meanwhile')
        return server


class TestStartBackoff(_Case):
    def test_kiss_tcp_server_comes_later(self):
        """ B1: Direwolf/the fake server is not there at the start; the port runs as soon as it comes """
        address = free_address(FakeKissTnc, 40)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        self.assertTrue(port._loop_is_running)
        self.assertIsNone(port.device)
        self.assertIn('start:', port.device_error)
        self.start(port)
        self.assertTrue(wait_for(lambda: port.device_retries >= 3, 3))     # tries on and on
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        tnc = self.later_server(FakeKissTnc, 40, address)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 3))
        self.assertTrue(tnc.wait_client())

    def test_counterprobe_no_reconnect(self):
        """ parm_dev_reconnect off: as before, the port does not run and never connects """
        address = free_address(FakeKissTnc, 60)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_dev_reconnect=False))
        self.assertFalse(port._loop_is_running)
        self.assertEqual(port.device_state, DEVICE_CLOSED)
        thread = self.start(port)
        thread.join(1)
        self.assertFalse(thread.is_alive())
        tnc = self.later_server(FakeKissTnc, 60, address)
        time.sleep(0.3)
        self.assertEqual(tnc.accepted, 0)

    def test_close_ends_backoff_at_once(self):
        """ switching the port off / PoPT ends: the backoff ends at once, the thread ends (no leak) """
        address = free_address(FakeKissTnc, 80)
        with mock.patch.object(port_mod, 'RECONNECT_BACKOFF_S', (30,)):
            port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
            thread = threading.Thread(target=port.port_tasker, daemon=True)
            thread.start()
            self.assertTrue(wait_for(lambda: getattr(port, 'device_next_try', 0) > 0, 2))
            t0 = time.monotonic()
            port.close()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertLess(time.monotonic() - t0, 2)
        self.assertTrue(port.ende)

    def test_close_before_the_thread_starts(self):
        address = free_address(FakeKissTnc, 100)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        port.close()                             # e.g. reinit right after the start
        thread = threading.Thread(target=port.port_tasker, daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_nothing_sent_nothing_piles_up(self):
        address = free_address(FakeKissTnc, 120)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address))
        sent = []
        port._tx_device = lambda frame, tnc_channel=0: sent.append(frame)
        port.tx_out(tx_frame(FRAME))
        self.assertEqual(sent, [])
        for _ in range(500):                     # e.g. beacons for days
            port._unProto_buf.buffer_write(tx_frame(FRAME))
            port._digi_buf.buffer_write(tx_frame(FRAME))
        echo = SimpleNamespace(tx_buff=[tx_frame(FRAME)] * 50)
        port._popt_handler.port_manager.rx_echo[7] = echo
        port._backoff_tick()
        self.assertTrue(port._unProto_buf.is_empty and port._digi_buf.is_empty)
        self.assertEqual(echo.tx_buff, [])

    def test_all_device_drivers(self):
        """ KISS serial, AGWPE, AX25 kernel start in the backoff too """
        agw = free_address(FakeAgwpe, 140)
        port = make_port(AGWPE_TCP, port_cfg(8, 'AGWPE-TCP', agw))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        port = make_port(KISSSerial, port_cfg(9, 'KISSSER', ('/dev/nonexistent-popt-u2c', 9600)))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        sock_mod = SimpleNamespace(socket=mock.Mock(side_effect=PermissionError(1, 'Operation not permitted')),
                                   AF_PACKET=17, SOCK_RAW=3, htons=lambda v: v, timeout=OSError)
        with mock.patch.object(kernel_mod, 'socket', sock_mod):
            port = make_port(AX25KernelDEV, port_cfg(10, 'AX25KERNEL', ('ax9', 0)))
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)


@unittest.skipUnless(LONG, 'long test: POPT_LONG_TESTS=1 (about 35 s)')
class TestServer30sLater(_Case):
    backoff = None                              # the real backoff 1-2-5-10-30 s, cap 5 s

    def test_direwolf_30s_after_start(self):
        address = free_address(FakeKissTnc, 160)
        port = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_dev_backoff_max=5))
        self.start(port)
        time.sleep(30)
        self.assertEqual(port.device_state, DEVICE_RECONNECTING)
        tnc = self.later_server(FakeKissTnc, 160, address)
        self.assertTrue(wait_for(lambda: port.device_state == DEVICE_RUNNING, 7))
        self.assertTrue(tnc.wait_client())


class FakeDevice:
    """ AX25DeviceTAB entry: a port whose first open failed """
    def __init__(self, port_id, handler, state=DEVICE_RECONNECTING):
        self.port_id = port_id
        self.device_is_running = False
        self.device_state = state
        self.device_error = 'start: refused'
        self.closed = False

    def is_multi_ch_slave(self):
        return False

    def port_tasker(self):
        pass

    def close(self):
        self.closed = True


class TestPortManagerKeeps(unittest.TestCase):
    def manager(self, state):
        pm = PortManager.__new__(PortManager)
        msgs = []
        pm._popt_handler = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=msgs.append),
                                           pipe_manager=mock.Mock())
        pm._thread_manager = SimpleNamespace(add_thread=lambda th: True)
        pm.ax25_ports, pm.rx_echo, pm._lent, pm._closing = {}, {}, {}, False
        pm._regroup = lambda: None
        made = []
        cls = lambda port_id, handler: made.append(FakeDevice(port_id, handler, state)) or made[-1]
        for target, name, kw in ((pm_mod, 'AX25DeviceTAB', {'new': {'KISSTCP': cls}}),
                                 (pm_mod.POPT_CFG, 'get_port_CFG_fm_id',
                                  {'return_value': {'parm_PortTyp': 'KISSTCP'}}),
                                 (pm_mod, 'apply_links', {'new': lambda *a: None})):
            patcher = mock.patch.object(target, name, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)
        return pm, msgs, made

    def test_reconnecting_port_is_kept(self):
        pm, msgs, made = self.manager(DEVICE_RECONNECTING)
        self.assertTrue(pm.init_port(3))
        self.assertIs(pm.ax25_ports[3], made[0])
        self.assertFalse(made[0].closed)
        self.assertTrue(any('3' in m for m in msgs))

    def test_counterprobe_failed_port_dropped(self):
        pm, _msgs, made = self.manager('')
        self.assertFalse(pm.init_port(3))
        self.assertNotIn(3, pm.ax25_ports)
        self.assertTrue(made[0].closed)


class Slaves(PortManager):
    """ PortManager without core for start_missing_slaves (review CORE>TNC-5 S1) """
    def __init__(self, ports):
        self.ax25_ports = dict(ports)
        self._reinit_lock = threading.RLock()
        self._lent, self._closing = {}, False
        self.started = []

    def _start_reinit_port(self, port_id):
        self.started.append(port_id)
        self.ax25_ports[port_id] = object()


class TestMissingSlaves(unittest.TestCase):
    def setUp(self):
        for target, name, kw in ((pm_mod, 'multi_ch_slave_ids', {'side_effect': lambda cfgs, mid: [5, 6]}),
                                 (pm_mod.POPT_CFG, 'get_port_CFGs', {'return_value': {}})):
            patcher = mock.patch.object(target, name, **kw)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.pm = Slaves({4: SimpleNamespace(device_is_running=True), 6: object()})

    def test_missing_slave_started(self):
        self.pm._start_missing_slaves_now(4)
        self.assertEqual(self.pm.started, [5])          # 6 runs already

    def test_not_when_closing_lent_or_master_down(self):
        self.pm._closing = True
        self.pm._start_missing_slaves_now(4)
        self.pm._closing = False
        self.pm._lent[4] = ([5, 6], None)
        self.pm._start_missing_slaves_now(4)
        self.pm._lent.clear()
        self.pm.ax25_ports[4] = SimpleNamespace(device_is_running=False)
        self.pm._start_missing_slaves_now(4)
        self.assertEqual(self.pm.started, [])

    def test_no_thread_without_channel_ports(self):
        with mock.patch.object(pm_mod, 'multi_ch_slave_ids', return_value=[]), \
                mock.patch.object(pm_mod.threading, 'Thread') as thread:
            self.pm.start_missing_slaves(4)
        thread.assert_not_called()

    def test_threaded(self):
        done = threading.Event()
        with mock.patch.object(Slaves, '_start_missing_slaves_now', side_effect=lambda mid: done.set()):
            self.pm.start_missing_slaves(4)
            self.assertTrue(done.wait(2))

    def test_master_reopened_triggers(self):
        from ax25.ax25_ports.ax25Port_MultiCH_TNC import MultiChannelTNC
        calls = []
        mc = SimpleNamespace(slave_ports=lambda: [], _my_port=SimpleNamespace(port_id=4), _logTag='',
                             _popt_handler=SimpleNamespace(
                                 port_manager=SimpleNamespace(start_missing_slaves=calls.append)))
        mc._start_missing_slaves = lambda: MultiChannelTNC._start_missing_slaves(mc)
        MultiChannelTNC.master_reopened(mc)
        self.assertEqual(calls, [4])


class ChannelManager(Slaves):
    """ builds the real slave port objects (KissTCP channel ports of the master) like init_port """
    def __init__(self, ports, handler, slave_cfgs):
        super().__init__(ports)
        self._handler, self._slave_cfgs = handler, slave_cfgs

    def _start_reinit_port(self, port_id):
        port = make_port(KissTCP, self._slave_cfgs[port_id], self._handler)
        if port.device_is_running:              # init_port keeps only a running slave
            self.ax25_ports[port_id] = port
            self.started.append(port_id)


class TestChannelsAfterMaster(_Case):
    def test_master_missing_at_start_all_channels_run_later(self):
        """ Koordination U2c: the master's device is missing at the start, its channel ports cannot start;
            the device comes later -> the master runs and all channels run (same handle, their parameters) """
        address = free_address(FakeKissTnc, 200)
        handler = minimal_handler()
        slave_cfgs = {sid: port_cfg(sid, 'KISSTCP', address, parm_kiss_multi_ch=True, parm_kiss_multi_master=7,
                                    parm_kiss_channel=sid - 7) for sid in (8, 9)}
        master = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_kiss_multi_ch=True), handler)
        self.assertEqual(master.device_state, DEVICE_RECONNECTING)
        handler.get_port_by_index = lambda port_id: master if port_id == 7 else None
        manager = ChannelManager({7: master}, handler, slave_cfgs)
        handler.port_manager = manager
        for sid in (8, 9):                       # start of PoPT: the channel ports fail (master has no device)
            manager._start_reinit_port(sid)
        self.assertEqual(manager.started, [])
        with mock.patch.object(pm_mod, 'multi_ch_slave_ids', side_effect=lambda cfgs, mid: [8, 9]), \
                mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFGs', return_value={}):
            self.start(master)
            tnc = self.later_server(FakeKissTnc, 200, address)
            self.assertTrue(wait_for(lambda: master.device_state == DEVICE_RUNNING, 3))
            self.assertTrue(wait_for(lambda: sorted(manager.started) == [8, 9], 3))
        slaves = [manager.ax25_ports[sid] for sid in (8, 9)]
        self.assertTrue(all(s.device_is_running and s.device is master.device for s in slaves))
        self.assertEqual(sorted(p.port_id for p in master.multi_ch_tnc.slave_ports()), [8, 9])
        self.assertTrue(tnc.wait_client())
        self.assertTrue(wait_for(lambda: b'\xc0\x11' in bytes(tnc.raw_in) and b'\xc0\x21' in bytes(tnc.raw_in), 2))

    def test_counterprobe_without_restart(self):
        address = free_address(FakeKissTnc, 220)
        handler = minimal_handler()
        master = make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_kiss_multi_ch=True), handler)
        handler.get_port_by_index = lambda port_id: master if port_id == 7 else None
        slave_cfgs = {8: port_cfg(8, 'KISSTCP', address, parm_kiss_multi_ch=True, parm_kiss_multi_master=7,
                                  parm_kiss_channel=1)}
        manager = ChannelManager({7: master}, handler, slave_cfgs)
        handler.port_manager = SimpleNamespace(rx_echo={})          # a manager that cannot start slaves
        with mock.patch.object(pm_mod, 'multi_ch_slave_ids', side_effect=lambda cfgs, mid: [8]):
            self.start(master)
            self.later_server(FakeKissTnc, 220, address)
            self.assertTrue(wait_for(lambda: master.device_state == DEVICE_RUNNING, 3))
            time.sleep(0.3)
        self.assertEqual(manager.started, [])


class TestGuiState(unittest.TestCase):
    def test_header_shows_connecting(self):
        port = SimpleNamespace(device_is_running=False, device_state=DEVICE_RECONNECTING,
                               device_status=lambda: {'retries': 4})
        self.assertEqual(pset_model.port_state(port), ('wait', 't2e_dev_state_reconnecting'))
        self.assertEqual(pset_model.port_state_args(port), (5,))
        port = SimpleNamespace(device_is_running=False, device_state=DEVICE_CLOSED)
        self.assertEqual(pset_model.port_state(port), ('down', 'pset_state_not_running'))
        self.assertEqual(pset_model.port_state_args(port), ())

    def test_texts(self):
        from fnc.str_fnc import get_strTab
        for key in ('t2e_dev_start_wait', 't2e_dev_state_reconnecting'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            self.assertGreater(len(set(texts)), 8, key)
            self.assertTrue(all(t.count('{}') == 1 for t in texts), key)


class TestLogs(unittest.TestCase):
    def test_no_kiss_frame_throttled(self):
        """ B2: one WARNING (throttled), the bytes only at DEBUG """
        kiss = Kiss({'parm_kiss_is_on': True})
        with mock.patch.object(kiss_mod, 'logger') as log:
            for _ in range(20):
                self.assertTrue(kiss.unknown_kiss_frame(b'\r\nTNC2 ready\r\n'))   # R42: 'cmd:' alone is DEBUG
        warnings = [c for c in log.log.call_args_list if c.args[0] == logging.WARNING]
        self.assertEqual(len(warnings), 1)
        self.assertNotIn('ready', warnings[0].args[1])
        log.warning.assert_not_called()
        self.assertEqual(log.debug.call_count, 20)

    def test_start_without_device_no_error_lines(self):
        """ DIREWOLF>TNC-6 NIT 1: the port goes on trying -> no ERROR lines (PortManager: one WARNING);
            without restart the ERROR lines stay """
        from ax25.ax25_ports import ax25Port_KISS as kiss_port_mod
        from ax25.ax25_ports import device_reopen
        address = free_address(FakeKissTnc, 180)
        for reconnect, errors in ((True, 0), (False, 2)):
            with mock.patch.object(device_reopen, 'logger') as log, \
                    mock.patch.object(kiss_port_mod, 'log_device_fail') as fail:
                make_port(KissTCP, port_cfg(7, 'KISSTCP', address, parm_dev_reconnect=reconnect))
            self.assertEqual(log.error.call_count + fail.call_count, errors, reconnect)

    def test_kiss_init_off_not_info(self):
        """ NIT 2: 'init command off' at DEBUG (it came at INFO on every connect) """
        kiss = Kiss({'parm_kiss_is_on': True, 'parm_kiss_send_init': False, 'parm_kiss_send_close': False,
                     'parm_set_kiss_param': False})
        with mock.patch.object(kiss_mod, 'logger') as log:
            kiss.device_start()
            kiss.device_end()
            kiss.set_all_parameter()
        log.info.assert_not_called()

    def test_init_line_debug_while_restarting(self):
        """ B4 """
        port = SimpleNamespace(_reopening=False)
        with mock.patch('ax25.ax25_ports.device_reopen.logger') as log:
            from ax25.ax25_ports.device_reopen import DeviceReopenMixin
            DeviceReopenMixin._init_log(port, 'KISS TCP INIT')
            port._reopening = True
            DeviceReopenMixin._init_log(port, 'KISS TCP INIT')
        self.assertEqual((log.info.call_count, log.debug.call_count), (1, 1))


if __name__ == '__main__':
    unittest.main()
