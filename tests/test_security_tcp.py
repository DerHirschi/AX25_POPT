import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import socket
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports.ax25Port_TNC_EMU import TNC_EMU_TCP_SRV
from core.pipe.backends.tcp_server import TcpServerBackend
from core.security import install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine

LOCAL = '127.0.0.1'


class TcpEnv(unittest.TestCase):
    """ Real engine without worker thread; localhost is taken off the protection list. """
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_tcp_')
        cfg = getNew_security_cfg()
        for rule in ('protocol_probe', 'conn_flood', 'not_whitelisted'):
            cfg['rules'][rule]['mode'] = 'ban'
        self.eng = SecurityEngine(cfg, self.dir)
        self.eng.protect.replace([])
        install(SecurityAPI(self.eng, SecurityAdmin(self.eng)))
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind((LOCAL, 0))
        self.srv.listen(5)
        self.srv.settimeout(1)
        self.clients = []

    def tearDown(self):
        for cl in self.clients:
            cl.close()
        self.srv.close()
        uninstall()
        shutil.rmtree(self.dir, ignore_errors=True)

    def connect(self, data=b''):
        cl = socket.create_connection(self.srv.getsockname(), timeout=1)
        self.clients.append(cl)
        if data:
            cl.sendall(data)
        return cl

    @staticmethod
    def closed_by_peer(cl) -> bool:
        cl.settimeout(1)
        try:
            return cl.recv(10) == b''
        except (ConnectionResetError, socket.timeout):
            return True


class TestTncEmuServer(TcpEnv):
    def setUp(self):
        super().setUp()
        port = TNC_EMU_TCP_SRV.__new__(TNC_EMU_TCP_SRV)   # no config/thread: only _rx/_tx_device
        port.device = self.srv
        port.port_id = 2
        port._port_param = self.srv.getsockname()
        port._port_cfg = {}
        port.tnc_protocol = Kiss({})
        port.tnc_protocol.is_enabled = True
        port.tnc_protocol.set_param = False
        port._tnc_emu_connection = None
        port._tnc_emu_client_address = None
        port._loop_is_running = True
        port.device_is_running = True
        self.port = port

    def tearDown(self):
        self.port._sec_close_client()
        super().tearDown()

    def rx_all(self, rounds=10):
        frames = []
        for _ in range(rounds):
            buf = self.port._rx()
            if buf is not None and buf.raw_data:
                frames.append(buf.raw_data)
        return frames

    def test_kiss_client_works_and_is_counted(self):
        cl = self.connect()
        self.port._rx()                                      # accept
        payload = b'\x96\x88\x84\x40\x40\x40\x60\x96\x88\x84\x40\x40\x40\xe1\x03\xf0hello'
        cl.sendall(self.port.tnc_protocol.encode_tnc(payload, 0))
        self.assertIn(payload, self.rx_all())
        self.assertEqual(self.eng.traffic.ip_totals(LOCAL)['rx_pkts'], 1)
        self.port._tx_device(SimpleNamespace(data_bytes=payload))
        self.assertTrue(cl.recv(100).startswith(b'\xc0'))
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))

    def test_http_probe_bans_and_closes(self):
        cl = self.connect(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.port._rx()
        self.rx_all(3)
        self.assertTrue(self.closed_by_peer(cl))
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(LOCAL))
        self.assertIn('protocol_probe', [e['kind'] for e in self.eng._events])
        cl2 = self.connect()                                 # banned: refused at accept
        self.port._rx()
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl2))

    def test_whitelist(self):
        self.eng.apply_cfg(dict(self.eng.cfg, whitelist={'tnc_emu': {'enabled': True, 'nets': [{'net': '192.0.2.0/24'}]}}))
        self.eng.protect.replace([])
        cl = self.connect()
        self.port._rx()
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))
        self.eng.pump()
        self.assertEqual([e['kind'] for e in self.eng._events], ['tcp_connect', 'not_whitelisted'])

    def test_ban_during_session_closes_rx_and_tx(self):
        cl = self.connect()
        self.port._rx()
        self.assertIsNotNone(self.port._tnc_emu_connection)
        self.eng.ban(LOCAL, 600, reason='test')
        self.port._tx_device(SimpleNamespace(data_bytes=b'\x96' * 15))
        self.assertIsNone(self.port._tnc_emu_connection)
        self.assertTrue(self.closed_by_peer(cl))

    def test_connection_flood(self):
        for _ in range(10):
            self.connect()
            self.port._rx()
            self.port._sec_close_client()
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(LOCAL))
        self.assertEqual(self.eng.bans.get(LOCAL)['rule'], 'conn_flood')


