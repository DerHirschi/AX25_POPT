"""DEV-TNC PRIO 35: the PoPT terminal window as the client of a TNC2-EMU port (LocalTransport, attach/detach)."""
import socket
import time
import unittest

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu import transport as tr
from ax25.ax25_ports.tnc_emu.transport import LocalTransport, SerialTransport, LOCAL_OUT_MAX
from tests.test_tnc_emu_port import PORT_ID, setup_port_cfg, make_handler


class TestLocalTransport(unittest.TestCase):
    def test_round_trip(self):
        lt = LocalTransport(PORT_ID)
        events = []
        lt.on_client = lambda c, p: events.append((c, p))
        lt.open()
        self.assertTrue(lt.send(b'\x1bI MD1ABC\r'))
        self.assertTrue(lt.send(b'\x1bS1\r'))
        self.assertEqual(lt.poll(0.1), b'\x1bI MD1ABC\r\x1bS1\r')         # all waiting chunks at once
        self.assertEqual(lt.poll(0), b'')
        self.assertTrue(lt.write(b'* ') and lt.write(b'OK\r\n'))
        self.assertEqual(lt.take(), b'* OK\r\n')
        self.assertEqual(lt.take(), b'')
        lt.close()
        self.assertTrue(lt.closed)
        self.assertFalse(lt.send(b'x'))
        self.assertFalse(lt.write(b'x'))
        self.assertEqual(events, [(True, LocalTransport.PEER), (False, '')])

    def test_bounded(self):
        lt = LocalTransport(PORT_ID)
        lt.open()
        for _ in range(tr.LOCAL_IN_MAX):
            self.assertTrue(lt.send(b'a'))
        self.assertFalse(lt.send(b'a'))                 # full: the window says so, nothing blocks
        chunk = b'x' * 1000
        for _ in range(LOCAL_OUT_MAX // 1000 + 10):
            lt.write(chunk)
        self.assertLessEqual(len(lt.take()), LOCAL_OUT_MAX)
        self.assertGreater(lt.out_dropped, 0)

    def test_serial_occupant_needs_recent_bytes(self):
        now = [100.0]
        st = SerialTransport({'ser_dev': 'loop://'}, PORT_ID, clock=lambda: now[0])
        st.serial = object()            # open device, nothing received yet
        self.assertEqual(st.occupant(), '')
        st.last_rx = 99.0
        self.assertEqual(st.occupant(), 'serial loop://')
        now[0] = 99.0 + tr.SER_BUSY + 1
        self.assertEqual(st.occupant(), '')


class TestPortLocal(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = TNC2EMUPort(PORT_ID, make_handler())
        self.sock = None

    def tearDown(self):
        if self.sock is not None:
            self.sock.close()
        self.port.close_device()

    def loop(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.port._rx()
        return cond()

    def output_until(self, lt, needle: bytes, limit=2.0):
        got = b''

        def seen():
            nonlocal got
            got += lt.take()
            return needle in got
        self.loop(seen, limit)
        return got

    def test_window_drives_terminal(self):
        lt, why = self.port.attach_local()
        self.assertEqual(why, '')
        self.assertEqual(self.port.occupant(), LocalTransport.PEER)
        self.assertIn(b'PoPT TNC2-Emulator', self.output_until(lt, b'PoPT TNC2-Emulator'))    # sign-on
        lt.send(b'\x1bI MD1XYZ\r')
        self.assertIn(b'MD1XYZ', self.output_until(lt, b'MD1XYZ'))
        self.assertTrue(self.port.session.client)

    def test_tcp_client_refused_while_window_has_port(self):
        lt, _ = self.port.attach_local()
        self.loop(lambda: lt.connected)
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.sock.settimeout(0.05)

        def closed():
            try:
                return self.sock.recv(10) == b''
            except socket.timeout:
                return False
        self.assertTrue(self.loop(closed))
        self.assertFalse(self.port.transport.connected)
        self.assertEqual(self.port.transport.refused, 1)
        # window lets go: the next TCP client gets in
        self.port.detach_local(lt)
        self.assertTrue(self.loop(lambda: lt.closed))
        self.assertFalse(self.port.session.client)
        self.sock.close()
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.assertTrue(self.loop(lambda: self.port.transport.connected))
        self.assertTrue(self.port.session.client)

    def test_window_refused_while_tcp_client_connected(self):
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.assertTrue(self.loop(lambda: self.port.transport.connected))
        lt, why = self.port.attach_local()
        self.assertIsNone(lt)
        self.assertEqual(why, 'tcp 127.0.0.1')
        self.assertFalse(self.port.transport.suspended)
        self.assertEqual(self.port.occupant(), 'tcp 127.0.0.1')

    def test_one_window_only(self):
        lt, _ = self.port.attach_local()
        self.assertEqual(self.port.attach_local(), (None, LocalTransport.PEER))
        self.port.detach_local(lt)
        self.loop(lambda: lt.closed)
        lt2, why = self.port.attach_local()
        self.assertIsNotNone(lt2)

    def test_detach_before_port_thread_took_it(self):
        lt, _ = self.port.attach_local()
        self.port.detach_local(lt)
        self.port._rx()
        self.assertFalse(lt.connected)
        self.assertEqual(self.port.occupant(), '')
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.assertTrue(self.loop(lambda: self.port.transport.connected))

    def test_tcp_client_faster_than_takeover(self):
        """ review R21a NIT-2: a TCP client accepted between attach_local's check and 'suspended' keeps the
        port; the window is told 'in use' instead of sharing it """
        lt, _ = self.port.attach_local()
        self.port.transport.suspended = False           # as if _accept had read 'suspended' just before
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        end = time.monotonic() + 2
        while time.monotonic() < end and self.port.transport.client is None:
            self.port.transport.poll(0.01)
        self.assertIsNotNone(self.port.transport.client)
        self.port._rx()
        self.assertTrue(lt.closed)
        self.assertEqual(lt.busy_with, 'tcp 127.0.0.1')
        self.assertFalse(lt.connected)
        self.assertEqual(self.port.occupant(), 'tcp 127.0.0.1')
        self.assertTrue(self.port.session.client)
        self.assertFalse(self.port.transport.suspended)

    def test_port_close_closes_window_transport(self):
        lt, _ = self.port.attach_local()
        self.loop(lambda: lt.connected)
        self.port.close_device()
        self.assertTrue(lt.closed)
        self.assertEqual(self.port.attach_local(), (None, 'stopped'))


if __name__ == '__main__':
    unittest.main()
