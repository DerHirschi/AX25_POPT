"""Pipe review CLEANUP>CORE-8 (S0-S5): fixes before S6.
MUSS-1 serial write never sends bytes twice (own os.write on the fd; without fd a timeout counts as sent),
SOLL-1 loop: no add after stop, a read that raises pauses the channel (no busy loop), log throttled,
SOLL-2 an old serial reader never marks a reopened device lost, SOLL-3 tcp-client connect timeout,
SOLL-5 PipeManager.task goes on after one pipe raised, NIT-1/2/3/6."""
import os
import socket
import threading
import time
import unittest
from unittest import mock

from core import pipe_manager as pmod
from core.pipe import loop as loop_mod
from core.pipe.loop import PipeLoop
from core.pipe.backends import serial_dev, tcp_client, tcp_server
from core.pipe.backends.base import Backend
from core.pipe.backends.serial_dev import SerialBackend
from core.pipe.backends.tcp_client import TcpClientBackend


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class SerialTimeoutException(Exception):
    """ same name as pyserial's: the backend checks the type name, pyserial is not needed """


class _Dev:
    """ fake pyserial device; fd: write end of a pipe (posix path) or None (pyserial write path) """
    def __init__(self, fd=None, take=None):
        self.fd, self.take = fd, take
        self.written = bytearray()
        self.closed = threading.Event()

    def fileno(self):
        if self.fd is None:
            raise AttributeError('no fd')
        return self.fd

    def read(self, n):
        self.closed.wait(0.05)
        return b''

    def write(self, data):
        if self.take is not None:                    # pyserial: bytes went out, then the timeout
            self.written += data[:self.take]
            raise SerialTimeoutException('Write timeout')
        self.written += data
        return len(data)

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed.set()


class _Mod:
    def __init__(self, dev):
        self.dev = dev

    def Serial(self, *a, **k):
        return self.dev


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.loop = PipeLoop(clock=self.clock, start_thread=False)
        self.addCleanup(self.loop.stop)
        for m in (loop_mod, serial_dev, tcp_client, tcp_server, pmod):
            p = mock.patch.object(m, 'logger')
            p.start()
            self.addCleanup(p.stop)

    def spin(self, cond, rounds=500):
        for _ in range(rounds):
            self.loop.run_once(0.01)
            if cond():
                return True
        return cond()


