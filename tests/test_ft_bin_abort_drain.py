"""
FT bug hunt r42 (KOORDINATION>FILETRANSFER-25): FBB as #BIN# sender (BGET) ignores our '#ABORT#' and sends the rest
of the file anyway (live 2026-12-22, FBB 7.0.15); it showed up as binary data in the QSO window. After OUR abort of
a #BIN# reception PoPT now discards at most the announced rest, until 'BIN-TX OK' or bin_abort_drain_s without
data, with one note in the QSO; no header detection meanwhile. Replay of the FBB sequence.
"""
import unittest
from unittest import mock

import ax25.ax25_ft.ax25FileTransfer as ft_mod
from cfg.popt_config import POPT_CFG
from test_ft_bin import DATA, _Base
from ft_loopback import FtLoopback, ft_env

FILE = DATA * 4                     # 8192 bytes
FBB_END = b'BIN-TX OK #36725  \r\r(1) [406/0kb] C:\\>'


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Drain(_Base):
    def setUp(self):
        super().setUp()
        self.clock = _Clock()
        self.notes = []
        for patch in (mock.patch.object(ft_mod, '_now', self.clock),
                      mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda *a: 1)):
            patch.start()
            self.addCleanup(patch.stop)

    def link(self):
        lb = FtLoopback()
        lb.rx.send_sys_Msg_to_gui = self.notes.append      # the QSO line of ax25Connection
        return lb

    def pump(self, lb, n=4):
        out = b''
        for _ in range(n):
            lb.rx._ft_cron()
            out += bytes(lb.rx.tx_wire)
            lb.rx.tx_wire = bytearray()
        return out

    def start(self, lb, header: bytes, got: int, drain=True):
        """ the FBB sequence up to our abort: header, `got` bytes of the file, then the operator aborts """
        lb.inject_rx(b'Ready to send F.BIN with AUTOBIN protocol.\r' + header)
        self.assertIn(b'#OK#', self.pump(lb))
        for i in range(0, got, 250):
            lb.inject_rx(FILE[i:min(got, i + 250)])
            self.pump(lb, 1)
        lb.rx.ft_obj.request_abort()
        self.assertIn(b'#ABORT#', self.pump(lb))
        if drain:
            self.assertIsNotNone(lb.rx.ft_obj)

    def send_rest(self, lb, got: int, size=250):
        for i in range(got, len(FILE), size):
            lb.inject_rx(FILE[i:i + size])
            self.pump(lb, 1)
            self.clock.t += 0.5


class TestFbbIgnoresAbort(_Drain):
    def test_rest_discarded_closing_line_stays(self):
        with ft_env(self.dl):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000)
            self.send_rest(lb, 3000)
            lb.inject_rx(FBB_END)
            self.pump(lb)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, FBB_END)                    # no byte of the file in the QSO
        self.assertEqual(self.notes, ['*** FT: rest of the aborted file discarded (5192 bytes)'])

    def test_text_after_the_rest_in_the_same_frame_is_qso(self):
        with ft_env(self.dl):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000)
            lb.inject_rx(FILE[3000:] + b'hello\r')
            self.pump(lb)
            lb.inject_rx(b'more\r')
            self.pump(lb)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'hello\rmore\r')
        self.assertEqual(self.notes, ['*** FT: rest of the aborted file discarded (5192 bytes)'])

    def test_no_header_detection_in_the_rest(self):
        rest = bytearray(FILE[3000:])
        rest[100:111] = b'\r#BIN#999\r\r'               # a header-like line inside the discarded rest
        rest[2000:2002] = b'\x05\x01'
        with ft_env(self.dl):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000)
            for i in range(0, len(rest), 111):
                lb.inject_rx(bytes(rest[i:i + 111]))
                out = self.pump(lb, 1)
                self.assertNotIn(b'#OK#', out)
            self.pump(lb)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'')

    def test_autobin_with_name_and_crc(self):
        with ft_env(self.dl):
            lb = self.link()
            self.start(lb, b'#BIN#%d#|1234#F.BIN\r' % len(FILE), 1000)
            self.send_rest(lb, 1000)
            self.pump(lb)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(lb.rx.qso_rx, b'')
        self.assertEqual(self.notes, ['*** FT: rest of the aborted file discarded (7192 bytes)'])


