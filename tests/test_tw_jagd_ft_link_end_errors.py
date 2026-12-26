"""
Testwache hunt R67 (KOORDINATION: FT fix link end de04b39aa / 23250f8d5 / 55ed91cd6, in R67 ac8d6a7e6..519cc2620):
the link ends mid-transfer (AX25Conn.end_connection) while a step of the transfer end fails. Independent of the
fix tests: the link end must still run (link_disco), and the UDB fetch gate of the peer (end_hook, freed in
_udb_end) must be freed - the gate is what keeps the next user DB fetch of that partner out (30 min net).
Failing steps: the history entry (disk full, DB), the FT protocol log, closing the file.
"""
import cli  # noqa: F401
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ft import ax25FileTransfer as aft, ft_history
from tests.ft_loopback import FtLoopback, ft_env, worker_busy


class TestLinkEndWithAFailingStep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='tw_ft_end_')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = os.path.join(self.tmp, 'src.bin')
        with open(self.src, 'wb') as f:
            f.write(os.urandom(40000))
        self.rx_dir = os.path.join(self.tmp, 'rx')
        os.mkdir(self.rx_dir)

    def running(self, proto='Bin'):
        lb = FtLoopback(link_frames=1)
        lb.start_tx(self.src, proto)
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if not lb.step() and worker_busy():
                time.sleep(0.002)
                continue
            rx = lb.rx.ft_obj
            if rx is not None and rx.time_start and (rx.rx_count or 0) > 1000:
                return lb
        self.fail('transfer did not get under way')

    def end_with(self, patch_target, side='rx', proto='Bin'):
        with ft_env(self.rx_dir):
            lb = self.running(proto)
            ft = (lb.rx if side == 'rx' else lb.tx).ft_obj
            gate = mock.Mock(name='udb_gate_release')
            ft.end_hook = gate
            conn = mock.Mock()
            conn.ft_obj, conn.ft_queue = ft, []
            with mock.patch.object(*patch_target, side_effect=OSError(28, 'No space left on device')):
                AX25Conn.end_connection(conn)
        return ft, conn, gate

    def check(self, what, patch_target):
        for side in ('rx', 'tx'):
            with self.subTest(what=what, side=side):
                ft, conn, gate = self.end_with(patch_target, side)
                self.assertTrue(conn.link_disco.called, 'the link end must run')
                self.assertIsNone(conn.ft_obj)
                self.assertEqual(gate.call_count, 1, f'{what} failed: the UDB gate of the peer stays held')

    def test_history_entry_fails(self):
        self.check('history', (ft_history, 'record'))

    def test_protocol_log_fails(self):
        self.check('FT log', (aft, 'trace_end'))

    def test_all_steps_fail_at_once(self):
        """ close_file, FT log, statistics and history fail together: link end, gate freed once, done """
        err = OSError(28, 'No space left on device')
        for side in ('rx', 'tx'):
            with self.subTest(side=side), ft_env(self.rx_dir):
                lb = self.running()
                ft = (lb.rx if side == 'rx' else lb.tx).ft_obj
                gate = mock.Mock()
                ft.end_hook = gate
                conn = mock.Mock()
                conn.ft_obj, conn.ft_queue = ft, []
                proto = ft.class_protocol
                with mock.patch.object(ft_history, 'record', side_effect=err), \
                        mock.patch.object(aft, 'trace_end', side_effect=err), \
                        mock.patch.object(type(proto), 'close_file', side_effect=err):
                    AX25Conn.end_connection(conn)
                self.assertTrue(conn.link_disco.called)
                self.assertIsNone(conn.ft_obj)
                self.assertEqual(gate.call_count, 1)
                self.assertTrue(ft.done, 'a second end would run all again')

    def test_gate_hook_itself_fails(self):
        """ the release hook raises: the link still ends """
        with ft_env(self.rx_dir):
            lb = self.running()
            ft = lb.rx.ft_obj
            ft.end_hook = mock.Mock(side_effect=RuntimeError('udb'))
            conn = mock.Mock()
            conn.ft_obj, conn.ft_queue = ft, []
            AX25Conn.end_connection(conn)
        self.assertTrue(conn.link_disco.called)

    def test_baseline_gate_freed(self):
        """ counter-check of the probe: without a failing step the gate is freed once """
        with ft_env(self.rx_dir):
            lb = self.running()
            ft = lb.rx.ft_obj
            gate = mock.Mock()
            ft.end_hook = gate
            conn = mock.Mock()
            conn.ft_obj, conn.ft_queue = ft, []
            AX25Conn.end_connection(conn)
        self.assertEqual(gate.call_count, 1)


if __name__ == '__main__':
    unittest.main()
