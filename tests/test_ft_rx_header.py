"""
Header detection of incoming transfers (DEV-FileTransfer F1.5): header lines across frame
borders, bytes after the header in the same frame, no re-detection of an old header.
Calls are invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup
from fnc.crc_fnc import get_crc
from ft_loopback import FtLoopback, ft_env

DATA = bytes(range(256)) * 2


class TestHeaderLookup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ft_hdr_')
        self.env = ft_env(self.tmp)
        self.env.__enter__()

    def tearDown(self):
        self.env.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_follow_bytes_in_header_frame(self):
        ft = ft_rx_header_lookup(b'#BIN#5#|0#$0#X\rABCDE', b'')
        self.assertEqual(ft.rx_header, b'#BIN#5#|0#$0#X')
        self.assertEqual(ft.rx_start, b'ABCDE')
        ft.ft_rx(b'#BIN#5#|0#$0#X\rABCDE')
        self.assertEqual(ft.ft_rx_buf, b'ABCDE')
        ft.ft_rx(b'FG')
        self.assertEqual(ft.ft_rx_buf, b'ABCDEFG')

    def test_text_before_header_is_not_file_data(self):
        ft = ft_rx_header_lookup(b'hello\r#BIN#3\rabc', b'')
        self.assertEqual(ft.raw_data_len, 3)
        self.assertEqual(ft.rx_start, b'abc')

    def test_header_without_cr_is_not_complete(self):
        """ '#BIN#12' of '#BIN#123' must not start a transfer of 12 bytes """
        self.assertFalse(ft_rx_header_lookup(b'#BIN#12', b''))
        ft = ft_rx_header_lookup(b'3\rxyz', b'#BIN#12')
        self.assertEqual(ft.raw_data_len, 123)
        self.assertEqual(ft.rx_start, b'xyz')

    def test_header_cr_at_frame_start(self):
        ft = ft_rx_header_lookup(b'\rDATA', b'#BIN#4')
        self.assertEqual(ft.raw_data_len, 4)
        self.assertEqual(ft.rx_start, b'DATA')

    def test_old_header_in_last_frame_not_detected_again(self):
        self.assertFalse(ft_rx_header_lookup(b'more text\r', b'#BIN#4\rDATA\r'))
        self.assertFalse(ft_rx_header_lookup(b'more', b'\x05\x01'))

    def test_yapp_si_starts_at_si(self):
        ft = ft_rx_header_lookup(b'\x05\x01', b'')
        self.assertEqual(ft.param_protocol, 'Yapp')
        self.assertEqual(ft.rx_start, b'\x05\x01')


class TestForeignSenderFrames(unittest.TestCase):
    """ foreign AutoBIN sender, header and data cut in different ways """

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_hdr_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def _send(self, stream: bytes, cut: int):
        with ft_env(self.dl):
            lb = FtLoopback()
            for i in range(0, len(stream), cut):
                lb.inject_rx(stream[i:i + cut])
                for _ in range(3):
                    lb.rx._ft_cron()
            for _ in range(10):
                lb.rx._ft_cron()
                lb.rx.tx_wire = bytearray()
        return lb

    def test_cuts(self):
        """
        The header may span two frames (ax25Connection hands over only the previous frame,
        rx_buf_last_data); a 34-byte header therefore needs frames of at least 17 bytes.
        """
        header = b'#BIN#%d#|%d#$00000000#CUT.BIN\r' % (len(DATA), get_crc(DATA))
        for cut in (17, 20, 30, 31, 32, 33, 34, 35, 64, 100, 1000):
            lb = self._send(header + DATA + b'\rafter\r', cut)
            path = os.path.join(self.dl, 'CUT.BIN')
            with open(path, 'rb') as fh:
                self.assertEqual(fh.read(), DATA, cut)
            os.remove(path)
            self.assertIsNone(lb.rx.ft_obj, cut)
            self.assertEqual(lb.rx.qso_rx[-7:], b'\rafter\r', cut)


if __name__ == '__main__':
    unittest.main()
