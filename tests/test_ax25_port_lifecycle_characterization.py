"""
Characterization of the port life cycle (close, reinit, disconnect of all connections) as it is
today (ai-dev 2.127.24), with the finding ids RI1-RI10 of DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md
(section 6). Round X3b replaces this behaviour (with DEV-Core); it changes exactly these tests.
No device is opened: serial/socket objects are fakes.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25Error import AX25DeviceERROR
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port, ax25Port_KISS
from ax25.ax25_ports.ax25Port import AX25Port, RX_POLL_S
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from gui.settings.port_settings.model import needs_reinit
from tests.test_ax25_l2_two_station_sim import Sim


def setUpModule():
    logging.disable(logging.ERROR)       # incl. the expected "port loop stopped" line


def tearDownModule():
    logging.disable(logging.NOTSET)


class FakeSerial:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.written = []
        self.closed = 0

    def write(self, data):
        self.written.append(bytes(data))

    def readall(self):
        return b''

    def flush(self):
        pass

    def close(self):
        self.closed += 1


def _kiss_serial(device):
    port = object.__new__(KISSSerial)
    port.port_id = 0
    port._logTag = ''
    port._port_param = ('/dev/fake', 9600)
    port._port_cfg = {}
    port.tnc_protocol = Kiss({'parm_kiss_end_cmd': [(b'\xc0\xff\xc0', False)]})
    port.device = device
    port.device_is_running = True
    port._loop_is_running = True
    port._init_kiss_rx()                # X3: stream framing state (K1)
    return port


class TestPortTasker(unittest.TestCase):
    def _port(self, loop):
        calls = []
        port = SimpleNamespace(port_id=0, ende=False, device='dev', _port_loop=loop,
                               close=lambda: calls.append('close'),
                               _want_reconnect=lambda: False)     # X3b: no device restart here
        return port, calls

    def test_normal_end(self):
        port, calls = self._port(lambda: None)
        AX25Port.port_tasker(port)
        self.assertEqual((port.ende, port.device, calls), (True, None, ['close']))

    def test_ri1_unexpected_exception_closes_the_port(self):
        """ RI1 fixed (PRIO 38 D1): try/finally - the port is closed and ende is set, close_port() returns """
        def loop():
            raise ValueError('boom')
        port, calls = self._port(loop)
        with self.assertLogs('PoPT', level=logging.ERROR):
            AX25Port.port_tasker(port)
        self.assertEqual((port.ende, port.device, calls), (True, None, ['close']))

    def test_loop_stops_on_device_error(self):
        state = {'rx': 0}

        def rx():
            state['rx'] += 1
            raise AX25DeviceERROR('gone')
        lost = []
        port = SimpleNamespace(port_id=0, _loop_is_running=True, _loop_watchdog=0, _rx=rx,
                               _process_rx_buf=None, _task_Port=None, _tx_handler=None, _TXD=0,
                               _note_device_lost=lambda ex, where: lost.append(where))
        AX25Port._port_loop(port)
        self.assertEqual(state['rx'], 1)
        self.assertEqual(lost, ['RX'])          # X3b: the tasker decides on a restart


class TestDiscoAllConns(unittest.TestCase):
    def test_hard_disco_and_wait(self):
        """ disco_all_conns calls conn_disco() twice (hard disconnect): the link ends at once,
        the DISC only sits in the control buffer (RI2). It then waits up to 10 x 0.5 s for the
        connection list to empty. """
        with Sim() as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5))
            sleeps = []
            port = SimpleNamespace(port_id=0, connections={sim.a.uid: sim.a})
            with mock.patch.object(ax25Port.time, 'sleep', side_effect=sleeps.append):
                AX25Port.disco_all_conns(port)
            self.assertEqual(sim.a.l3_state_id, 1)
            self.assertEqual([f.ctl_byte.flag for f in sim.a.tx_buf_ctl], ['DISC'])
            self.assertEqual(sleeps, [0.5] * 10)            # nobody removed the connection

    def test_running_loop_gets_it_as_a_request(self):
        """ R66 hunt: from the reinit thread with the port loop running, the hard disconnect goes to the loop
        (request_disco hard), conn_disco is never called beside it """
        conn = mock.Mock()
        asked = []
        port = SimpleNamespace(port_id=0, connections={'a': conn}, _loop_is_running=True,
                               _port_thread=lambda: object(),
                               request_disco=lambda c, hard=False: (asked.append((c, hard)), port.connections.clear()))
        with mock.patch.object(ax25Port.time, 'sleep'):
            AX25Port.disco_all_conns(port)
        self.assertEqual(asked, [(conn, True)])
        conn.conn_disco.assert_not_called()

    def test_no_wait_without_connections(self):
        port = SimpleNamespace(port_id=0, connections={})
        with mock.patch.object(ax25Port.time, 'sleep') as sleep:
            AX25Port.disco_all_conns(port)
        sleep.assert_not_called()


class TestKissSerialClose(unittest.TestCase):
    def setUp(self):
        self._sleep = mock.patch.object(ax25Port_KISS.time, 'sleep')
        self._sleep.start()
        self._linux = mock.patch.object(ax25Port_KISS, 'is_linux', return_value=True)
        self._linux.start()

    def tearDown(self):
        self._sleep.stop()
        self._linux.stop()

    def test_close_sends_kiss_end(self):
        dev = FakeSerial()
        port = _kiss_serial(dev)
        KISSSerial.close_device(port)
        self.assertEqual(dev.written, [b'\xc0\xff\xc0'])
        self.assertEqual(dev.closed, 1)
        self.assertFalse(port.device_is_running)
        self.assertFalse(port._loop_is_running)

    def test_ri5_close_is_idempotent(self):
        """ RI5 fixed (X3b): a second close does nothing (device is None after the first) """
        dev = FakeSerial()
        port = _kiss_serial(dev)
        KISSSerial.close_device(port)
        KISSSerial.close_device(port)
        self.assertEqual(dev.written, [b'\xc0\xff\xc0'])
        self.assertEqual(dev.closed, 1)
        self.assertIsNone(port.device)

    def test_ri4_reopen_opens_again(self):
        """ RI4 fixed (X3b): _device_reopen() closes the old handle without the KISS end command (dead line),
        keeps the loop flag and opens the device again """
        dev = FakeSerial()
        port = _kiss_serial(dev)
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=FakeSerial) as opener:
            KISSSerial._device_reopen(port)
        opener.assert_called_once()
        self.assertEqual(dev.written, [])
        self.assertEqual(dev.closed, 1)
        self.assertIsNot(port.device, dev)
        self.assertTrue(port.device_is_running)
        self.assertTrue(port._loop_is_running)

    def test_init_opens_when_running(self):
        port = _kiss_serial(None)
        port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [(b'\x1b@K', True)], 'parm_set_kiss_param': False})
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=FakeSerial) as opener:
            KISSSerial.init(port)
        opener.assert_called_once()
        self.assertEqual(opener.call_args.kwargs.get('timeout'), ax25Port_KISS.KISS_SER_INIT_TIMEOUT)
        self.assertEqual(port.device.timeout, RX_POLL_S)      # R29: after the init (was 0.4 s for ever)
        self.assertTrue(port.device_is_running)
        self.assertEqual(port.device.written, [b'\x1b@K\r'])


class TestReinitDecision(unittest.TestCase):
    def test_ri3_every_changed_key_needs_reinit(self):
        """ RI3: any changed value (name, colour, MaxFrame ...) means reinit + disconnect """
        old = {'parm_PortName': 'A', 'parm_MaxFrame': 3, 'parm_PortParm': ('/dev/fake', 9600)}
        self.assertFalse(needs_reinit(old, dict(old)))
        self.assertTrue(needs_reinit(old, dict(old, parm_PortName='B')))
        self.assertTrue(needs_reinit(old, dict(old, parm_MaxFrame=4)))
        self.assertTrue(needs_reinit(old, dict(old, parm_new_key=1)))
        self.assertFalse(needs_reinit(dict(old, parm_old_key=1), dict(old)))    # removed key: no reinit


if __name__ == '__main__':
    unittest.main()
