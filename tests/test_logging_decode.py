import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest

from ax25.ax25Error import AX25DecodingERROR
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from cfg import log_helpers
from log_capture import LogCapture


def _good_frame() -> bytes:
    frame = AX25Frame({'from_call_str': 'MD1ABC', 'to_call_str': 'MD2XYZ'})
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = b'hello'
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def _decode(raw):
    frame = AX25Frame()
    with LogCapture() as cap:
        with _Raises() as ctx:
            frame.decode_ax25frame(raw)
    return ctx.exception, cap


class _Raises:
    def __enter__(self):
        self.exception = None
        return self

    def __exit__(self, typ, val, tb):
        if typ is AX25DecodingERROR:
            self.exception = val
            return True
        return False


class TestDecoderReasons(unittest.TestCase):
    def assertDecodeFails(self, raw, reason_part):
        ex, cap = _decode(raw)
        self.assertIsNotNone(ex, 'no AX25DecodingERROR')
        self.assertIn(reason_part, str(ex))
        self.assertEqual(cap.messages(logging.WARNING) + cap.messages(logging.ERROR), [],
                         'decoder must not log WARNING/ERROR itself')
        return ex

    def test_good_frame_decodes(self):
        frame = AX25Frame()
        frame.decode_ax25frame(_good_frame())
        self.assertEqual(frame.from_call.call_str, 'MD1ABC')

    def test_no_data(self):
        self.assertDecodeFails(b'', 'no data')

    def test_too_short(self):
        self.assertDecodeFails(_good_frame()[:9], 'too short')

    def test_truncated_via(self):
        raw = bytearray(_good_frame()[:14])
        raw[13] &= 0xFE             # from call without stop bit: a via call must follow
        raw += b'\x00'
        ex = self.assertDecodeFails(bytes(raw), 'truncated')
        self.assertTrue(ex.reason)

    def test_unknown_u_control_byte(self):
        raw = bytearray(_good_frame())
        raw[14] = 0xFF
        self.assertDecodeFails(bytes(raw), 'control')


class _PortStub(AX25Port):
    def __init__(self):     # no device, only what _process_rx_buf needs before decoding
        self.port_id = 3
        self.portname = 'TST'
        self.tnc_channel = 0

    def _set_TXD(self):
        pass

    def _set_digi_TXD(self):
        pass


class TestPortDecodeError(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()

    def tearDown(self):
        log_helpers._THROTTLE.reset()

    def test_one_throttled_warning_line_with_reason(self):
        port = _PortStub()
        buf = RxBuf()
        buf.raw_data = b'\xc0\x00\x01\x02'
        buf.kiss_frame = b'\xc0\x00\x01\x02\xc0'
        buf.axip_add = ('', 0)
        with LogCapture() as cap:
            for _ in range(5):
                port._process_rx_buf(buf)
        warn = cap.messages(logging.WARNING)
        self.assertEqual(len(warn), 1)
        self.assertIn('Port 3 (TST): AX.25 decoding error: too short, len 4', warn[0])
        self.assertIn('hex c0 00 01 02', warn[0])
        self.assertEqual(cap.messages(logging.ERROR), [])
        self.assertEqual(len(cap.messages(logging.DEBUG)), 5)
        self.assertEqual([r.module for r in cap.records if r.levelno == logging.WARNING], ['ax25Port'])


if __name__ == '__main__':
    unittest.main()
