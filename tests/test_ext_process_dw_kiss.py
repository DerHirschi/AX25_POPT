"""
PRIO 39 D3 (DEV-Direwolf, with DEV-TNC): a real KissTCP port against the fake Dire Wolf
(tests/ext_process_fake.py --kiss). Dire Wolf takes only a few KISS TCP clients at once; a
reconnect that leaves the old connection open holds one of those places, and after a few
reconnects the port stays dead although Dire Wolf runs. The fake runs with ONE place here.
Loopback only, a free port from the OS, nothing goes on air.
"""
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port_KISS import KissTCP

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')
HOST = '127.0.0.1'
# the reconnect of the driver (DEV-TNC G1) closes the old device first; until then init() leaks
HAS_G1 = hasattr(KissTCP, 'reconnect_now')


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind((HOST, 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeDireWolf:
    """ the fake program in --kiss mode, its output collected line by line """
    def __init__(self, *args):
        self.lines = []
        self._lock = threading.Lock()
        for _attempt in range(3):           # parallel suite: the free port may be taken meanwhile
            self.port = _free_port()
            self.proc = subprocess.Popen([sys.executable, FAKE, '--port', str(self.port), '--kiss'] + list(args),
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, universal_newlines=True)
            self._th = threading.Thread(target=self._read, daemon=True)
            self._th.start()
            if self.wait_for('Ready to accept', 10):
                return
            self.close()
        raise RuntimeError(f'fake Dire Wolf did not start: {self.lines}')

    def _read(self):
        for line in self.proc.stdout:
            with self._lock:
                self.lines.append(line.rstrip('\n'))

    def count(self, text: str) -> int:
        with self._lock:
            return sum(1 for line in self.lines if text in line)

    def wait_for(self, text: str, timeout: float = 5.0, n: int = 1) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.count(text) >= n:
                return True
            if self.proc.poll() is not None and self.count(text) < n:
                time.sleep(0.05)
                return self.count(text) >= n
            time.sleep(0.02)
        return False

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        self._th.join(2)
        self.proc.stdout.close()


def port_cfg(tcp_port):
    return dict(parm_PortNr=1, parm_PortName='DW', parm_PortTyp='KISSTCP', parm_PortParm=(HOST, tcp_port),
                parm_kiss_is_on=True, parm_set_kiss_param=True, parm_kiss_TXD=30, parm_kiss_Tail=15)


def make_port(tcp_port) -> KissTCP:
    handler = SimpleNamespace(is_running=True, get_MH=None,
                              port_manager=SimpleNamespace(rx_echo={}, rx_echo_on=False))
    with mock.patch.object(port_mod, 'POPT_CFG', SimpleNamespace(get_port_CFG_fm_id=lambda _pid: port_cfg(tcp_port))):
        return KissTCP(1, handler)


class TestFakeDireWolf(unittest.TestCase):
    """ the fake itself: client places and closing like Dire Wolf """
    def test_one_place_only(self):
        fake = FakeDireWolf('--max-clients', '1')
        self.addCleanup(fake.close)
        a = socket.create_connection((HOST, fake.port), 5)
        self.addCleanup(a.close)
        self.assertTrue(fake.wait_for('client 1 connected'))
        b = socket.create_connection((HOST, fake.port), 5)
        self.addCleanup(b.close)
        self.assertTrue(fake.wait_for('client refused (max 1)'))
        a.close()
        self.assertTrue(fake.wait_for('client 1 closed'))
        c = socket.create_connection((HOST, fake.port), 5)
        self.addCleanup(c.close)
        self.assertTrue(fake.wait_for('client 2 connected'))

    def test_close_after_frames(self):
        fake = FakeDireWolf('--close-after', '2')
        self.addCleanup(fake.close)
        s = socket.create_connection((HOST, fake.port), 5)
        self.addCleanup(s.close)
        s.sendall(b'\xc0\x00abc\xc0\xc0\x00de')
        self.assertTrue(fake.wait_for('kiss frame 1 4'))
        s.sendall(b'\xc0')
        self.assertTrue(fake.wait_for('client 1 closed by fake'))
        s.settimeout(5)
        self.assertEqual(s.recv(10), b'')           # the other side ended the connection


class TestKissTcpAgainstDireWolf(unittest.TestCase):
    """ D3 from the Dire Wolf side: reconnects must not hold Dire Wolf's client places """
    def setUp(self):
        self.fake = FakeDireWolf('--max-clients', '1')
        self.addCleanup(self.fake.close)

    def test_port_reinit_frees_the_place(self):
        """ port_manager.reinit_port / port_relink today: close the port, open a new one """
        for i in range(1, 5):
            port = make_port(self.fake.port)
            self.assertTrue(port.device_is_running)
            self.assertTrue(self.fake.wait_for(f'client {i} connected'), self.fake.lines)
            self.assertTrue(self.fake.wait_for(f'kiss frame {i} '), self.fake.lines)   # KISS parameters
            port.close_device()
            self.assertTrue(self.fake.wait_for(f'client {i} closed'), self.fake.lines)
        self.assertEqual(self.fake.count('refused'), 0, self.fake.lines)

    @unittest.skipUnless(HAS_G1, 'needs the driver reconnect of DEV-TNC (G1, reconnect_now)')
    def test_reconnect_closes_the_old_connection(self):
        """ the driver's own reconnect (G1): the old connection is closed before the new one """
        port = make_port(self.fake.port)
        self.addCleanup(port.close_device)
        self.assertTrue(self.fake.wait_for('client 1 connected'))
        for i in range(1, 4):
            port.init()
            # the old connection is closed by the reconnect; the fake may notice the close a moment
            # after the new connect (like Dire Wolf), so the next round waits for it
            self.assertTrue(self.fake.wait_for(f'client {i} closed'), self.fake.lines)
            self.assertTrue(self.fake.wait_for(f'client {i + 1} connected') or self.fake.count('refused'),
                            self.fake.lines)
        self.assertEqual(self.fake.count('client 4 connected'), 1, self.fake.lines)



@unittest.skipUnless(HAS_G1, 'needs the driver reconnect of DEV-TNC (G1, reconnect_now)')
class TestDireWolfEndsConnection(unittest.TestCase):
    """ D3 with the real port thread: Dire Wolf ends the connection (restart, crash), the driver
        notices it and reconnects by itself - with only ONE client place at Dire Wolf """
    def setUp(self):
        self.fake = FakeDireWolf('--max-clients', '1', '--close-after', '1')
        self.addCleanup(self.fake.close)
        self.port = make_port(self.fake.port)
        self.port._mh_input = lambda conf, tx, copy=False: None
        self.port._update_monitor = lambda **kw: None
        self.port._rx_echo = lambda ax25_frame: None
        self.port._mh = SimpleNamespace(count_port_bytes=lambda *a, **k: None)
        self.port.rx_handler = lambda frame: None
        # port_tasker: the port loop plus the driver's restart around it (G1)
        self.loop = threading.Thread(target=self.port.port_tasker, daemon=True)
        self.loop.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.port._loop_is_running = False
        try:
            self.port.close()
        except Exception:
            self.port.close_device()
        self.loop.join(5)

    def test_reconnects_without_a_second_place(self):
        self.assertTrue(self.fake.wait_for('client 1 closed by fake', 5), self.fake.lines)
        # reconnect_now() only counts once the port noticed the loss (X3b review DEV-AX25)
        end = time.monotonic() + 5
        while getattr(self.port, '_device_state', 'reconnecting') != 'reconnecting' and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(getattr(self.port, '_device_state', 'reconnecting'), 'reconnecting')
        self.assertTrue(self.port.reconnect_now())                      # port_relink: Dire Wolf runs again
        self.assertTrue(self.fake.wait_for('client 2 connected', 5), self.fake.lines)
        self.assertTrue(self.fake.wait_for('client 3 connected', 10), self.fake.lines)   # and again
        self.assertEqual(self.fake.count('refused'), 0, self.fake.lines)
        self.assertTrue(self.loop.is_alive())


if __name__ == '__main__':
    unittest.main()
