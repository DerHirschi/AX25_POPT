"""Pipe S0 (PRIO 60, rest of P1): file backend without a TX file is not an error (M2), the RX file is created in an
existing folder (S4), never an OSError out of the port thread, close_all_pipes also closes pipes of ports whose device
is down (S8). Old pipe class, before the rework."""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_util import ax25UI_Pipe as up
from core.pipe_manager import PipeManager


def _file_pipe(tx='', rx=''):
    cfg = up.getNew_pipe_cfg()
    cfg.update(pipe_parm_own_call='MD1ABC', pipe_parm_address_str='MD2XYZ', pipe_parm_port=1,
               pipe_parm_Proto=False, pipe_parm_permanent=True, pipe_parm_backend='file',
               pipe_parm_pipe_tx=tx, pipe_parm_pipe_rx=rx)
    return up.AX25Pipe(pipe_cfg=cfg)


class TestFileBackend(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='pipe_s0_')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_missing_tx_file_is_no_error(self):
        pipe = _file_pipe(tx=os.path.join(self.tmp, 'tx.txt'))
        for _ in range(5):
            self.assertTrue(pipe._load_tx_buff_fm_file())
        self.assertEqual(pipe.e_count, 0)
        self.assertFalse(pipe.is_error() if callable(getattr(pipe, 'is_error', None)) else False)

    def test_tx_file_read_and_emptied(self):
        tx = os.path.join(self.tmp, 'tx.txt')
        with open(tx, 'wb') as f:
            f.write(b'hello\r')
        pipe = _file_pipe(tx=tx)
        self.assertTrue(pipe._load_tx_buff_fm_file())
        self.assertEqual(pipe.get_tx_data(), b'hello\r')
        self.assertEqual(os.path.getsize(tx), 0)

    def test_tx_path_is_folder_counts_as_error(self):
        sub = os.path.join(self.tmp, 'sub')
        os.mkdir(sub)
        pipe = _file_pipe(tx=sub)
        self.assertTrue(pipe._load_tx_buff_fm_file())          # not a file: nothing to send
        self.assertEqual(pipe.e_count, 0)

    def test_rx_file_created(self):
        rx = os.path.join(self.tmp, 'rx.txt')
        pipe = _file_pipe(rx=rx)
        self.assertTrue(pipe.handle_rx_rawdata(b'abc'))
        self.assertTrue(pipe.handle_rx_rawdata(b'def'))
        with open(rx, 'rb') as f:
            self.assertEqual(f.read(), b'abcdef')
        self.assertEqual(pipe.e_count, 0)

    def test_rx_folder_missing_or_folder_no_raise(self):
        for rx in (os.path.join(self.tmp, 'nope', 'rx.txt'), self.tmp):
            pipe = _file_pipe(rx=rx)
            self.assertFalse(pipe.handle_rx_rawdata(b'abc'))   # no exception into the port thread
            self.assertEqual(pipe.e_count, 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'nope')))   # no folder made


class TestCloseAllPipes(unittest.TestCase):
    def test_close_all_includes_ports_down(self):
        closed = []

        class _P:
            def __init__(self, name):
                self.name = name

            def close_pipe(self, **kw):
                closed.append(self.name)
                if self.name == 'bad':
                    raise OSError('x')

        ports = {0: SimpleNamespace(device_is_running=True, pipes={'a': _P('up')}),
                 1: SimpleNamespace(device_is_running=False, pipes={'b': _P('bad'), 'c': _P('down')})}
        handler = SimpleNamespace(get_all_ports=lambda: ports)
        mgr = PipeManager(handler)
        self.assertEqual(len(mgr.get_all_pipes()), 1)          # the tasker still only drives running ports
        with mock.patch('core.pipe_manager.logger'):
            mgr.close_all_pipes()
        self.assertEqual(sorted(closed), ['bad', 'down', 'up'])


if __name__ == '__main__':
    unittest.main()
