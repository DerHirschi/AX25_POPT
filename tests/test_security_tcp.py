import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import socket
import tempfile
import time
import unittest
from types import SimpleNamespace

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports.ax25Port_TNC_EMU import TNC_EMU_TCP_SRV
from ax25.ax25_util.ax25UI_Pipe import AX25Pipe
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
    def setUp(self):
        super().setUp()
        pipe = AX25Pipe.__new__(AX25Pipe)
        pipe._device = self.srv
        pipe._pipe_cfg = {'pipe_parm_port': 1}
        pipe._backend_typ = 'TCP-Server'
        pipe._tcp_connection = None
        pipe._tcp_address = None
        pipe._tx_data = bytearray()
        pipe._is_error_limit = lambda: pipe.e_count > 3
        pipe._rx_data = bytearray()
        pipe._is_running = True
        pipe.e_count = 0
        pipe._parm_txt_encoder = 'UTF-8'
        pipe._connection = None
        self.pipe = pipe

    def tearDown(self):
        self.pipe._sec_close_client()
        super().tearDown()

    def test_text_session(self):
        cl = self.connect(b'hello pipe\r')
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.assertEqual(self.pipe._tx_data, b'hello pipe\r')
        self.pipe._rx_data = bytearray(b'answer\r')
        self.assertTrue(self.pipe._be_tcp_server_tx())
        self.assertEqual(cl.recv(100), b'answer\r')

    def test_tls_probe(self):
        cl = self.connect(b'\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03' + b'\x00' * 40)
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.assertEqual(self.pipe._tx_data, b'')
        self.assertIsNone(self.pipe._tcp_connection)
        self.assertTrue(self.closed_by_peer(cl))
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(LOCAL))

    def test_banned_refused(self):
        self.eng.ban(LOCAL, 600, reason='test')
        cl = self.connect()
        self.pipe._be_tcp_server_wait_f_client()
        self.assertIsNone(self.pipe._tcp_connection)
        self.assertTrue(self.closed_by_peer(cl))


    def test_s1_packet_radio_first_line_is_not_banned(self):
        cl = self.connect(b'connect DB0XYZ\r')
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.assertEqual(self.pipe._tx_data, b'connect DB0XYZ\r')
        self.assertIsNotNone(self.pipe._tcp_connection)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))
        cl.close()

    def test_s2_probe_in_warn_mode_only_reports(self):
        self.eng.rules['protocol_probe'].mode = 'warn'
        cl = self.connect(b'GET / HTTP/1.1\r\nHost: x\r\n\r\n')
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.assertIsNotNone(self.pipe._tcp_connection)               # session goes on
        self.assertTrue(self.pipe._tx_data.startswith(b'GET /'))
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(LOCAL))
        self.assertIn('protocol_probe', [e['kind'] for e in self.eng._events])
        cl.close()

    def test_s5_pipe_server_survives_security_close(self):
        cl = self.connect(b'hello\r')
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.eng.ban(LOCAL, 600, reason='test')
        self.pipe._rx_data = bytearray(b'to banned\r')
        self.assertFalse(self.pipe._be_tcp_server_tx())               # closes the client
        self.assertIsNone(self.pipe._tcp_connection)
        self.assertTrue(self.closed_by_peer(cl))
        # the next AX.25 data before a new client connects - before: None.sendall -> pipe dead
        self.pipe._rx_data = bytearray(b'more AX.25 data\r')
        self.assertFalse(self.pipe._be_tcp_server_tx())
        self.pipe._be_tcp_server_rx()
        self.assertTrue(self.pipe._is_running)
        self.assertEqual(self.pipe.e_count, 0)
        self.assertEqual(self.pipe._rx_data, b'')
        self.eng.unban(LOCAL)
        cl2 = self.connect(b'back\r')                                # server still accepts
        self.pipe._be_tcp_server_wait_f_client()
        self.pipe._be_tcp_server_rx()
        self.pipe._rx_data = bytearray(b'answer\r')
        self.assertTrue(self.pipe._be_tcp_server_tx())
        self.assertEqual(cl2.recv(100), b'answer\r')

    def test_s5_rx_after_close_by_other_thread(self):
        cl = self.connect(b'hello\r')
        self.pipe._be_tcp_server_wait_f_client()
        pipe, real = self.pipe, self.pipe._tcp_connection

        class ClosedMeanwhile:
            """ recv() of the RX thread while the TX thread closes the client for security """
            def recv(self, size):
                pipe._sec_close_client()
                real.close()
                raise OSError(9, 'Bad file descriptor')

            def close(self):
                real.close()

        pipe._tcp_connection = ClosedMeanwhile()
        pipe._be_tcp_server_rx()
        self.assertTrue(pipe._is_running)
        self.assertEqual(pipe.e_count, 0)
        self.assertEqual(pipe._tx_data, b'')                          # no "Pipe Error" text to AX.25
        cl.close()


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
