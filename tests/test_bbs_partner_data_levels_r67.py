""" R67 log levels (KOORDINATION go B1-B5): what a partner sends wrong (a broken FB/FA line, '*** error', a damaged
    binary mail ...) is a WARNING, throttled per partner and cause - no ERROR. Invented calls only. """
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from bbs import bbs_fnc
from bbs.bbs_fwd_connection import BBSConnection
from cfg import log_helpers


def conn(call='MD3BBS'):
    c = object.__new__(BBSConnection)
    c._logTag = f'FWD {call}: '
    c._dest_bbs_call = call
    return c


class Base(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60))
        patcher.start()
        self.addCleanup(patcher.stop)

    def levels(self, cm):
        return [r.levelno for r in cm.records]


class TestPartnerWarn(Base):
    def test_warning_throttled_per_partner_and_cause(self):
        a, b = conn('MD3BBS'), conn('MD4BBS')
        with self.assertLogs('BBS', logging.DEBUG) as cm:
            for _ in range(5):
                a._partner_warn('error_line', 'partner sends error: *** x')
            a._partner_warn('header', "Can't parse Header")
            b._partner_warn('error_line', 'partner sends error: *** x')
        self.assertEqual(self.levels(cm), [logging.WARNING] * 3, cm.output)


class TestBadHeader(Base):
    def test_broken_fb_lines_warning_per_cause(self):
        with self.assertLogs('PoPT', logging.DEBUG) as cm:
            for line in ('FB P MD3BBS', 'FB P MD3BBS', 'XX P MD3BBS MD2BBS MD5USR 1_MD3BBS 10',
                         'FB P MD3BBS MD2BBS MD5USR 1_MD3BBS abc'):
                self.assertIsNone(bbs_fnc.parse_forward_header(line))
        self.assertEqual(self.levels(cm), [logging.WARNING] * 3, cm.output)


class TestBinMail(Base):
    def test_damaged_binary_warning(self):
        with self.assertLogs('BBS', logging.WARNING) as cm:
            for data in (b'', b'\x01\x05x', b'\x01\x05x'):
                self.assertEqual(bbs_fnc.decode_bin_mail(data), {})
        self.assertTrue(cm.records)
        self.assertFalse([r for r in cm.records if r.levelno >= logging.ERROR], cm.output)


class TestConnectionPaths(Base):
    def test_w0rli_error_answer(self):
        c = conn()
        c._w_bid = 'A1_MD3BBS'
        c._get_fwd_id = mock.Mock(return_value=1)
        c._w_error_end = mock.Mock()
        lines = iter(['*** something wrong'])
        c._w_next_line = lambda: next(lines, None)
        with self.assertLogs('BBS', logging.WARNING) as cm:
            c._w_wait_answer()
        c._w_error_end.assert_called_once()
        self.assertEqual(self.levels(cm), [logging.WARNING], cm.output)

    def test_fbb_error_line_wait_fq(self):
        c = conn()
        c._rx_buff = b'*** something wrong\r'
        c._get_lines_fm_rx_buff = lambda key, **kw: key == '**'
        c.end_conn = mock.Mock()
        with self.assertLogs('BBS', logging.WARNING) as cm:
            c._wait_fq()
        c.end_conn.assert_called_once()
        self.assertEqual(self.levels(cm), [logging.WARNING], cm.output)

    def test_no_error_calls_left_for_partner_data(self):
        """ the source: the partner-data lines go through _partner_warn, not BBS_LOG.error """
        import inspect
        from bbs import bbs_fwd_connection as m
        src = inspect.getsource(m)
        for text in ('is sending Error', 'partner sends error', 'no text for', "Can't parse Header",
                     'No BID-MID found', 'Two BIDs found', 'resume at an offset', 'is no BBS'):
            with self.subTest(text=text):
                lines = [line for line in src.splitlines() if text in line]
                self.assertTrue(lines, text)
                self.assertFalse([line for line in lines if '.error(' in line], lines)


if __name__ == '__main__':
    unittest.main()
