"""
R41-1 (DIREWOLF>TNC-11): changed TXD / persistence / slot time / TX tail / full duplex reach the running KISS
TNC without a port restart. The real KissTCP / KISSSerial drivers against a fake TNC (loopback TCP server, pty);
the wire is decoded. PortManager.apply_port_cfg answers 'live', the link stays open.
"""
import os
import select
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial
from core import port_manager as pm_mod
from core.port_manager import PortManager

try:
    import serial  # noqa: F401
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

HOST = '127.0.0.1'
FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD
VALUES = dict(parm_kiss_TXD=30, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=5, parm_kiss_F_Duplex=0)


def param_cmds(data: bytes) -> list:
    """ [(port nibble, command, value)] of the KISS parameter frames (command 1..6) on the wire """
    res = []
    for part in bytes(data).split(bytes([FEND]))[1:-1]:
        body, esc = bytearray(), False
        for b in part:
            if esc:
                body.append({TFEND: FEND, TFESC: FESC}.get(b, b))
                esc = False
            elif b == FESC:
                esc = True
            else:
                body.append(b)
        if len(body) >= 2 and 1 <= (body[0] & 0x0F) <= 6:
            res.append((body[0] >> 4, body[0] & 0x0F, body[1]))
    return res


class FakeTnc:
    """ loopback KISS TCP server, keeps the bytes of each connection """
    def __init__(self):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind((HOST, 0))
        self.srv.listen(64)          # a full test (closed ports not yet accepted) never blocks a connect
        self.port = self.srv.getsockname()[1]
        self.conns = []
        self._lock = threading.Lock()
        self._stop = False
        self._th = threading.Thread(target=self._run, name='fake-kiss-tnc-r41', daemon=True)
        self._th.start()

    def _run(self):
        socks = {}
        while not self._stop:
            ready = select.select([self.srv] + list(socks), [], [], 0.05)[0]
            for s in ready:
                if s is self.srv:
                    c, _addr = self.srv.accept()
                    with self._lock:
                        self.conns.append(bytearray())
                        socks[c] = len(self.conns) - 1
                    continue
                try:
                    data = s.recv(4096)
                except OSError:
                    data = b''
                if not data:
                    socks.pop(s)
                    s.close()
                    continue
                with self._lock:
                    self.conns[socks[s]] += data
        for s in socks:
            s.close()

    def data(self, conn: int) -> bytes:
        with self._lock:
            return bytes(self.conns[conn]) if conn < len(self.conns) else b''

    def wait_params(self, conn: int, n: int, timeout: float = 5.0) -> list:
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(param_cmds(self.data(conn))) < n:
            time.sleep(0.01)
        return param_cmds(self.data(conn))

    def close(self):
        self._stop = True
        self._th.join(2)
        self.srv.close()


def port_cfg(typ, parm, **kw):
    cfg = dict(parm_PortNr=1, parm_PortName='T', parm_PortTyp=typ, parm_PortParm=parm, parm_kiss_is_on=True,
               parm_set_kiss_param=True, **VALUES)
    cfg.update(kw)
    return cfg


def make_port(cls, cfg):
    handler = SimpleNamespace(is_running=True, get_MH=None,
                              port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
    with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: cfg)):
        return cls(1, handler)


def apply(port, new_cfg) -> str:
    """ what the settings window does after saving (PortManager.apply_port_cfg, Tk thread) """
    pm = SimpleNamespace(ax25_ports={1: port}, _apply_display_keys=PortManager._apply_display_keys)
    with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', return_value=dict(new_cfg)):
        return PortManager.apply_port_cfg(pm, 1)


