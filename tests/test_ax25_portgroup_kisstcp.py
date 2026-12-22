"""
Port group on level 3 (review R16 S10): two real KissTCP ports with their real port loops, connected over
real sockets on 127.0.0.1 to two fake TNCs on the SAME simulated channel. Checks on the TNC side what
went on air: never two members at once (TX lock, N35 F9), and a frame heard by both TNCs reaches L2 once.
The fake TNCs listen on a free loopback port from the OS: fixed ports could collide with parallel suites.
The on-air check takes the times where the port hands the frame to its device (_tx_device), not when the
fake TNC reads it: socket latency under load moved the read by more than the tolerance (test flaky on ws).
"""
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from ax25.ax25_ports.port_group import PortGroup, validate_groups

HOST = '127.0.0.1'
BAUD = 1200


def port_cfg(port_id, tcp_port):
    return dict(parm_PortNr=port_id, parm_PortName=f'T{port_id}', parm_PortTyp='KISSTCP',
                parm_PortParm=(HOST, tcp_port), parm_kiss_is_on=True, parm_baud=BAUD,
                parm_kiss_TXD=30, parm_kiss_Tail=15, parm_TXD=400, parm_MaxFrame=2)


def ui_frame(dst, text=b'x'):
    f = AX25Frame()
    f.from_call.call = 'MD1ABC'
    f.to_call.call = dst
    f.ctl_byte.cmd = True
    f.ctl_byte.UIcByte()
    f.payload = text
    f.encode_ax25frame()
    out = AX25Frame()
    out.decode_ax25frame(bytes(f.data_bytes))
    return out


class FakeTnc:
    """ KISS TCP server standing in for one TNC: logs the data frames it is given to send """
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind((HOST, 0))                   # free port from the OS
        self.port = self.sock.getsockname()[1]
        self.sock.listen(1)
        self.sock.settimeout(5)
        self.kiss = Kiss({'parm_kiss_is_on': True})
        self.got = []           # (time, raw ax25)
        self.conn = None
        self.connected = threading.Event()  # set once the port connected (hear() waits for it)
        self.stop = threading.Event()
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def _run(self):
        try:
            self.conn, _addr = self.sock.accept()
        except OSError:
            return
        self.connected.set()
        self.conn.settimeout(0.02)
        deframer = KissDeframer()
        while not self.stop.is_set():
            try:
                data = self.conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return
            now = time.monotonic()
            for kiss_frame in deframer.feed(data):
                raw, _ch = self.kiss.decode_tnc_multi_ch(kiss_frame)
                if raw is not None and len(raw) > 14:
                    self.got.append((now, bytes(raw)))

    def hear(self, raw: bytes):
        """ the TNC received raw from the channel. Waits for the port's connection: under load the accept thread
            may not have set conn yet ('NoneType' has no sendall, found by DEV-Security) """
        if not self.connected.wait(5):
            raise AssertionError('FakeTnc: the port did not connect within 5 s')
        self.conn.sendall(self.kiss.encode_tnc(bytearray(raw), 0))

    def close(self):
        self.stop.set()
        for s in (self.conn, self.sock):
            try:
                if s is not None:
                    s.close()
            except OSError:
                pass
        self.th.join(2)


class TestPortGroupOverKissTcp(unittest.TestCase):
    def setUp(self):
        self.tncs = {1: FakeTnc(), 2: FakeTnc()}
        cfgs = {p: port_cfg(p, tnc.port) for p, tnc in self.tncs.items()}
        handler = SimpleNamespace(is_running=True, get_MH=None,
                                  port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
        with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda port_id: cfgs[port_id])):
            self.ports = {p: KissTCP(p, handler) for p in cfgs}
        self.handled = []
        for port in self.ports.values():
            self.assertTrue(port.device_is_running)
            port._mh_input = lambda conf, tx, copy=False: None
            port._update_monitor = lambda **kw: None
            port._rx_echo = lambda ax25_frame: None
            port._mh = SimpleNamespace(count_port_bytes=lambda *a, **k: None)
            port.rx_handler = lambda frame, port=port: self.handled.append((port.port_id, bytes(frame.data_bytes)))
        groups, errors = validate_groups({1: dict(primary=1, members=[1, 2], station_tx={'MD8DST': 2})},
                                         {1: 'KISSTCP', 2: 'KISSTCP'})
        self.assertEqual(errors, [])
        self.group = PortGroup(groups[1])
        self.assertTrue(self.ports[1].set_portGroup(self.group, dict(self.ports)))
        self.sent = []          # (time, port_id, raw ax25) when the port hands the frame to its device
        for port in self.ports.values():
            port._tx_device = self._log_tx(port)
        self.loops = [threading.Thread(target=port._port_loop, daemon=True) for port in self.ports.values()]
        for th in self.loops:
            th.start()

    def tearDown(self):
        for port in self.ports.values():
            port._loop_is_running = False
        for th in self.loops:
            th.join(3)
        for port in self.ports.values():
            port.close_device()
        for tnc in self.tncs.values():
            tnc.close()

    def _log_tx(self, port):
        orig = port._tx_device

        def tx_device(frame, tnc_channel=0):
            self.sent.append((time.monotonic(), port.port_id, bytes(frame.data_bytes)))
            return orig(frame, tnc_channel)
        return tx_device

    def wait_for(self, cond, timeout=10.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_tx_lock_on_air(self):
        frames = [ui_frame('MD9DST', b'a' * 40), ui_frame('MD8DST', b'b' * 40),
                  ui_frame('MD9DST', b'c' * 40), ui_frame('MD8DST', b'd' * 40)]
        for fr in frames:
            self.ports[1].tx(fr)
        self.assertTrue(self.wait_for(lambda: sum(len(t.got) for t in self.tncs.values()) >= 4),
                        {p: len(t.got) for p, t in self.tncs.items()})
        self.assertEqual(len(self.tncs[1].got), 2)          # MD9DST: primary
        self.assertEqual(len(self.tncs[2].got), 2)          # MD8DST: station_tx -> member 2
        air = []
        for t, port_id, raw in self.sent:
            fr = AX25Frame()
            fr.decode_ax25frame(raw)
            air.append((t, t + self.ports[port_id]._group_airtime(fr), port_id))
        air.sort()
        self.assertEqual(len(air), 4)
        for (s1, e1, p1), (s2, _e2, p2) in zip(air, air[1:]):
            if p1 != p2:
                # times from the port itself (no socket latency); the guard (150 ms) is far larger
                self.assertGreaterEqual(s2, e1 - 0.005, f"port {p2} keyed while port {p1} was on air")

    def test_frame_heard_by_both_tncs_reaches_l2_once(self):
        raw = bytes(ui_frame('MD7DST', b'from the channel').data_bytes)
        self.tncs[2].hear(raw)
        self.tncs[1].hear(raw)
        self.assertTrue(self.wait_for(lambda: self.group.snapshot()['members'][1]['rx'] +
                                      self.group.snapshot()['members'][0]['rx'] >= 2, 5))
        time.sleep(0.2)
        self.assertEqual([p for p, r in self.handled if r == raw], [1])     # once, on the primary
        counters = {m['port']: m for m in self.group.snapshot()['members']}
        self.assertEqual(counters[1]['first'] + counters[2]['first'], 1)
        self.assertEqual(counters[1]['dup'] + counters[2]['dup'], 1)


if __name__ == '__main__':
    unittest.main()
