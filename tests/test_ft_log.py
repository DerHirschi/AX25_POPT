"""
FT protocol log (D14, ax25/ax25_ft/ft_log.py): trace lines of a transfer when log_cfg['ft_log'] is on,
nothing (not even formatting) when it is off. Temp folders only; the switch is patched.
"""
import logging
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft import ft_log
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback as FtLoopback   # waits for the DIDADIT MD5/gzip worker
from cfg.logger_config import setup_logging

setup_logging('test')       # CONFIG-86: the FT log level and file handler (nothing when tests/__init__ did it)

DATA = bytes(range(256)) * 4


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class TestFtLog(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_log_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)
        self.cap = _Capture()
        p = mock.patch.object(ft_log.FT_LOG, 'handlers', [self.cap])   # no ft<date>.log of the copy
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def transfer(self, proto, on=True):
        with mock.patch.object(ft_log, 'enabled', lambda: on), ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            lb.start_tx(self.src, proto)
            self.assertTrue(lb.run(), proto)
        return self.cap.lines

    def test_off_writes_nothing(self):
        with mock.patch.object(ft_log, 'fmt_hex', side_effect=AssertionError('formatted')):
            self.assertEqual(self.transfer('AutoBin', on=False), [])

    def test_trace_of_all_protocols(self):
        for proto, head in (('AutoBin', '#BIN#'), ('Yapp', '05 01'), ('DIDADIT', '#DIDADIT#')):
            self.cap.lines = []
            lines = self.transfer(proto)
            starts = [ln for ln in lines if ' START ' in ln]
            ends = [ln for ln in lines if ' END ' in ln]
            self.assertEqual(len(starts), 2, proto)            # sender and receiver
            self.assertEqual(len(ends), 2, proto)
            self.assertTrue(all('DONE' in ln for ln in ends), (proto, ends))
            self.assertTrue(any(' RX ' in ln for ln in lines), proto)
            self.assertTrue(any(' TX ' in ln for ln in lines), proto)
            self.assertTrue(any(head in ln for ln in lines), (proto, head))
            for name in os.listdir(self.dl):
                os.remove(os.path.join(self.dl, name))

    def test_abort_is_traced(self):
        with mock.patch.object(ft_log, 'enabled', lambda: True), ft_env(self.dl):
            lb = FtLoopback(pac_len=64)
            ft = lb.start_tx(self.src, 'Yapp')
            for _ in range(4):
                lb.step()
            ft.ft_abort()
            lb.run()
        self.assertTrue(any(' END ABORT' in ln for ln in self.cap.lines), self.cap.lines)

    def test_fmt_hex(self):
        self.assertEqual(ft_log.fmt_hex(b'#BIN#\r'), '23 42 49 4e 23 0d |#BIN#.|')
        self.assertEqual(ft_log.fmt_hex(bytes(100), 4), '00 00 00 00 …(+96) |....|')

    def test_enabled_reads_log_cfg(self):
        from cfg.popt_config import POPT_CFG
        ft_log.reset_switch_cache()
        with mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: {'ft_log': True}):
            self.assertTrue(ft_log.enabled())
        ft_log.reset_switch_cache()
        with mock.patch.object(POPT_CFG, 'get_logging_cfg', lambda: {}):
            self.assertFalse(ft_log.enabled())
        # cached for SWITCH_CACHE_S: no config read per frame
        with mock.patch.object(POPT_CFG, 'get_logging_cfg', side_effect=AssertionError('read again')):
            self.assertFalse(ft_log.enabled())
        ft_log.reset_switch_cache()

    def test_not_in_main_log(self):
        from cfg import logger_config as lc
        rec = logging.LogRecord('FileTransfer', logging.INFO, __file__, 1, 'x', None, None)
        self.assertFalse(lc._MainLogFilter().filter(rec))


if __name__ == '__main__':
    unittest.main()