class TestKissTcpLive(unittest.TestCase):
    def setUp(self):
        self.tnc = FakeTnc()
        self.addCleanup(self.tnc.close)

    def start(self, **kw):
        port = make_port(KissTCP, port_cfg('KISSTCP', (HOST, self.tnc.port), **kw))
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running)
        if kw.get('parm_set_kiss_param', True):
            self.tnc.wait_params(0, 5)
        return port

    def rounds(self, port, n=3):
        """ what the port loop does: _rx() rounds (the frames go out at the start of one) """
        for _ in range(n):
            port._rx()

    def test_changed_values_go_out_on_the_open_link(self):
        port = self.start()
        new_cfg = dict(port._port_cfg, parm_kiss_TXD=50, parm_kiss_Pers=192, parm_kiss_F_Duplex=1)
        self.assertEqual(apply(port, new_cfg), 'live')
        self.assertEqual(len(param_cmds(self.tnc.data(0))), 5)         # the Tk thread sent nothing
        self.rounds(port)
        got = self.tnc.wait_params(0, 10)
        self.assertEqual(got[5:], [(0, 1, 50), (0, 2, 192), (0, 3, 10), (0, 4, 5), (0, 5, 1)])
        self.assertEqual(len(self.tnc.conns), 1)                       # no new connection: no restart
        self.assertEqual(port._port_cfg['parm_kiss_TXD'], 50)
        self.rounds(port)
        self.assertEqual(len(param_cmds(self.tnc.data(0))), 10)        # only once

    def test_port_nibble_and_escaping(self):
        port = self.start(parm_kiss_channel=3)
        self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_Slot=219)), 'live')
        self.rounds(port)
        got = self.tnc.wait_params(0, 10)
        self.assertEqual(got[5:7], [(3, 1, 30), (3, 2, 63)])
        self.assertEqual(got[7], (3, 3, 219))
        self.assertIn(bytes([0x33, FESC, TFESC, FEND]), self.tnc.data(0))

    def test_out_of_range_clamped(self):
        port = self.start()
        with self.assertLogs(level='WARNING'):
            self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_TXD=300)), 'live')
        self.rounds(port)
        self.assertEqual(self.tnc.wait_params(0, 10)[5], (0, 1, 255))

    def test_name_with_values_live(self):
        port = self.start()
        self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_Tail=7, parm_PortName='NEU')), 'live')
        self.assertEqual(port.portname, 'NEU')

    def test_other_keys_still_restart(self):
        port = self.start()
        for key, value in (('parm_kiss_channel', 2), ('parm_PortParm', (HOST, 1)), ('parm_set_kiss_param', False)):
            with self.subTest(key=key):
                old = dict(port._port_cfg)
                self.assertEqual(apply(port, dict(old, parm_kiss_TXD=40, **{key: value})), 'reinit')
                self.assertEqual(port._port_cfg, old)                 # nothing taken over
                self.assertEqual(port.tnc_protocol._txd_frame[-2], 30)
        self.rounds(port)
        self.assertEqual(len(param_cmds(self.tnc.data(0))), 5)

    def test_parameters_off_takes_over_without_sending(self):
        port = self.start(parm_set_kiss_param=False)
        self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_TXD=50)), 'live')
        self.rounds(port)
        time.sleep(0.1)
        self.assertEqual(param_cmds(self.tnc.data(0)), [])

    def test_restart_sends_the_new_values_once(self):
        port = self.start()
        self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_TXD=44)), 'live')
        port._device_reopen()                       # the device was lost before the next round
        got = self.tnc.wait_params(1, 5)
        self.assertEqual(got[0], (0, 1, 44))
        self.assertFalse(port._kiss_params_due)
        self.rounds(port)
        self.assertEqual(len(param_cmds(self.tnc.data(1))), 5)

    def test_multi_ch_slave_restarts(self):
        port = self.start()
        with mock.patch.object(port, 'is_multi_ch_slave', return_value=True):
            self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_TXD=44)), 'reinit')


@unittest.skipUnless(HAS_SERIAL and hasattr(os, 'openpty'), 'needs pyserial and a pty')
class TestKissSerialLive(unittest.TestCase):
    def setUp(self):
        self.master, slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.path = os.ttyname(slave)
        os.close(slave)
        self.buf = bytearray()

    def read_params(self, n, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(param_cmds(self.buf)) < n:
            if select.select([self.master], [], [], 0.05)[0]:
                try:
                    self.buf += os.read(self.master, 4096)
                except OSError:
                    break
        return param_cmds(self.buf)

    def test_serial_live(self):
        port = make_port(KISSSerial, port_cfg('KISSSER', (self.path, 9600), parm_kiss_channel=1))
        self.addCleanup(port.close_device)
        self.read_params(5)
        self.assertEqual(apply(port, dict(port._port_cfg, parm_kiss_Pers=200)), 'live')
        port._rx()
        got = self.read_params(10)
        self.assertEqual(got[5:], [(1, 1, 30), (1, 2, 200), (1, 3, 10), (1, 4, 5), (1, 5, 0)])


if __name__ == '__main__':
    unittest.main()
