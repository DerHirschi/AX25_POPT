"""
DEV-FileTransfer F1.4: receiving does not keep the file in RAM (counter + block-wise CRC),
sending consumes a bytearray (no O(n^2) copies).
"""
import os
import shutil
import tempfile
import unittest

from fnc.crc_fnc import get_crc
from ax25.ax25_ft.ax25FileTransfer import FileTransport
from ft_loopback import FtLoopback, ft_env, autobin_raw_send

DATA = os.urandom(70000)


class TestCrcBlockwise(unittest.TestCase):
    def test_blockwise_equals_whole(self):
        crc = 0
        for i in range(0, len(DATA), 1000):
            crc = get_crc(DATA[i:i + 1000], crc)
        self.assertEqual(crc, get_crc(DATA))
        self.assertEqual(get_crc(b'6789', get_crc(b'12345')), 0xBEEF)


class TestStreaming(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_str_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_rx_keeps_no_file_in_ram(self):
        seen = []
        orig = FileTransport.ft_end

        def spy(ft):
            if ft.dir == 'RX':
                seen.append((ft.raw_data, ft.rx_count, ft.rx_crc))
            return orig(ft)

        FileTransport.ft_end = spy
        try:
            with ft_env(self.dl):
                autobin_raw_send(FtLoopback(), b'BIG.BIN', DATA, crc=get_crc(DATA))
        finally:
            FileTransport.ft_end = orig
        self.assertEqual(seen, [(b'', len(DATA), get_crc(DATA))])
        with open(os.path.join(self.dl, 'BIG.BIN'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_tx_buffer_is_consumed(self):
        src = os.path.join(self.base, 'src.bin')
        with open(src, 'wb') as fh:
            fh.write(DATA)
        for proto, name in (('AutoBin', 'SRC.BIN'), ('Yapp', 'src.bin')):
            with ft_env(self.dl):
                lb = FtLoopback(pac_len=200)
                ft = lb.start_tx(src, proto)
                self.assertIsInstance(ft.ft_tx_buf, bytearray)
                self.assertTrue(lb.run(max_steps=20000), proto)
            self.assertEqual(len(ft.ft_tx_buf), 0, proto)
            with open(os.path.join(self.dl, name), 'rb') as fh:
                self.assertEqual(fh.read(), DATA, proto)


if __name__ == '__main__':
    unittest.main()
