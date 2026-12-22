"""Pipe hardening review R40 (SECURITY>CORE-5).
SOLL-3: the tcp-server holds the first bytes of a session back until a line end, HEAD_MAX bytes or HEAD_WAIT s, so
check_data() sees the whole request line however little room AX.25 has; an HTTP request line closes the client even
while the security system is off. SOLL-5: a 'proto' pipe takes at most PROTO_CONN_MAX connections, a tcp-server or
serial one only one. SOLL-6: a tcp-server not on loopback starts only with an active security whitelist 'pipe' and
checks it again at every accept.
Real sockets on loopback with ports from the OS, fake security and clock. Calls are inventions (MD<n>xxx)."""
import socket
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.pipe.backends import tcp_server as srv_mod
from core.pipe.backends.tcp_server import HEAD_MAX, HEAD_WAIT, TcpServerBackend, http_request_line
from core.pipe_manager import PROTO_CONN_MAX, proto_conn_limit
from tests.test_pipe_s1_manager import _Base, _Conn, _ui


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Admin:
    def __init__(self, sec):
        self.sec = sec

    def get_cfg(self):
        return {'whitelist': {'pipe': {'enabled': self.sec.wl, 'nets': ['127.0.0.0/8'] if self.sec.wl else []}}}


class _Sec:
    """ check_data says True like a security system that is off; the test reads what it was given """
    def __init__(self, active=False, whitelist=False, probe_ok=True):
        self.on, self.wl, self.probe_ok = active, whitelist, probe_ok
        self.admin = _Admin(self)
        self.checked, self.reports, self.accepted = [], [], 0

    def is_active(self):
        return self.on

    def register_service(self, *a, **k):
        pass

    def unregister_service(self, *a, **k):
        pass

    def notice(self, *a, **k):
        return 0

    def accept(self, *a, **k):
        self.accepted += 1
        return True

    def allow(self, *a, **k):
        return True

    def allow_tx(self, *a, **k):
        return True

    def check_data(self, svc, ip, data, expect='any', port_id=-1):
        self.checked.append(bytes(data))
        return self.probe_ok

    def count(self, *a, **k):
        pass

    def report(self, svc, ip, kind, port_id=-1, **detail):
        self.reports.append((kind, detail.get('probe')))


class _SrvBase(unittest.TestCase):
    def setUp(self):
        lp = mock.patch.object(srv_mod, 'logger')
        lp.start()
        self.addCleanup(lp.stop)
        self.clock = _Clock()
        self.socks = []
        self.addCleanup(self._close)

    def _close(self):
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass

    def server(self, host='127.0.0.1', sec=None):
        self.sec = sec or _Sec()
        be = TcpServerBackend(host, 0, port_id=1, security=self.sec, clock=self.clock)
        with mock.patch('core.pipe.backends.tcp_server.warn_pipe_server_not_loopback'):
            be.open()
        self.addCleanup(be.close)
        return be

    def connect(self, be):
        c = socket.create_connection(('127.0.0.1', be._srv.getsockname()[1]), timeout=2)
        self.socks.append(c)
        end = time.monotonic() + 2
        while not be.client_connected and time.monotonic() < end:
            be.read(0)
            time.sleep(0.005)
        self.assertTrue(be.client_connected)
        return c

    @staticmethod
    def pump(be, room=1, rounds=60, until=None):
        """ the loop with a nearly full to_ax25: read() gets a room of one byte """
        out = b''
        for _ in range(rounds):
            be.tick()
            out += be.read(room)
            if until is not None and until(out):
                break
            time.sleep(0.005)
        return out


