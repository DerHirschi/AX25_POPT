"""
Characterization of the file transfer core (DEV-FileTransfer S0 / F0.2, F0.3).
Since S1 the loopback receives with policy 'always' (tests/ft_loopback.py ft_env).

Runs two FT endpoints in a loopback (tests/ft_loopback.py): no Tk, no port, no
ft_downloads/ of the working directory. Known faults of the current code are
marked expectedFailure with their number from berichte/BERICHT_FT_ANALYSE.md;
a fix removes the marker.
"""
import os
import shutil
import tempfile
import unittest

from fnc.crc_fnc import get_crc
from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup, is_autobin, check_autobin
from ft_loopback import FtLoopback, ft_env, tree_files, yapp_raw_send, autobin_raw_send

DATA = bytes(range(256)) * 5 + b'end'


class _FtBase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_test_')
        self.dl = os.path.join(self.base, 'a', 'b', 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src')
        os.makedirs(self.src)
        self.env = ft_env(self.dl)
        self.env.__enter__()

    def tearDown(self):
        self.env.__exit__(None, None, None)
        shutil.rmtree(self.base, ignore_errors=True)

    def src_file(self, name='test file.bin', data=DATA):
        path = os.path.join(self.src, name)
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def written(self):
        """ files written below the temp root, outside src/ """
        return [f for f in tree_files(self.base) if not f.startswith('src' + os.sep)]

    def read_dl(self, name):
        with open(os.path.join(self.dl, name), 'rb') as f:
            return f.read()


class TestFtCrc(unittest.TestCase):
    """ F0.3: AutoBIN/YAPP CRC is the DC4OX table CRC (not XMODEM) """

    def test_check_value(self):
        self.assertEqual(get_crc(b'123456789'), 0xBEEF)

    def test_empty(self):
        self.assertEqual(get_crc(b''), 0)


class TestFtHeaderDetection(unittest.TestCase):
    def test_autobin_5_fields(self):
        ft = is_autobin(b'#BIN#10#|23412#$1234567#BIN.EXE')
        self.assertEqual(ft.param_protocol, 'AutoBin')
        self.assertEqual(ft.raw_data_len, 10)
        self.assertEqual(ft.raw_data_crc, 23412)

    def test_autobin_2_fields_is_bin(self):
        ft = is_autobin(b'#BIN#10')
        self.assertEqual(ft.param_protocol, 'Bin')
        self.assertEqual(ft.raw_data_len, 10)

    def test_no_header(self):
        self.assertFalse(ft_rx_header_lookup(b'hello #BIN# world\r', b''))
        self.assertFalse(is_autobin(b'#BIN#abc'))
        self.assertFalse(check_autobin(b'#BIN#12#crc#$0#x'))

    def test_yapp_si(self):
        ft = ft_rx_header_lookup(b'\x05\x01', b'')
        self.assertEqual(ft.param_protocol, 'Yapp')
        self.assertEqual(ft.dir, 'RX')


class TestFtLoopbackPoPT(_FtBase):
    """ PoPT -> PoPT, current behaviour """

    def _roundtrip(self, proto, name='test file.bin', pac_len=64):
        lb = FtLoopback(pac_len=pac_len)
        lb.start_tx(self.src_file(name), proto)
        self.assertTrue(lb.run(), 'transfer did not finish')
        return lb

    def test_autobin(self):
        lb = self._roundtrip('AutoBin')
        # sender upper-cases the name and replaces blanks
        self.assertEqual(self.written(), [os.path.join('a', 'b', 'dl', 'TEST_FILE.BIN')])
        self.assertEqual(self.read_dl('TEST_FILE.BIN'), DATA)
        # the success line of the sender ends up in the QSO window of the receiver
        self.assertIn(b'BIN-TX OK #%d' % get_crc(DATA), lb.rx.qso_rx)

    def test_yapp(self):
        self._roundtrip('Yapp')
        self.assertEqual(self.read_dl('test_file.bin'), DATA)

    def test_yappc(self):
        self._roundtrip('YappC')
        self.assertEqual(self.read_dl('test_file.bin'), DATA)

    @unittest.expectedFailure
    def test_bin_header_and_data_in_one_frame(self):
        """ R2/F1.5: follow bytes in the header frame are not handed to the receiver """
        self._roundtrip('Bin')
        self.assertEqual(self.read_dl('TEST_FILE.BIN'), DATA)


class TestFtRxForeign(_FtBase):
    """ a foreign station sends; PoPT receives (no FT object on the sender side) """

    def test_yapp_plain_name(self):
        ans = yapp_raw_send(FtLoopback(), b'plain.txt', DATA)
        self.assertTrue(ans.startswith(b'\x06\x01'))        # RR on SI
        self.assertIn(b'\x06\x02', ans)                     # RF on HD
        self.assertEqual(self.read_dl('plain.txt'), DATA)

    def test_autobin_plain_name(self):
        ans = autobin_raw_send(FtLoopback(), b'PLAIN.TXT', DATA, crc=get_crc(DATA))
        self.assertIn(b'#OK#', ans)
        self.assertEqual(self.read_dl('PLAIN.TXT'), DATA)

    def test_existing_file_is_not_overwritten(self):
        with open(os.path.join(self.dl, 'plain.txt'), 'wb') as f:
            f.write(b'old')
        yapp_raw_send(FtLoopback(), b'plain.txt', DATA)
        self.assertEqual(self.read_dl('plain.txt'), b'old')

    # -- R1: path traversal / unsafe names (were open until S1, details in test_ft_rx_security)
    def test_yapp_dotdot_slash_stays_in_dir(self):
        """ before S1: written to a/evil.txt, outside the download directory """
        yapp_raw_send(FtLoopback(), b'../../evil.txt', DATA)
        self.assertEqual([os.path.dirname(f) for f in self.written()],
                         [os.path.join('a', 'b', 'dl')] * len(self.written()))
        self.assertFalse(os.path.exists(os.path.join(self.base, 'evil.txt')))
        self.assertEqual(len(self.written()), 1)

    def test_yapp_dotdot_name_received_under_safe_name(self):
        """ before S1: 'dl/..' exists -> transfer aborted (CA) """
        yapp_raw_send(FtLoopback(), b'..', DATA)
        self.assertEqual(len(self.written()), 1)

    def test_yapp_empty_name_received_under_safe_name(self):
        """ before S1: IndexError in Yapp.dec_HD (port thread) """
        yapp_raw_send(FtLoopback(), b'', DATA)
        self.assertEqual(len(self.written()), 1)

    def test_autobin_backslash_name_has_no_separator(self):
        """ '..\\x' is a plain name on Linux but a way out on Windows (stored as is before S1) """
        autobin_raw_send(FtLoopback(), b'..\\..\\EVIL.TXT', DATA)
        names = os.listdir(self.dl)
        self.assertEqual(len(names), 1)
        self.assertNotIn('\\', names[0])
        self.assertFalse(names[0].startswith('.'))

    # -- R-S3: no size limit before S1 (default now 1024 KiB)
    def test_yapp_announced_size_over_limit_rejected(self):
        ans = yapp_raw_send(FtLoopback(), b'big.bin', DATA, size=500 * 1024 * 1024)
        self.assertNotIn(b'\x06\x02', ans)      # no RF
        self.assertEqual(self.written(), [])


if __name__ == '__main__':
    unittest.main()
