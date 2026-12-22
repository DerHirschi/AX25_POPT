"""Pipe S9 security review (SECURITY>CORE-3).
MUSS-1: the backend of a connected pipe opens only when its link is accepted (state 5 or above). The connection
object - and with it the pipe binding - comes with any first frame (XID, RR, I without a link); the allowlist asks at
the SABM. A link that never gets accepted never reaches the TCP service or the device.
Fake loop and backends from test_pipe_s1_manager; one test with the real PipeLoop and a tcp-client towards a
listening loopback socket. Calls are inventions (MD<n>xxx); the TCP port comes from the OS.
SOLL-1: the RX file grows at most to its limit, then the backend is in 'error'. SOLL-3: a lasting loop error logs
once per type and minute. SOLL-4: a tcp-client towards loopback is warned about (GUI, log)."""
import os
import shutil
import socket
import tempfile
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.pipe.loop import Channel, PipeLoop
from core.pipe import loop as loop_mod
from core.pipe import runtime
from core.pipe.backends.file_dev import FileBackend
from core.pipe.backends.tcp_client import TcpClientBackend
from core.pipe_manager import PipeManager
from tests.test_pipe_s1_manager import _Base, _Conn, _ui


class TestBackendOnlyAfterAccept(_Base):
    def proto(self, **kw):
        cfg = _ui(call='MD1ABC-5', pipe_parm_Proto=True, pipe_parm_port=-1, pipe_parm_address_str='', **kw)
        self.cfg.set_pipe_CFG(cfg)
        return cfg

    def conn(self, state):
        conn = _Conn(self.ports[1])
        conn.l3_state_id = state
        return conn

    def test_first_frame_without_connect_opens_nothing(self):
        conn = self.conn(1)                                     # built by an XID / RR / I: state S1
        self.assertTrue(self.mgr.attach_to_conn(conn, self.proto()))
        self.assertIsNotNone(conn.app_bind)                     # bound: no CLI for this call
        for _ in range(3):
            self.mgr.task()
        self.assertEqual(self.backends(), [])

    def test_refused_link_never_opens(self):
        conn = self.conn(1)
        self.mgr.attach_to_conn(conn, self.proto())
        conn.app_bind.close('link refused')                     # DM / link object gone before any accept
        conn.l3_state_id = 0
        self.mgr.task()
        self.mgr.task()
        self.assertEqual((self.backends(), self.mgr._conns), ([], {}))      # never in the loop: never opened

    def test_accepted_link_opens(self):
        conn = self.conn(1)
        self.mgr.attach_to_conn(conn, self.proto())
        self.mgr.task()
        self.assertEqual(self.backends(), [])
        conn.l3_state_id = 5                                    # SABM passed the allowlist, UA sent
        self.mgr.task()
        self.assertEqual(len(self.backends()), 1)
        self.mgr.task()
        self.assertEqual(len(self.backends()), 1)               # once

    def test_imported_pipe_without_call_never_starts(self):
        # SOLL-2: pipe_parm_own_call is a LOCAL_FIELD; a new pipe from an import arrives with own_call ''
        cfg = _ui()
        cfg['pipe_parm_own_call'] = ''
        self.cfg.d['1-MD1ABC'] = cfg                            # stored under its key, as the import does
        self.mgr.init_port(1)
        self.assertEqual((self.pipes(1), self.backends()), ([], []))
        self.assertIn('pipe_parm_own_call', self.mgr._last_error['1-MD1ABC'])
        proto = dict(cfg, pipe_parm_Proto=True)
        self.assertFalse(self.mgr.attach_to_conn(self.conn(5), proto))
        self.assertEqual(self.backends(), [])

    def test_running_link_opens_at_once(self):
        conn = self.conn(5)
        self.mgr.attach_to_conn(conn, self.proto())
        self.assertEqual(len(self.backends()), 1)


