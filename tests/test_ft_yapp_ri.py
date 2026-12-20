"""
YAPP RI (receive init, 'YAPP server', DEV-FileTransfer S5 / F3.5): the peer sends 05 02 len filespec, PoPT
answers with the file of the area as YAPP TX (SI ...) or with NR. Over the FT loopback: MD2RX is the
server (file area), MD1TX asks. Call signs MD<n>xxx, temp dirs only.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup, is_yapp_RI
from ax25.ax25_ft.share_area import ShareArea
from cli.cli_commands import cli_cmd_share as cs
from ft_loopback import FtLoopback, ft_env
from test_ft_share import write

DATA = bytes(range(256)) * 12


def ri(spec: bytes) -> bytes:
    return b'\x05\x02' + bytes([len(spec)]) + spec


class _Cli:
    def __init__(self, cmds=('FS',)):
        self.cmds = list(cmds)

    def get_allowed_cmds(self):
        return self.cmds


class TestYappRi(unittest.TestCase):
    def setUp(self):
        cs._gets.clear()
        self.base = tempfile.mkdtemp(prefix='ft_ri_')
        self.root = os.path.join(self.base, 'ft_share')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        write(os.path.join(self.root, 'maps', 'jo40.bin'), DATA)
        write(os.path.join(self.root, 'readme.txt'), b'hello area')
        write(os.path.join(self.base, 'secret.txt'), b'SECRET')
        self.area = ShareArea(self.root)
        patch = mock.patch.object(cs, 'ShareArea', lambda *a, **k: self.area)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def ask(self, spec: bytes, cli=None, **cfg):
        raw = dict(share_enabled=True, share_yapp_ri=True)
        raw.update(cfg)
        with ft_env(self.dl, **raw):
            lb = FtLoopback(pac_len=128)
            lb.rx.cli = cli if cli is not None else _Cli()
            lb.tx.send_data(ri(spec))
            for _ in range(50):
                if lb.run(max_steps=2000):
                    return lb
                job = lb.rx.ft_obj or (lb.rx.ft_queue[0] if lb.rx.ft_queue else None)
                if job is not None:
                    job.wait_loaded(5)          # the TX file loads in a worker thread
            self.fail('loopback did not settle')

    def got(self, name):
        path = os.path.join(self.dl, name)
        if not os.path.exists(path):
            return None
        with open(path, 'rb') as fh:
            return fh.read()

    def test_fetch_file(self):
        lb = self.ask(b'maps/jo40.bin')
        self.assertEqual(self.got('jo40.bin'), DATA)
        self.assertEqual(lb.rx.qso_rx, b'')            # the RI never reaches the QSO/CLI

    def test_dos_path_and_case(self):
        self.ask(b'C:\\MAPS\\JO40.BIN')
        self.assertEqual(self.got('jo40.bin'), DATA)

    def refused(self, spec, reason, **kw):
        lb = self.ask(spec, **kw)
        self.assertFalse([n for n in os.listdir(self.dl) if n != '.popt_ft'], spec)
        # the peer got NR with the reason (as QSO text: it has no YAPP transfer running)
        self.assertIn(reason.encode(), lb.tx.qso_rx, spec)
        self.assertTrue(lb.tx.qso_rx.startswith(b'\x15'), lb.tx.qso_rx)
        return lb

    def test_escapes_refused(self):
        for spec in (b'../secret.txt', b'maps/../../secret.txt', b'/../secret.txt', b'..\\secret.txt',
                     b'maps/./jo40.bin', b'nope.txt', b'maps'):
            self.refused(spec, 'No such file')

    def test_wildcards_refused(self):
        self.refused(b'maps/*.bin', 'Wildcards')

    def test_without_fs_right(self):
        self.refused(b'readme.txt', 'Not allowed', cli=_Cli(cmds=('MH',)))

    def test_without_cli(self):
        lb = self.refused(b'readme.txt', 'Not allowed', cli=object())
        self.assertIsNone(lb.rx.ft_obj)

    def test_size_and_rate_limit(self):
        self.refused(b'maps/jo40.bin', 'too large', share_max_file_kb=1)
        cs._gets.clear()
        self.ask(b'readme.txt', share_gets_per_hour=1)
        os.remove(os.path.join(self.dl, 'readme.txt'))
        self.refused(b'readme.txt', 'Limit', share_gets_per_hour=1)

    def test_off_stays_text(self):
        for cfg in (dict(share_yapp_ri=False), dict(share_enabled=False)):
            with ft_env(self.dl, **cfg):
                self.assertFalse(ft_rx_header_lookup(ri(b'readme.txt'), b''))
            lb = self.ask(b'readme.txt', **cfg)
            self.assertEqual(lb.rx.qso_rx, ri(b'readme.txt'))
            self.assertEqual(lb.tx.qso_rx, b'')

    def test_detection_strict(self):
        with ft_env(self.dl, share_enabled=True, share_yapp_ri=True):
            self.assertTrue(is_yapp_RI(ri(b'a.txt')))
            self.assertFalse(is_yapp_RI(ri(b'a.txt') + b'x'))             # not a packet of its own
            self.assertFalse(is_yapp_RI(ri(b'a.txt')[:-1]))
            self.assertFalse(is_yapp_RI(b'\x05\x02\x00'))
            self.assertFalse(is_yapp_RI(ri(b'a\rb')))                     # control characters
            self.assertFalse(is_yapp_RI(b'x' + ri(b'a.txt')))


if __name__ == '__main__':
    unittest.main()