@unittest.skipUnless(os.name == 'posix', 'fd path is posix only')
class TestSerialWriteFd(_Base):
    def test_no_duplicate_with_full_device_buffer(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        dev = _Dev(fd=w)
        be = SerialBackend('/dev/ttyMD0', 9600, send_at_init=b'INIT\r', clock=self.clock, serial_module=_Mod(dev))
        ch = self.loop.add(be)
        self.loop.run_once(0)
        self.assertEqual(be.write_fileno(), w)
        os.set_blocking(r, False)
        sent = os.urandom(300 * 1024)                  # more than the pipe buffer: partial writes, EAGAIN
        pos, got = 0, bytearray()
        for _ in range(5000):
            if pos < len(sent):
                pos += self.loop.put(ch, sent[pos:pos + 32768])
            self.loop.run_once(0.001)
            try:
                got += os.read(r, 4096)                 # slow device
            except BlockingIOError:
                pass
            if len(got) == len(sent) + 5:
                break
        self.assertEqual(bytes(got), b'INIT\r' + sent)  # greeting first, every byte exactly once
        self.assertEqual(dev.written, b'')               # pyserial's write was never used
        self.loop.remove(ch)
        os.close(w)


class TestSerialWriteNoFd(_Base):
    def test_timeout_counts_as_sent(self):
        dev = _Dev(fd=None, take=3)
        be = SerialBackend('COM3', 9600, clock=self.clock, serial_module=_Mod(dev))
        ch = self.loop.add(be)
        self.loop.run_once(0)
        self.loop.put(ch, b'abcdef')
        self.spin(lambda: len(ch.to_backend) == 0)
        self.spin(lambda: False, rounds=3)
        self.assertEqual(bytes(dev.written), b'abc')     # loss, never 'abcabc...'
        self.assertEqual(be.tx_timeouts, 1)
        self.assertEqual(be.state, 'up')

    def test_greeting_kept_until_written(self):
        dev = _Dev(fd=None)
        be = SerialBackend('COM3', 9600, send_at_init=b'HI', clock=self.clock, serial_module=_Mod(dev))
        self.loop.add(be)
        self.loop.run_once(0)
        self.assertTrue(self.spin(lambda: bytes(dev.written) == b'HI'))


class TestSerialOldReader(_Base):
    def test_old_reader_does_not_mark_new_device_lost(self):
        dev = _Dev()
        be = SerialBackend('COM3', 9600, clock=self.clock, serial_module=_Mod(dev))
        be.open()
        self.addCleanup(be.close)
        old = mock.Mock()
        old.read.side_effect = OSError('closed device')
        be._read_loop(old, threading.Event())            # a reader of an earlier, closed device
        self.assertEqual(be._lost, '')
        be.tick(self.clock.t)
        self.assertEqual(be.state, 'up')

    def test_each_reader_own_event(self):
        dev = _Dev()
        be = SerialBackend('COM3', 9600, clock=self.clock, serial_module=_Mod(dev))
        be.open()
        first = be._stop
        be._close_dev()
        dev.closed.clear()
        be._open_dev()
        self.addCleanup(be.close)
        self.assertTrue(first.is_set())
        self.assertIsNot(be._stop, first)
        self.assertFalse(be._stop.is_set())


class TestLoopSoll1(_Base):
    def test_add_after_stop_refused(self):
        loop = PipeLoop(start_thread=False)
        loop.stop()
        with self.assertRaises(RuntimeError):
            loop.add(Backend())

    def test_read_error_pauses_channel(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        b.send(b'x')                                     # always readable

        class Broken(Backend):
            kind = 'broken'
            reads = 0

            def open(self):
                self._set_state('up')

            def fileno(self):
                return a.fileno()

            def read(self, room):
                Broken.reads += 1
                raise RuntimeError('boom')

            def write(self, data):
                return len(data)

        ch = self.loop.add(Broken())
        t0 = time.monotonic()
        for _ in range(20):
            self.loop.run_once(0.01)
        self.assertLess(time.monotonic() - t0, loop_mod.READ_ERROR_PAUSE_S)
        self.assertEqual(Broken.reads, 1)
        self.assertEqual(ch.backend.state, 'error')
        self.assertEqual(loop_mod.logger.log.call_count + loop_mod.logger.error.call_count, 1)

    def test_hanging_thread_closes_wake_sockets_itself(self):
        loop = PipeLoop()
        release = threading.Event()

        class Hang(Backend):
            kind = 'hang'

            def open(self):
                self._set_state('up')

            def tick(self, now=None):
                release.wait(5)                          # the loop hangs in this round

            def write(self, data):
                return len(data)
        loop.add(Hang())
        time.sleep(0.1)
        loop.stop(timeout=0.1)
        self.assertNotEqual(loop._wake_r.fileno(), -1)   # still open: the loop thread owns them now
        release.set()
        loop._thread.join(3)
        self.assertFalse(loop._thread.is_alive())
        self.assertEqual((loop._wake_r.fileno(), loop._wake_w.fileno()), (-1, -1))

    def test_select_error_sleeps(self):
        with mock.patch.object(loop_mod.select, 'select', side_effect=ValueError('fd -1')), \
                mock.patch.object(loop_mod.time, 'sleep') as slp:
            self.loop.run_once(0.2)
        slp.assert_called_once_with(0.2)


class TestTcpClientSoll3(_Base):
    def test_connect_timeout(self):
        be = TcpClientBackend('192.0.2.1', 10093, clock=self.clock)
        sock = socket.socket()
        be._sock, be._connecting, be._connect_started = sock, True, self.clock.t
        be.state = 'starting'
        be.tick(self.clock.t + tcp_client.CONNECT_TIMEOUT_S - 1)
        self.assertEqual(be.state, 'starting')
        be.tick(self.clock.t + tcp_client.CONNECT_TIMEOUT_S + 1)
        self.assertEqual(be.state, 'waiting')
        self.assertIn('connect timed out', be.last_error)
        self.assertEqual(sock.fileno(), -1)              # closed

    def test_no_second_resolver_while_first_hangs(self):
        be = TcpClientBackend('name.invalid', 10093, clock=self.clock)
        hang = threading.Event()
        self.addCleanup(hang.set)
        be._resolver = threading.Thread(target=hang.wait, daemon=True)
        be._resolver.start()
        be.state = 'waiting'
        be.tick(self.clock.t + 100)
        self.assertEqual((be.state, be._resolve), ('waiting', None))

    def test_connect_raises_closes_socket(self):
        be = TcpClientBackend('192.0.2.1', 10093, clock=self.clock)
        made = []
        real = socket.socket

        def mk(*a, **k):
            s = real(*a, **k)
            made.append(s)
            return s
        with mock.patch.object(tcp_client.socket, 'socket', side_effect=mk), \
                mock.patch.object(real, 'connect_ex', side_effect=OSError('boom'), create=True):
            be._connect('192.0.2.1', self.clock.t)
        self.assertEqual(be.state, 'waiting')
        self.assertEqual(made[0].fileno(), -1)


class TestManagerTaskSoll5(unittest.TestCase):
    def test_one_pipe_raises_others_run(self):
        class P:
            def __init__(self, fail):
                self.fail, self.runs, self.uid = fail, 0, f'p{fail}'

            def cron_exec(self):
                self.runs += 1
                if self.fail:
                    raise RuntimeError('broken pipe')
        pipes = [P(True), P(False)]
        mgr = pmod.PipeManager.__new__(pmod.PipeManager)
        with mock.patch.object(pmod.PipeManager, 'get_all_pipes', return_value=pipes), \
                mock.patch.object(pmod, 'logger'):
            mgr.task()
        self.assertEqual([p.runs for p in pipes], [1, 1])


class TestServerUnregister(_Base):
    def test_close_unregisters(self):
        sec = mock.Mock()
        sec.accept.return_value = True
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        be = tcp_server.TcpServerBackend('127.0.0.1', port, port_id=2, security=sec, clock=self.clock)
        with mock.patch('ax25.ax25_util.ax25UI_Pipe.warn_pipe_server_not_loopback'):
            be.open()
        be.close()
        sec.unregister_service.assert_called_once_with('pipe', port_id=2)


if __name__ == '__main__':
    unittest.main()
