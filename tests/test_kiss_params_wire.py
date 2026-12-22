"""
R41 (user): are TXD, persistence, slot time, TX tail and full duplex sent to the TNC correctly?
Unit test with a fake TNC (loopback TCP server, pty): the real KISS TCP and KISS serial drivers of PoPT,
the bytes on the wire are decoded. The same checks against a real Dire Wolf: test_direwolf_kiss_params.py.

KISS (spec): FEND, command byte = port nibble * 16 + command (1 TXDELAY, 2 P, 3 SlotTime, 4 TxTail,
5 FullDuplex, 6 SetHardware), one value byte (TXDELAY/SlotTime/TxTail in 10 ms), FEND; 0xC0/0xDB escaped.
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
from ax25.ax25_ports.port_limits import KISS_DEFAULTS
from core import port_manager as pm_mod
from core.port_manager import PortManager

try:
    import serial  # noqa: F401
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

HOST = '127.0.0.1'
HAS_LIVE = callable(getattr(KissTCP, 'reconfigure', None))     # R41-1 (DEV-TNC)
FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD
VALUES = dict(parm_kiss_TXD=30, parm_kiss_Pers=63, parm_kiss_Slot=10, parm_kiss_Tail=5, parm_kiss_F_Duplex=0)
EXPECTED = [(1, 30), (2, 63), (3, 10), (4, 5), (5, 0)]


def kiss_frames(data: bytes) -> list:
    """ the unescaped bodies between FENDs (bytes before the first FEND, e.g. a TNC start command, dropped) """
    res = []
    parts = bytes(data).split(bytes([FEND]))
    for part in parts[1:-1]:
        if not part:
            continue
        out, esc = bytearray(), False
        for b in part:
            if esc:
                out.append({TFEND: FEND, TFESC: FESC}.get(b, b))
                esc = False
            elif b == FESC:
                esc = True
            else:
                out.append(b)
        res.append(bytes(out))
    return res


def param_cmds(data: bytes) -> list:
    """ [(port nibble, command, value), ...] of the parameter frames (command 1..6) """
    res = []
    for body in kiss_frames(data):
        cmd = body[0] & 0x0F
        if 1 <= cmd <= 6 and len(body) >= 2:
            res.append((body[0] >> 4, cmd, body[1]))
    return res


class FakeTnc:
    """ loopback KISS TCP server: keeps every byte of every connection (one list entry per connection) """
    def __init__(self):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((HOST, 0))
        self.srv.listen(64)     # several ports opened and closed in a row: room in the accept queue
        self.port = self.srv.getsockname()[1]
        self.conns = []
        self._lock = threading.Lock()
        self._stop = False
        self._th = threading.Thread(target=self._run, name='fake-kiss-tnc', daemon=True)
        self._th.start()

    def _run(self):
        socks = {}
        while not self._stop:
            ready, _w, _x = select.select([self.srv] + list(socks), [], [], 0.05)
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
        """ waits for n parameter frames on connection 'conn' (the event, not a time) """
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


class TestKissTcpParams(unittest.TestCase):
    def setUp(self):
        self.tnc = FakeTnc()
        self.addCleanup(self.tnc.close)

    def start(self, **kw):
        port = make_port(KissTCP, port_cfg('KISSTCP', (HOST, self.tnc.port), **kw))
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running)
        return port

    def test_values_units_and_order(self):
        """ values in 10 ms units as configured (no conversion), order TXD, P, slot, tail, duplex """
        self.start()
        got = self.tnc.wait_params(0, 5)
        self.assertEqual([(cmd, val) for _nib, cmd, val in got], EXPECTED)
        self.assertEqual({nib for nib, _c, _v in got}, {0})

    def test_port_nibble(self):
        """ multi port KISS: the channel is the high nibble of the command byte """
        for ch in (1, 5, 15):
            with self.subTest(ch=ch):
                tnc = FakeTnc()
                self.addCleanup(tnc.close)
                port = make_port(KissTCP, port_cfg('KISSTCP', (HOST, tnc.port), parm_kiss_channel=ch))
                self.addCleanup(port.close_device)
                got = tnc.wait_params(0, 5)
                self.assertEqual([(nib, cmd) for nib, cmd, _v in got], [(ch, c) for c, _v in EXPECTED])
                self.assertIn(bytes([FEND, ch * 16 + 1]), tnc.data(0))

    def test_limits_and_escaping(self):
        """ 0 and 255 go out unchanged; 192 (FEND) and 219 (FESC) are escaped on the wire """
        self.start(parm_kiss_TXD=0, parm_kiss_Pers=255, parm_kiss_Slot=192, parm_kiss_Tail=219, parm_kiss_F_Duplex=1)
        got = self.tnc.wait_params(0, 5)
        self.assertEqual([(cmd, val) for _n, cmd, val in got], [(1, 0), (2, 255), (3, 192), (4, 219), (5, 1)])
        raw = self.tnc.data(0)
        self.assertIn(bytes([0x03, FESC, TFEND, FEND]), raw)
        self.assertIn(bytes([0x04, FESC, TFESC, FEND]), raw)

    def test_overflow_is_clamped_with_warning(self):
        with self.assertLogs(level='WARNING') as logs:
            self.start(parm_kiss_TXD=300, parm_kiss_Pers=-5, parm_kiss_Slot='abc', parm_kiss_Tail=256,
                       parm_kiss_F_Duplex=2)
        got = self.tnc.wait_params(0, 5)
        self.assertEqual([(cmd, val) for _n, cmd, val in got],
                         [(1, 255), (2, 0), (3, KISS_DEFAULTS['parm_kiss_Slot']), (4, 255), (5, 1)])
        text = '\n'.join(logs.output)
        for key in ('parm_kiss_TXD=300', 'parm_kiss_Pers=-5', "parm_kiss_Slot='abc'", 'parm_kiss_Tail=256',
                    'parm_kiss_F_Duplex=2'):
            self.assertIn(key, text)

    def test_switch_off_sends_nothing(self):
        self.start(parm_set_kiss_param=False)
        self.start()                                # a second connection as the event to wait for
        self.tnc.wait_params(1, 5)
        self.assertEqual(param_cmds(self.tnc.data(0)), [])

    def test_never_set_hardware(self):
        """ PoPT sends no command 6 (SetHardware): Dire Wolf would log a format error for an empty one """
        self.start(parm_kiss_F_Duplex=1)
        got = self.tnc.wait_params(0, 5)
        self.assertNotIn(6, [cmd for _n, cmd, _v in got])

    def test_sent_again_after_reopen(self):
        """ device restart (TNC or Dire Wolf gone and back, DeviceReopenMixin): the values go out again """
        port = self.start(parm_kiss_TXD=44)
        self.tnc.wait_params(0, 5)
        port._device_reopen()
        got = self.tnc.wait_params(1, 5)
        self.assertEqual([(cmd, val) for _n, cmd, val in got], [(1, 44)] + EXPECTED[1:])

    def apply(self, port, **changes) -> str:
        new_cfg = dict(port._port_cfg, **changes)
        pm = SimpleNamespace(ax25_ports={1: port}, _apply_display_keys=PortManager._apply_display_keys)
        with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', return_value=dict(new_cfg)):
            return PortManager.apply_port_cfg(pm, 1)

    @unittest.skipIf(HAS_LIVE, 'R41-1 (DEV-TNC): KISS values go live, see test_settings_change_goes_live')
    def test_settings_change_needs_the_port_restart(self):
        """ before R41-1: a changed KISS value is not sent into the running link: apply_port_cfg answers
            'reinit', the settings window then restarts the port and the new values go out with init() """
        port = self.start()
        self.tnc.wait_params(0, 5)
        self.assertEqual(self.apply(port, parm_kiss_TXD=50), 'reinit')
        self.assertEqual(len(param_cmds(self.tnc.data(0))), 5)      # nothing more went out
        port.close_device()
        self.start(parm_kiss_TXD=50)                                 # what reinit_port() does
        got = self.tnc.wait_params(1, 5)
        self.assertEqual(got[0][1:], (1, 50))

    @unittest.skipUnless(HAS_LIVE, 'needs R41-1 of DEV-TNC (KissTCP.reconfigure)')
    def test_settings_change_goes_live(self):
        """ R41-1: a changed KISS value goes into the running link with the next round of the port loop;
            apply_port_cfg answers 'live', no new connection (proposal DEV-TNC) """
        port = self.start()
        self.tnc.wait_params(0, 5)
        self.assertEqual(self.apply(port, parm_kiss_TXD=50, parm_kiss_Pers=200), 'live')
        port._rx()                                                   # one round of the port loop
        got = self.tnc.wait_params(0, 7)
        self.assertEqual([(cmd, val) for _n, cmd, val in got[5:]][:2], [(1, 50), (2, 200)])
        self.assertEqual(len(self.tnc.conns), 1)                     # no restart

    @unittest.skipUnless(HAS_LIVE, 'needs R41-1 of DEV-TNC (KissTCP.reconfigure)')
    def test_other_settings_still_need_the_restart(self):
        port = self.start()
        self.tnc.wait_params(0, 5)
        self.assertEqual(self.apply(port, parm_kiss_channel=2), 'reinit')

    def test_dama_access_frames(self):
        """ DAMA slave: persistence/slot only, with the port nibble """
        port = self.start(parm_kiss_channel=2)
        self.tnc.wait_params(0, 5)
        self.assertTrue(port.set_kiss_access(255, 0))
        got = self.tnc.wait_params(0, 7)
        self.assertEqual(got[5:], [(2, 2, 255), (2, 3, 0)])


@unittest.skipUnless(HAS_SERIAL and hasattr(os, 'openpty'), 'needs pyserial and a pty')
class TestKissSerialParams(unittest.TestCase):
    """ the serial KISS line over a pty (like Dire Wolf's virtual KISS TNC) """
    def setUp(self):
        self.master, slave = os.openpty()
        self.addCleanup(os.close, self.master)
        self.path = os.ttyname(slave)
        os.close(slave)
        self.buf = bytearray()

    def read_params(self, n, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end and len(param_cmds(self.buf)) < n:
            ready, _w, _x = select.select([self.master], [], [], 0.05)
            if ready:
                try:
                    self.buf += os.read(self.master, 4096)
                except OSError:
                    break
        return param_cmds(self.buf)

    def test_serial_values_and_nibble(self):
        port = make_port(KISSSerial, port_cfg('KISSSER', (self.path, 9600), parm_kiss_channel=1,
                                              parm_kiss_TXD=255, parm_kiss_Pers=192, parm_kiss_F_Duplex=1))
        self.addCleanup(port.close_device)
        got = self.read_params(5)
        self.assertEqual(got, [(1, 1, 255), (1, 2, 192), (1, 3, 10), (1, 4, 5), (1, 5, 1)])


if __name__ == '__main__':
    unittest.main()
