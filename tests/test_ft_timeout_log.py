"""
DEV-FileTransfer F1.7: activity timeout (ft_cfg activity_timeout_s) and logging in ax25/ax25_ft
(LOG_LEITFADEN: no print, peer faults are not ERROR, context first).
"""
import ast
import os
import shutil
import tempfile
import unittest
from unittest import mock

import ax25.ax25_ft.ax25FileTransfer as ft_mod
from ft_loopback import FtLoopback, ft_env

DATA = os.urandom(5000)
FT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ax25', 'ax25_ft')


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_to_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.clock = Clock()
        patcher = mock.patch.object(ft_mod, '_now', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def pump_rx(self, lb, n=4):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def start_autobin_rx(self, lb):
        lb.inject_rx(b'#BIN#%d#|0#$00000000#X.BIN\r' % len(DATA))
        ans = self.pump_rx(lb)
        self.assertIn(b'#OK#', ans)
        lb.inject_rx(DATA[:1000])
        self.pump_rx(lb, 2)


class TestActivityTimeout(_Base):
    def test_silent_sender_is_aborted(self):
        with ft_env(self.dl, activity_timeout_s=600):
            lb = FtLoopback()
            self.start_autobin_rx(lb)
            self.clock.t += 599
            self.assertNotIn(b'#ABORT#', self.pump_rx(lb))
            self.clock.t += 2
            with self.assertLogs('PoPT', level='WARNING') as log:
                ans = self.pump_rx(lb, 6)
        self.assertIn(b'#ABORT#', ans)
        self.assertIn('no progress for 600 s', '\n'.join(log.output))
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(os.listdir(self.dl), ['X.BIN.popt-part'])

    def test_data_keeps_it_alive(self):
        with ft_env(self.dl, activity_timeout_s=600):
            lb = FtLoopback()
            self.start_autobin_rx(lb)
            for i in range(1, 4):
                self.clock.t += 500
                lb.inject_rx(DATA[i * 1000:(i + 1) * 1000])
                self.assertNotIn(b'#ABORT#', self.pump_rx(lb, 2))
            lb.inject_rx(DATA[4000:])
            self.pump_rx(lb, 6)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(os.listdir(self.dl), ['X.BIN.popt-part'])      # crc 0 in the header: kept as .part

    def test_zero_is_never(self):
        with ft_env(self.dl, activity_timeout_s=0):
            lb = FtLoopback()
            self.start_autobin_rx(lb)
            self.clock.t += 10 ** 6
            self.assertNotIn(b'#ABORT#', self.pump_rx(lb))
            self.assertIsNotNone(lb.rx.ft_obj)
            lb.rx.ft_obj.ft_abort()             # e.g. disconnect: closes the '.part'

    def test_paused_transfer_does_not_time_out(self):
        with ft_env(self.dl, activity_timeout_s=60):
            lb = FtLoopback(pac_len=64, link_frames=1)
            ft = lb.start_tx(self.src, 'AutoBin')
            for _ in range(50):
                lb.step()
                if ft.time_start:
                    break
            lb.step()
            ft.request_pause()
            lb.step()
            self.assertTrue(ft.pause)
            for _ in range(5):
                self.clock.t += 1000
                lb.step()
            self.assertFalse(ft.abort)
            ft.request_pause()
            self.assertTrue(lb.run())
        self.assertFalse(ft.abort)

    def test_slow_link_is_progress(self):
        """ TX: the whole file sits in the link buffer, the peer says nothing until the end """
        with ft_env(self.dl, activity_timeout_s=60):
            lb = FtLoopback(pac_len=64, link_frames=1)
            ft = lb.start_tx(self.src, 'AutoBin')
            for _ in range(400):
                self.clock.t += 50          # each frame takes 50 s on the air
                lb.step()
                if ft.done:
                    break
            self.assertTrue(lb.run())
        self.assertFalse(ft.abort)
        with open(os.path.join(self.dl, 'SRC.BIN'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_send_pause_raises_the_limit(self):
        with ft_env(self.dl, activity_timeout_s=60):
            lb = FtLoopback(pac_len=64)
            ft = lb.start_tx(self.src, 'AutoBin')
            ft.param_wait = 100
            lb.step()
            self.clock.t += 250             # < 3 x 100 s
            lb.tx._ft_cron()
            self.assertFalse(ft.abort)
            self.clock.t += 400
            lb.tx._ft_cron()
            self.assertTrue(ft.abort or ft.done)


class TestAutobinCrc(_Base):
    def test_crc_mismatch_keeps_part(self):
        with ft_env(self.dl):
            lb = FtLoopback()
            lb.inject_rx(b'#BIN#%d#|12345#$00000000#X.BIN\r' % len(DATA))
            self.pump_rx(lb)
            with self.assertLogs('PoPT', level='WARNING') as log:
                for i in range(0, len(DATA), 200):
                    lb.inject_rx(DATA[i:i + 200])
                    self.pump_rx(lb, 1)
                self.pump_rx(lb, 6)
        self.assertEqual(os.listdir(self.dl), ['X.BIN.popt-part'])
        self.assertIn('CRC mismatch', '\n'.join(log.output))


class TestFtLogging(unittest.TestCase):
    def ft_sources(self):
        for name in sorted(os.listdir(FT_DIR)):
            if name.endswith('.py'):
                path = os.path.join(FT_DIR, name)
                with open(path, encoding='utf-8') as fh:
                    yield name, ast.parse(fh.read())

    def test_no_print(self):
        found = []
        for name, tree in self.ft_sources():
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'print':
                    found.append(f"{name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_no_error_level(self):
        """ faults of the peer are WARNING (LOG_LEITFADEN rule 1); ax25_ft has no own ERROR case left """
        found = []
        for name, tree in self.ft_sources():
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in ('error', 'exception') \
                        and isinstance(node.value, ast.Name) and node.value.id == 'logger':
                    found.append(f"{name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_log_prefix(self):
        conn = mock.Mock(port_id=1, port_name='DW', ch_index=3, my_call_str='MD2RX', to_call_str='MD1TX\x07')
        ft = ft_mod.FileTransport(protocol='Yapp', connection=conn, direction='RX')
        self.assertEqual(ft.log_prefix(), 'Port 1 (DW) CH 3 MD2RX>MD1TX? FT Yapp RX:')   # no BEL in the log
        self.assertEqual(ft_mod.FileTransport(protocol='Yapp', direction='RX').log_prefix(), 'FT Yapp RX:')


if __name__ == '__main__':
    unittest.main()
