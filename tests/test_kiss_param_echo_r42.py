"""Fehlerjagd R42 A3 (DEV-TNC): parameter frames from the TNC on a normal KISS port.

Some TNCs echo the KISS parameter frames (C0 01 xx C0 ...). Each one gave two unthrottled WARNINGs
('TNC-CMD received (TNC-EMU) but not in TNC-EMU-MODE / KISS-MODE') and INFO lines: 100 echoes, 201
WARNINGs. Now: DEBUG only, nothing above.
"""
import logging
import unittest

from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer
from cfg import log_helpers
from tests.log_assert import assert_no_logs


def feed(kiss: Kiss, data: bytes) -> list:
    out = []
    for frame in KissDeframer().feed(data):
        raw, _ch = kiss.decode_tnc_multi_ch(frame)
        if raw is None:
            out.append(kiss.unknown_kiss_frame(frame))
    return out


class TestParamEcho(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.kiss = Kiss({'parm_kiss_is_on': True, 'parm_PortNr': 4})

    def test_many_echoes_log_nothing_above_debug(self):
        echoes = b''.join(b'\xc0' + bytes([cmd, 30]) + b'\xc0' for cmd in (1, 2, 3, 4, 5)) * 20
        with assert_no_logs(self, 'PoPT', level=logging.INFO):
            handled = feed(self.kiss, echoes)
        self.assertEqual(len(handled), 100)
        self.assertTrue(all(handled))

    def test_echo_is_logged_at_debug(self):
        with self.assertLogs('PoPT', logging.DEBUG) as cm:
            feed(self.kiss, b'\xc0\x01\x1e\xc0')
        self.assertTrue(cm.records)
        self.assertEqual({r.levelno for r in cm.records}, {logging.DEBUG})
        self.assertTrue(any('Port 4: KISS parameter frame from the TNC' in line for line in cm.output), cm.output)


if __name__ == '__main__':
    unittest.main()
