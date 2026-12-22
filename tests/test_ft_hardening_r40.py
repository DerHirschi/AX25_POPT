""" DEV-Security hardening review R40, file transfer part: SOLL-1 LZMA memory limit, SOLL-2 refused transfers
    and unexpected DIDADIT blocks logged once a minute per peer, SOLL-3 parallel transfers share the free space """
import cli  # noqa: F401  (import order: avoids circular imports)

import logging
import os
import shutil
import tempfile
import unittest
from unittest import mock

import ax25.ax25_ft.ft_compress as ftc
import ax25.ax25_ft.ft_rx_guard as guard
from ax25.ax25_ft.ax25FileTransfer import DefaultMODE
from ax25.ax25_ft.ft_rx_guard import RxFile
from cfg import log_helpers
from cfg.ft_cfg import normalize_ft_cfg

try:
    import lzma
except ImportError:         # Python built without lzma: SOLL-1 does not apply
    lzma = None


@unittest.skipIf(lzma is None or 'LZMA' not in ftc.TYPES, 'no lzma')
class TestLzmaMemlimit(unittest.TestCase):

    def test_default_is_64_mib(self):
        self.assertEqual(ftc.LZMA_MEMLIMIT, 64 << 20)

    def test_stream_over_the_limit_is_refused(self):
        data = b'PoPT ' * 2000
        packed = lzma.compress(data, format=lzma.FORMAT_XZ, preset=6)      # 8 MiB dictionary
        with mock.patch.object(ftc, 'LZMA_MEMLIMIT', 1 << 20):
            unpack = ftc.unpacker('LZMA', len(data))
            with self.assertRaises(ftc.CompressError):
                unpack.feed(packed)
                unpack.end()
        unpack = ftc.unpacker('LZMA', len(data))                           # 64 MiB: fine
        self.assertEqual(b''.join(unpack.feed(packed)) + unpack.end(), data)


class _Stub:
    """ just what DefaultMODE._log_refused needs """
    filename = 'x.bin'

    def __init__(self, peer):
        self.ft_root = mock.Mock(log_prefix=lambda: '[MD1XXX]')
        self._peer = peer

    def peer_call(self):
        return self._peer

    def _name(self):
        return "'x.bin'"


class TestRefusedLogThrottled(unittest.TestCase):

    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.addCleanup(log_helpers._THROTTLE.reset)

    def _warnings(self, calls):
        from cfg.logger_config import logger
        with self.assertLogs(logger, level=logging.WARNING) as cm:
            logger.warning('start')                 # assertLogs needs one line in any case
            for peer, reason in calls:
                DefaultMODE._log_refused(_Stub(peer), 100, reason)
        return [r for r in cm.output if 'refused' in r]

    def test_one_line_per_peer_and_minute(self):
        got = self._warnings([('MD2XXX', 'file too large')] * 50)
        self.assertEqual(len(got), 1)

    def test_other_peers_still_logged(self):
        got = self._warnings([('MD2XXX', 'file too large'), ('MD3XXX', 'file too large'),
                              ('MD2XXX', guard.REASON_DENIED)])
        self.assertEqual(len(got), 3)


class TestSharedFreeSpace(unittest.TestCase):

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_r40_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.cfg = normalize_ft_cfg(dict(rx_dir=self.dl, rx_policy='always', rx_min_free_mb=0, rx_max_size_kb=0))
        self.addCleanup(shutil.rmtree, self.base, True)
        floor = guard.MIN_FREE_FLOOR_MB * 1024 * 1024
        self.mb = 1024 * 1024
        patch = mock.patch.object(guard.shutil, 'disk_usage', return_value=mock.Mock(free=floor + 15 * self.mb))
        patch.start()
        self.addCleanup(patch.stop)

    def test_second_transfer_sees_the_first(self):
        a = RxFile(self.cfg, 'a.bin', 10 * self.mb)
        self.assertEqual(a.open(), '')
        self.addCleanup(a.close)
        b = RxFile(self.cfg, 'b.bin', 10 * self.mb)
        self.assertEqual(b.open(), guard.REASON_SPACE)          # alone each would fit, together not
        small = RxFile(self.cfg, 'c.bin', 4 * self.mb)
        self.assertEqual(small.open(), '')
        small.close()
        a.close()
        self.assertEqual(b.open(), '')                          # the first one is gone
        b.close()

    def test_received_bytes_free_the_reservation(self):
        a = RxFile(self.cfg, 'a.bin', 10 * self.mb)
        self.assertEqual(a.open(), '')
        self.addCleanup(a.close)
        self.assertEqual(guard._reserved(self.dl), 10 * self.mb)
        a.received = 6 * self.mb                                # (written; disk_usage is mocked)
        self.assertEqual(guard._reserved(self.dl), 4 * self.mb)
        self.assertEqual(guard._reserved(self.dl, me=a), 0)
        a.close()
        self.assertEqual(guard._reserved(self.dl), 0)


if __name__ == '__main__':
    unittest.main()
