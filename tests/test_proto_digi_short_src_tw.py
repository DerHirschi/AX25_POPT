"""
CORE-114 digi rule (KOORDINATION 26.12.): a heard frame whose sender is empty is not repeated (we never send such
a call); a 1-character sender IS repeated - the same rule 1-6 as for our own sending. A dropped frame gives only a
throttled log line (no exception out of the digi); the monitor still shows it (decoding unchanged).
Independent tests of DEV-Testwache on the UI digi (AX25DigiConnection._UI_digi) and on the frame
(digi_check_and_encode). skipUnless the CORE-114 build (Call.validate(sending=)). Calls made up.
"""
import inspect
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame, Call
from ax25.ax25_l3 import ax25Digi

BUILT = 'sending' in inspect.signature(Call.validate).parameters
WHY = 'CORE-114 not built (Call.validate(sending=))'
DIGI = 'MD5DIG'


def heard(src_six: bytes):
    """ a UI frame MD1AAA>MD3CCC via MD5DIG (not repeated) as heard, the sender's 6 address bytes replaced """
    f = AX25Frame(dict(from_call_str='MD1AAA', to_call_str='MD3CCC', via_calls=[DIGI]))
    f.ctl_byte.UIcByte()
    f.pid_byte.text()
    f.ctl_byte.cmd = True
    f.payload = b'hallo'
    f.encode_ax25frame()
    raw = bytearray(f.data_bytes)
    raw[7:13] = bytes(b << 1 for b in src_six.ljust(6, b' '))
    g = AX25Frame()
    g.decode_ax25frame(bytes(raw))
    return g


@unittest.skipUnless(BUILT, WHY)
class Frame(unittest.TestCase):
    def test_monitor_still_decodes_both(self):
        for six, want in ((b'', ''), (b'A', 'A')):
            with self.subTest(want=want):
                self.assertEqual(heard(six).from_call.call, want)

    def test_one_character_sender_repeated_with_h_bit(self):
        g = heard(b'A')
        self.assertTrue(g.digi_check_and_encode(call=DIGI, h_bit_enc=True))
        out = AX25Frame()
        out.decode_ax25frame(bytes(g.data_bytes))
        self.assertEqual(out.from_call.call, 'A')
        self.assertTrue(out.via_calls[0].c_bit, 'H bit of our digi set')


@unittest.skipUnless(BUILT, WHY)
class UiDigi(unittest.TestCase):
    def setUp(self):
        d = self.d = ax25Digi.AX25DigiConnection.__new__(ax25Digi.AX25DigiConnection)
        self.sent, self.counts = [], []
        port = SimpleNamespace(add_frame_to_digiBuff=lambda f: self.sent.append(bytes(f.data_bytes)))
        d.__dict__.update(_conf_UI_short_via=False, _digi_call=DIGI, _digi_ssid=0, _tag='T ',
                          _port_handler=SimpleNamespace(port_manager=SimpleNamespace(get_port_by_id=lambda i: port)))
        for name, fn in (('_tx_port_id', lambda self, ui=False: 0), ('_ui_entry', lambda self, f: DIGI),
                         ('_count', lambda self, *a, **k: self.counts.append(a))):
            p = mock.patch.object(ax25Digi.AX25DigiConnection, name, fn, create=True)
            p.start()
            self.addCleanup(p.stop)
        from cfg import log_helpers                 # a fresh global log throttle (keys per digi call)
        p = mock.patch.object(log_helpers, '_THROTTLE', type(log_helpers._THROTTLE)())
        p.start()
        self.addCleanup(p.stop)

    def test_one_character_sender_goes_out(self):
        self.d._UI_digi(heard(b'A'))
        self.assertEqual(len(self.sent), 1)

    def test_normal_sender_goes_out(self):
        self.d._UI_digi(heard(b'MD1AAA'))
        self.assertEqual(len(self.sent), 1)

    def test_empty_sender_dropped_no_exception_one_throttled_line(self):
        with self.assertLogs(level='DEBUG') as cm:
            logging.getLogger().debug('start')
            for _ in range(5):
                try:
                    self.d._UI_digi(heard(b''))
                except Exception as ex:          # noqa: BLE001
                    self.fail(f'{type(ex).__name__} out of the digi')
        self.assertEqual(self.sent, [], 'an empty sender is not repeated')
        lines = [r for r in cm.records if r.levelno >= logging.WARNING]
        self.assertLessEqual(len(lines), 1, [r.getMessage() for r in lines])
        self.assertTrue(lines or any(r.levelno >= logging.INFO for r in cm.records[1:]), 'no log line at all')


if __name__ == '__main__':
    unittest.main()