class TestSenderStops(_Drain):
    def test_quiet_time_ends_it_then_text_is_qso(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000)
            self.clock.t += 14
            self.pump(lb)
            self.assertIsNotNone(lb.rx.ft_obj)              # still waiting for a rest
            self.clock.t += 2
            self.pump(lb)
            self.assertIsNone(lb.rx.ft_obj)
            lb.inject_rx(b'sorry, stopped\r')
            self.pump(lb)
        self.assertEqual(lb.rx.qso_rx, b'sorry, stopped\r')
        self.assertEqual(self.notes, [])                    # nothing discarded, no note

    def test_quiet_time_counts_from_the_last_frame(self):
        with ft_env(self.dl, bin_abort_drain_s=15):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000)
            lb.inject_rx(FILE[3000:4000])
            self.pump(lb)
            self.clock.t += 10
            lb.inject_rx(FILE[4000:5000])
            self.pump(lb)
            self.clock.t += 10
            self.pump(lb)
            self.assertIsNotNone(lb.rx.ft_obj)
            self.clock.t += 6
            self.pump(lb)
        self.assertIsNone(lb.rx.ft_obj)
        self.assertEqual(self.notes, ['*** FT: rest of the aborted file discarded (2000 bytes)'])

    def test_timeout_abort_no_discard(self):
        with ft_env(self.dl, activity_timeout_s=600):
            lb = self.link()
            lb.inject_rx(b'#BIN#%d\r' % len(FILE))
            self.pump(lb)
            lb.inject_rx(FILE[:1000])
            self.pump(lb)
            self.clock.t += 601
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIn(b'#ABORT#', self.pump(lb, 6))
            self.assertIsNone(lb.rx.ft_obj)                 # ended at once, the peer was silent
            lb.inject_rx(b'back again\r')
            self.pump(lb)
        self.assertEqual(lb.rx.qso_rx, b'back again\r')
        self.assertEqual(self.notes, [])

    def test_peer_abort_no_discard(self):
        with ft_env(self.dl):
            lb = self.link()
            lb.inject_rx(b'#BIN#%d\r' % len(FILE))
            self.pump(lb)
            lb.inject_rx(FILE[:1000])
            self.pump(lb)
            lb.inject_rx(b'\r#ABORT#\r')
            self.pump(lb)
            self.assertIsNone(lb.rx.ft_obj)
            lb.inject_rx(b'text\r')
            self.pump(lb)
        self.assertEqual(lb.rx.qso_rx, b'text\r')
        self.assertEqual(self.notes, [])

    def test_off_keeps_the_old_behaviour(self):
        with ft_env(self.dl, bin_abort_drain_s=0):
            lb = self.link()
            self.start(lb, b'#BIN#%d\r' % len(FILE), 3000, drain=False)
            self.pump(lb)
            self.assertIsNone(lb.rx.ft_obj)
            lb.inject_rx(FILE[3000:3100])
            self.pump(lb)
        self.assertEqual(lb.rx.qso_rx, FILE[3000:3100])
        self.assertEqual(self.notes, [])


class TestConfig(unittest.TestCase):
    def test_default_and_range(self):
        from cfg.ft_cfg import normalize_ft_cfg
        self.assertEqual(normalize_ft_cfg({})['bin_abort_drain_s'], 15)
        self.assertEqual(normalize_ft_cfg({'bin_abort_drain_s': 0})['bin_abort_drain_s'], 0)
        self.assertEqual(normalize_ft_cfg({'bin_abort_drain_s': 300})['bin_abort_drain_s'], 300)
        self.assertEqual(normalize_ft_cfg({'bin_abort_drain_s': 9999})['bin_abort_drain_s'], 15)    # as all keys
        self.assertEqual(normalize_ft_cfg({'bin_abort_drain_s': 'x'})['bin_abort_drain_s'], 15)


if __name__ == '__main__':
    unittest.main()