class TestRealLoopTcpClient(unittest.TestCase):
    """ the real loop: a tcp-client channel that is built but not added makes no TCP connection """
    def test_no_connect_before_add(self):
        srv = socket.socket()
        srv.bind(('127.0.0.1', 0))
        srv.listen(4)
        srv.settimeout(0.05)
        self.addCleanup(srv.close)
        port = srv.getsockname()[1]
        loop = PipeLoop(start_thread=False)
        self.addCleanup(loop.stop)
        ch = Channel(TcpClientBackend('127.0.0.1', port, send_at_init=b'hello'))

        def accepted():
            try:
                c, _addr = srv.accept()
            except socket.timeout:
                return None
            self.addCleanup(c.close)
            return c

        for _ in range(5):
            loop.run_once(0)
        self.assertIsNone(accepted())
        loop.add_channel(ch)
        c = None
        end = time.monotonic() + 3
        while c is None and time.monotonic() < end:
            loop.run_once(0.01)
            c = accepted()
        self.assertIsNotNone(c)
        c.settimeout(0.02)
        got = b''
        end = time.monotonic() + 3
        while len(got) < 5 and time.monotonic() < end:
            loop.run_once(0.01)
            try:
                got += c.recv(16)
            except socket.timeout:
                pass
        self.assertEqual(got, b'hello')


class TestRxFileLimit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='pipe_s9_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.rx = os.path.join(self.tmp, 'rx.txt')

    def test_full_file_takes_no_more(self):
        be = FileBackend(rx_path=self.rx, rx_max_bytes=10)
        self.assertEqual(be.write(b'12345678'), 8)
        self.assertEqual(be.state, 'up')
        self.assertEqual(be.write(b'abcd'), 2)
        self.assertEqual((be.state, open(self.rx, 'rb').read()), ('error', b'12345678ab'))
        self.assertIn('full', be.last_error)
        self.assertEqual(be.write(b'x'), 0)
        os.remove(self.rx)                                      # the other program took the file
        self.assertEqual((be.write(b'xyz'), be.state), (3, 'up'))

    def test_limit_from_cfg(self):
        cfg = {'pipe_parm_backend': 'file', 'pipe_parm_pipe_rx': self.rx}
        self.assertEqual(runtime.make_backend(cfg).rx_max_bytes, 10 * 1024 * 1024)
        cfg['pipe_parm_rx_max_kib'] = 2
        self.assertEqual(runtime.make_backend(cfg).rx_max_bytes, 2048)
        cfg['pipe_parm_rx_max_kib'] = 0
        self.assertEqual(runtime.make_backend(cfg).rx_max_bytes, 1024)


class TestLoopErrorThrottled(unittest.TestCase):
    def test_round_error_logged_once(self):
        loop = PipeLoop(start_thread=False)
        self.addCleanup(loop.stop)
        calls = []

        def boom(timeout=0.0):
            calls.append(1)
            if len(calls) >= 5:
                loop._stop.set()
            raise ValueError('lasting')

        with mock.patch.object(loop, 'run_once', boom), mock.patch.object(loop_mod.time, 'sleep'), \
                mock.patch.object(loop_mod, 'logger') as log:
            loop._run()
        self.assertEqual(len(calls), 5)
        self.assertEqual(log.log.call_count, 1)
        self.assertTrue(log.log.call_args.kwargs.get('exc_info'))


class TestLoopbackClient(unittest.TestCase):
    def cfg(self, host, backend='tcp-client'):
        return {'pipe_parm_backend': backend, 'pipe_be_address': (host, 10093)}

    def test_warning_for_loopback_only(self):
        self.assertEqual(PipeManager.warnings(self.cfg('127.0.0.1')), [('pipe_be_address', 'pipe_warn_loopback', ())])
        self.assertEqual(PipeManager.warnings(self.cfg('::1')), [('pipe_be_address', 'pipe_warn_loopback', ())])
        self.assertEqual(PipeManager.warnings(self.cfg('localhost')), [('pipe_be_address', 'pipe_warn_loopback', ())])
        self.assertEqual(PipeManager.warnings(self.cfg('192.0.2.7')), [])
        self.assertEqual(PipeManager.warnings(self.cfg('127.0.0.1', 'tcp-server')), [])

    def test_log_at_start(self):
        with mock.patch.object(runtime, 'log_throttled') as lt:
            runtime.make_backend(self.cfg('127.0.0.1'), reconnect=False)
            runtime.make_backend(self.cfg('192.0.2.7'), reconnect=False)
        self.assertEqual(lt.call_count, 1)
        self.assertIn('local user', lt.call_args.args[3])


if __name__ == '__main__':
    unittest.main()