class TestPipeServer(TcpEnv):
    """ the pipe tool's tcp-server backend (core/pipe, R40 MUSS-3: the old AX25Pipe is gone) with the real engine """
    def setUp(self):
        super().setUp()
        self.be = TcpServerBackend(LOCAL, 0, port_id=1)
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            self.be.open()
        self.addr = self.be._srv.getsockname()

    def tearDown(self):
        self.be.close()
        super().tearDown()

    def connect(self, data=b''):
        cl = socket.create_connection(self.addr, timeout=1)
        self.clients.append(cl)
        if data:
            cl.sendall(data)
        return cl

    def pump(self, until, rounds=200):
        out = b''
        for _ in range(rounds):
            self.be.tick()
            out += self.be.read(4096)
            if until(out):
                break
            time.sleep(0.005)
        return out

    def accepted(self):
        self.pump(lambda _o: self.be.client_connected or self.be.refused, rounds=100)
        return self.be.client_connected

    def test_text_session(self):
        cl = self.connect(b'hello pipe\r')
        self.assertTrue(self.accepted())
        self.assertEqual(self.pump(lambda o: len(o) >= 11), b'hello pipe\r')
        self.assertEqual(self.be.write(b'answer\r'), 7)
        self.assertEqual(cl.recv(100), b'answer\r')

    def test_tls_probe(self):
        cl = self.connect(b'\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03' + b'\x00' * 300)
        self.assertTrue(self.accepted())
        self.assertEqual(self.pump(lambda _o: not self.be.client_connected), b'')
        self.assertFalse(self.be.client_connected)
        self.assertTrue(self.closed_by_peer(cl))
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(LOCAL))

    def test_banned_refused(self):
        self.eng.ban(LOCAL, 600, reason='test')
        cl = self.connect()
        self.assertFalse(self.accepted())
        self.assertTrue(self.closed_by_peer(cl))

    def test_s1_packet_radio_first_line_is_not_banned(self):
        cl = self.connect(b'connect DB0XYZ\r')
        self.assertTrue(self.accepted())
        self.assertEqual(self.pump(lambda o: len(o) >= 15), b'connect DB0XYZ\r')
        self.assertTrue(self.be.client_connected)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))
        cl.close()

    def test_s2_probe_in_warn_mode_only_reports(self):
        self.eng.rules['protocol_probe'].mode = 'warn'
        cl = self.connect(b'SSH-2.0-OpenSSH_9.6\r\n')
        self.assertTrue(self.accepted())
        self.assertTrue(self.pump(lambda o: len(o) >= 21).startswith(b'SSH-2.0'))    # session goes on
        self.assertTrue(self.be.client_connected)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))
        self.assertIn('protocol_probe', [e['kind'] for e in self.eng._events])
        cl.close()

    def test_http_closes_even_in_warn_mode(self):
        # R40 SOLL-3: a web page can POST to 127.0.0.1; HTTP never goes on air
        self.eng.rules['protocol_probe'].mode = 'warn'
        cl = self.connect(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.assertTrue(self.accepted())
        self.assertEqual(self.pump(lambda _o: not self.be.client_connected), b'')
        self.assertTrue(self.closed_by_peer(cl))

    def test_s5_pipe_server_survives_security_close(self):
        cl = self.connect(b'hello\r')
        self.assertTrue(self.accepted())
        self.pump(lambda o: len(o) >= 6)
        self.eng.ban(LOCAL, 600, reason='test')
        self.assertEqual(self.be.write(b'to banned\r'), 10)             # dropped, the client is closed
        self.assertFalse(self.be.client_connected)
        self.assertTrue(self.closed_by_peer(cl))
        self.assertEqual(self.be.write(b'more AX.25 data\r'), 16)      # no client: dropped, no error
        self.assertEqual(self.be.state, 'up')
        self.eng.unban(LOCAL)
        cl2 = self.connect(b'back\r')                                # server still accepts
        self.assertTrue(self.accepted())
        self.assertEqual(self.pump(lambda o: len(o) >= 5), b'back\r')
        self.assertEqual(self.be.write(b'answer\r'), 7)
        self.assertEqual(cl2.recv(100), b'answer\r')


class TestTncEmuKissOff(TestTncEmuServer):
    def test_s6_kiss_off_does_not_crash(self):
        self.port.tnc_protocol.is_enabled = False
        self.assertEqual(self.port.tnc_protocol.decode_tnc_multi_ch(b'abc'), (b'abc', 0))
        cl = self.connect()
        self.port._rx()                                               # accept
        cl.sendall(b'\xc0\x00raw frame without kiss\xc0')
        frames = self.rx_all(3)                                       # ValueError in the port loop before
        self.assertTrue(frames)
        cl.close()

    # the inherited tests run with KISS on in the parent class already
    test_kiss_client_works_and_is_counted = None
    test_http_probe_bans_and_closes = None
    test_whitelist = None
    test_ban_during_session_closes_rx_and_tx = None
    test_connection_flood = None


class TestNullSecurity(unittest.TestCase):
    def test_tcp_helpers(self):
        null = NullSecurity()
        self.assertTrue(null.accept('pipe', '192.0.2.1'))
        self.assertTrue(null.check_data('pipe', '192.0.2.1', b'GET / HTTP/1.1'))


if __name__ == '__main__':
    unittest.main()