class TestHeadHeldBack(_SrvBase):
    def test_check_data_sees_the_whole_line_with_little_room(self):
        be = self.server()
        c = self.connect(be)
        c.sendall(b'SSH-2.0-OpenSSH_9.6\r\n')
        out = self.pump(be, until=lambda o: len(o) >= 21, rounds=200)
        self.assertEqual(self.sec.checked, [b'SSH-2.0-OpenSSH_9.6\r\n'])     # not the first byte only
        self.assertEqual(out, b'SSH-2.0-OpenSSH_9.6\r\n')                    # 'off': passes, in order

    def test_http_request_line_closed_while_security_is_off(self):
        be = self.server()
        c = self.connect(be)
        c.sendall(b'POST /x HTTP/1.1\r\nHost: 192.0.2.1\r\n\r\nC MD2XYZ\r')
        out = self.pump(be, until=lambda o: not be.client_connected)
        self.assertEqual(out, b'')                                  # nothing of the request goes on air
        self.assertFalse(be.client_connected)
        self.assertEqual((self.sec.reports, be.refused), ([('protocol_probe', 'http')], 1))
        self.assertEqual(be.state, 'up')                            # the server keeps listening

    def test_foreign_protocol_by_security_closes(self):
        be = self.server(sec=_Sec(probe_ok=False))
        c = self.connect(be)
        c.sendall(b'\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03' + bytes(250))
        out = self.pump(be)
        self.assertEqual(out, b'')
        self.assertFalse(be.client_connected)
        self.assertEqual(len(self.sec.checked[0]), HEAD_MAX)

    def test_typed_start_without_line_end_goes_on_after_wait(self):
        be = self.server()
        c = self.connect(be)
        c.sendall(b'hi')
        self.assertEqual(self.pump(be, room=64, rounds=20), b'')      # held
        self.clock.t += HEAD_WAIT
        self.assertEqual(self.pump(be, room=64, until=lambda o: o == b'hi'), b'hi')
        c.sendall(b' there')                                        # checked once: no more holding
        self.assertEqual(self.pump(be, room=64, until=lambda o: o == b' there'), b' there')

    def test_leading_empty_lines_do_not_end_the_hold(self):
        be = self.server()
        c = self.connect(be)
        c.sendall(b'\r\n\r\nGET / HTTP/1.1\r\n')
        out = self.pump(be, room=64, until=lambda o: not be.client_connected)
        self.assertEqual((out, be.client_connected), (b'', False))

    def test_request_line_matcher(self):
        for head in (b'GET / HTTP/1.1', b'\r\nPOST /api', b'OPTIONS * HTTP/1.1', b'GET http://x/', b'PUT /'):
            self.assertTrue(http_request_line(head), head)
        for head in (b'GET', b'get / ', b'GETTING READY', b'GET MAIL', b'HEAD UP', b'C MD2XYZ'):
            self.assertFalse(http_request_line(head), head)


class TestNotLoopbackNeedsWhitelist(_SrvBase):
    def test_open_listener_refused_without_whitelist(self):
        for sec in (_Sec(active=False, whitelist=True), _Sec(active=True, whitelist=False)):
            be = self.server('0.0.0.0', sec)
            self.assertEqual(be.state, 'error')
            self.assertIsNone(be._srv)
            self.assertIn('whitelist', be.last_error)

    def test_whitelist_checked_again_at_accept(self):
        be = self.server('0.0.0.0', _Sec(active=True, whitelist=True))
        self.assertEqual(be.state, 'up')
        self.connect(be)
        be._drop_client()
        self.sec.wl = False                                         # switched off while listening
        c = socket.create_connection(('127.0.0.1', be._srv.getsockname()[1]), timeout=2)
        self.socks.append(c)
        self.pump(be, rounds=40, until=lambda o: be.refused)
        self.assertFalse(be.client_connected)
        self.assertEqual((be.refused, self.sec.accepted), (1, 1))

    def test_loopback_needs_no_whitelist(self):
        be = self.server('127.0.0.1', _Sec(active=False))
        self.assertEqual(be.state, 'up')
        self.connect(be)


class TestProtoConnLimit(_Base):
    def proto(self, **kw):
        cfg = _ui(call='MD1ABC-5', pipe_parm_Proto=True, pipe_parm_port=-1, pipe_parm_address_str='', **kw)
        self.cfg.set_pipe_CFG(cfg)
        return cfg

    def conn(self):
        conn = _Conn(self.ports[1])
        conn.l3_state_id = 5
        return conn

    def test_limits(self):
        self.assertEqual(proto_conn_limit({'pipe_parm_backend': 'tcp-server'}), 1)
        self.assertEqual(proto_conn_limit({'pipe_parm_backend': 'serial'}), 1)
        self.assertEqual(proto_conn_limit({'pipe_parm_backend': 'tcp-client'}), PROTO_CONN_MAX)

    def test_second_caller_on_tcp_server_refused(self):
        cfg = self.proto()
        first, second = self.conn(), self.conn()
        self.assertTrue(self.mgr.attach_to_conn(first, cfg))
        self.assertFalse(self.mgr.attach_to_conn(second, cfg))
        self.assertIsNone(second.app_bind)
        self.assertEqual(len(self.backends()), 1)
        self.assertIn('busy', self.mgr._last_error['-1-MD1ABC-5'])
        first.app_bind.close('link ended')                           # the first leaves: the next one gets it
        self.mgr.task()
        self.assertTrue(self.mgr.attach_to_conn(self.conn(), cfg))

    def test_tcp_client_up_to_the_limit(self):
        cfg = self.proto(pipe_parm_backend='tcp-client')
        got = [self.mgr.attach_to_conn(self.conn(), cfg) for _ in range(PROTO_CONN_MAX + 1)]
        self.assertEqual(got, [True] * PROTO_CONN_MAX + [False])


if __name__ == '__main__':
    unittest.main()
