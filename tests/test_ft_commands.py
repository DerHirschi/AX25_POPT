"""
DEV-FileTransfer F1.6: the GUI only queues commands (request_abort / request_pause / request_wait),
the port thread carries them out in ft_crone; sending reads the file and its CRC in a worker
thread (load_async) instead of the Tk thread.
"""
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from ax25.ax25_ft.ax25FileTransfer import FileTransport
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(20000)


def run_until_started(lb, ft, extra=2):
    for _ in range(200):
        lb.step()
        if ft.time_start:
            break
    for _ in range(extra):
        lb.step()


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_cmd_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def sent_by_tx(self, lb):
        return b''.join(f for c, f in lb.wire_log if c == 'MD1TX')

    def received(self, name):
        path = os.path.join(self.dl, name)
        if not os.path.exists(path):
            return None
        with open(path, 'rb') as fh:
            return fh.read()


class TestCommandQueue(_Base):
    def test_request_does_nothing_outside_the_port_thread(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.request_abort()
            ft.request_wait(7)
            self.assertFalse(ft.abort)          # only queued
            self.assertEqual(ft.param_wait, 0)
            lb.step()                           # port thread: ft_crone
            self.assertTrue(ft.abort or ft.done)

    def test_abort_running_transfer(self):
        for proto in ('AutoBin', 'Yapp'):
            with ft_env(self.dl):
                lb = FtLoopback(pac_len=64, link_frames=2)
                ft = lb.start_tx(self.src, proto)
                run_until_started(lb, ft)
                self.assertTrue(ft.time_start, proto)
                ft.request_abort()
                self.assertTrue(lb.run(), proto)
            self.assertIsNone(lb.tx.ft_obj, proto)
            self.assertIsNone(lb.rx.ft_obj, proto)
            self.assertLess(len(self.sent_by_tx(lb)), len(DATA), proto)
            name = 'SRC.BIN' if proto == 'AutoBin' else 'src.bin'
            self.assertIsNone(self.received(name), proto)

    def test_abort_queued_transfer_sends_nothing(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.request_abort()
            self.assertTrue(lb.run())
        self.assertTrue(ft.done)
        self.assertEqual(self.sent_by_tx(lb), b'')

    def test_pause_and_resume(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64, link_frames=2)
            ft = lb.start_tx(self.src, 'AutoBin')     # YAPP cannot pause when sending
            run_until_started(lb, ft)
            self.assertTrue(ft.get_ft_can_pause())
            ft.request_pause()
            lb.step()
            self.assertTrue(ft.pause)
            for _ in range(5):                  # frames already in the buffer may still go out
                lb.step()
            sent = len(self.sent_by_tx(lb))
            for _ in range(50):
                lb.step()
            self.assertEqual(len(self.sent_by_tx(lb)), sent)
            ft.request_pause()                  # resume
            self.assertTrue(lb.run())
        self.assertEqual(self.received('SRC.BIN'), DATA)

    def test_wait(self):
        with ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.request_wait(3)
            ft.request_wait(-5)                 # never negative
            lb.step()
            self.assertEqual(ft.param_wait, 0)
            ft.request_wait(2)
            lb.step()
            self.assertEqual(ft.param_wait, 2)


class TestLoadAsync(_Base):
    def make(self, lb, path=None, proto='AutoBin'):
        ft = FileTransport(filename=path or self.src, protocol=proto, connection=lb.tx,
                           direction='TX', load_async=True)
        return ft

    def test_size_at_once_content_later(self):
        gate = threading.Event()
        real = FileTransport._read_file

        def slow(path):
            gate.wait(10)
            return real(path)

        with ft_env(self.dl), mock.patch.object(FileTransport, '_read_file', staticmethod(slow)):
            lb = FtLoopback(pac_len=64)
            ft = self.make(lb)                  # returns at once although reading blocks
            self.assertEqual(ft.raw_data_len, len(DATA))
            self.assertFalse(ft.e)
            self.assertFalse(ft.is_loaded)
            self.assertTrue(ft.ft_init())
            lb.tx.ft_queue.append(ft)
            for _ in range(10):
                lb.step()
            self.assertEqual(self.sent_by_tx(lb), b'')     # waits for the file
            gate.set()
            self.assertTrue(ft.wait_loaded(10))
            self.assertTrue(lb.run())
        self.assertEqual(ft.raw_data_crc, get_crc(DATA))
        self.assertEqual(self.received('SRC.BIN'), DATA)

    def test_all_protocols(self):
        for proto, name in (('AutoBin', 'SRC.BIN'), ('Yapp', 'src.bin'), ('YappC', 'src.bin')):
            with ft_env(self.dl):
                lb = FtLoopback(pac_len=64)
                ft = self.make(lb, proto=proto)
                self.assertTrue(ft.wait_loaded(10))
                ft.ft_init()
                lb.tx.ft_queue.append(ft)
                self.assertTrue(lb.run(), proto)
            self.assertEqual(self.received(name), DATA, proto)
            os.remove(os.path.join(self.dl, name))

    def test_missing_and_empty_file(self):
        lb = FtLoopback()
        self.assertTrue(self.make(lb, os.path.join(self.base, 'nope.bin')).e)
        empty = os.path.join(self.base, 'empty.bin')
        open(empty, 'wb').close()
        self.assertTrue(self.make(lb, empty).e)

    def test_read_error_ends_without_sending(self):
        with ft_env(self.dl), mock.patch.object(FileTransport, '_read_file',
                                                staticmethod(lambda p: (b'', 0, 'Permission denied'))):
            lb = FtLoopback(pac_len=64)
            ft = self.make(lb)
            self.assertTrue(ft.wait_loaded(10))
            lb.tx.ft_queue.append(ft)
            ft._init_pending = True             # ft_init was called before the error came
            ft.e = False
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertTrue(lb.run())
        self.assertTrue(ft.done)
        self.assertEqual(self.sent_by_tx(lb), b'')

    def test_sync_constructor_unchanged(self):
        ft = FileTransport(filename=self.src, protocol='AutoBin', connection=None, direction='TX')
        self.assertTrue(ft.is_loaded)
        self.assertEqual((ft.raw_data_len, ft.raw_data_crc), (len(DATA), get_crc(DATA)))


if __name__ == '__main__':
    unittest.main()
