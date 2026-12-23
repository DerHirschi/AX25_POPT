"""Fehlerjagd R42 B6/B7 (DEV-TNC): KISS stream of the old TNC-EMU-TCP ports (ax25Port_TNC_EMU.py).

B6: EOF after half a frame was never seen (the buffer was not empty): _rx() spun at 100 % CPU and the
    client was never dropped. Server and client port.
B7: the server read byte by byte into a local buffer: a pause in a frame (socket timeout) lost it, and a
    shared FEND (C0 f1 C0 f2 C0) lost f2. Now one KISS stream per connection.
"""
import socket
import threading
import time
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports.ax25Port_TNC_EMU import TNC_EMU_TCP_CL
from cfg import log_helpers
from test_security_tcp import TestTncEmuServer

PAYLOAD = b'\x96\x88\x84\x40\x40\x40\x60\x96\x88\x84\x40\x40\x40\xe1\x03\xf0hello'

PAYLOAD2 = PAYLOAD.replace(b'hello', b'second')
PAYLOAD3 = PAYLOAD.replace(b'hello', b'third!')


def kiss_body(payload: bytes) -> bytes:
    return b'\x00' + payload.replace(b'\xdb', b'\xdb\xdd').replace(b'\xc0', b'\xdb\xdc')


def rx_in_thread(port, wait=3.0):
    """ one _rx() call in a thread: (finished, result) """
    res = {}
    th = threading.Thread(target=lambda: res.setdefault('r', port._rx()), daemon=True)
    th.start()
    th.join(wait)
    return not th.is_alive(), res.get('r')


class _Base(TestTncEmuServer):
    """ the port stand-in of test_security_tcp (only _rx/_tx_device), without its tests """

    def setUp(self):
        super().setUp()
        log_helpers._THROTTLE.reset()
        self.addCleanup(lambda: [cl.close() for cl in self.clients])


for _name in [n for n in vars(TestTncEmuServer) if n.startswith('test_')]:
    setattr(_Base, _name, None)


class TestServerStream(_Base):
    def frames(self, rounds=15):
        return self.rx_all(rounds)

    def test_eof_after_half_frame_drops_the_client(self):
        cl = self.connect()
        self.port._rx()                                     # accept
        cl.sendall(b'\xc0' + kiss_body(PAYLOAD)[:7])      # half a frame and EOF, read in the same _rx()
        cl.close()
        time.sleep(0.1)
        try:
            for _ in range(5):
                finished, _r = rx_in_thread(self.port)
                self.assertTrue(finished, '_rx() spins on EOF')
                if self.port._tnc_emu_connection is None:
                    break
        finally:
            self.port._loop_is_running = False              # ends a spinning thread of the old code
        self.assertIsNone(self.port._tnc_emu_connection)

    def test_next_client_after_half_frame_starts_clean(self):
        cl = self.connect()
        self.port._rx()
        cl.sendall(b'\xc0' + kiss_body(PAYLOAD)[:7])
        self.frames(3)
        cl.close()
        for _ in range(5):
            self.port._rx()
            if self.port._tnc_emu_connection is None:
                break
        cl2 = self.connect()
        self.port._rx()                                     # accept
        cl2.sendall(b'\xc0' + kiss_body(PAYLOAD2) + b'\xc0')
        self.assertEqual(self.frames(), [PAYLOAD2])

    def test_pause_inside_a_frame(self):
        cl = self.connect()
        self.port._rx()
        data = self.port.tnc_protocol.encode_tnc(PAYLOAD, 0)
        cl.sendall(data[:10])
        self.assertEqual(self.frames(3), [])                # socket timeouts while the frame is half there
        cl.sendall(data[10:])
        self.assertEqual(self.frames(), [PAYLOAD])

    def test_shared_fend(self):
        cl = self.connect()
        self.port._rx()
        cl.sendall(b'\xc0' + kiss_body(PAYLOAD) + b'\xc0' + kiss_body(PAYLOAD2) + b'\xc0' +
                   kiss_body(PAYLOAD3) + b'\xc0')
        self.assertEqual(self.frames(), [PAYLOAD, PAYLOAD2, PAYLOAD3])

    def test_several_frames_in_one_read(self):
        cl = self.connect()
        self.port._rx()
        enc = self.port.tnc_protocol.encode_tnc
        cl.sendall(enc(PAYLOAD, 0) + enc(PAYLOAD2, 0))
        self.assertEqual(self.frames(), [PAYLOAD, PAYLOAD2])


class TestClientPortEof(unittest.TestCase):
    def setUp(self):
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(('127.0.0.1', 0))
        self.srv.listen(1)
        self.addCleanup(self.srv.close)
        port = TNC_EMU_TCP_CL.__new__(TNC_EMU_TCP_CL)
        port.port_id = 3
        port._port_param = self.srv.getsockname()
        port._port_cfg = {}
        port.tnc_protocol = Kiss({})
        port.tnc_protocol.is_enabled = True
        port.tnc_protocol.set_param = False
        port._tnc_emu_connection = None
        port._tnc_emu_client_address = None
        port._loop_is_running = True
        port.device_is_running = True
        port.device = socket.socket()
        self.addCleanup(port.device.close)
        self.port = port

    def test_eof_after_half_frame_does_not_spin(self):
        self.port._rx()                                     # connect
        conn, _addr = self.srv.accept()
        conn.sendall(b'\xc0' + kiss_body(PAYLOAD)[:6])
        conn.close()
        time.sleep(0.1)
        try:
            finished = True
            for _ in range(3):
                finished, _r = rx_in_thread(self.port)
                if not finished or self.port._tnc_emu_connection is None:
                    break
        finally:
            self.port._loop_is_running = False
        self.assertTrue(finished, '_rx() spins on EOF')
        self.assertIsNone(self.port._tnc_emu_connection)

    def test_frames_from_the_server(self):
        self.port._rx()
        conn, _addr = self.srv.accept()
        self.addCleanup(conn.close)
        conn.sendall(b'\xc0' + kiss_body(PAYLOAD) + b'\xc0' + kiss_body(PAYLOAD2) + b'\xc0')
        got = []
        for _ in range(10):
            buf = self.port._rx()
            if buf is not None:
                got.append(buf.raw_data)
        self.assertEqual(got, [PAYLOAD, PAYLOAD2])


del TestTncEmuServer, _Base

if __name__ == '__main__':
    unittest.main()
