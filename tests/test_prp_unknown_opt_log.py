"""logscan r42-6fdf (LOGS>KOORDINATION-82): a frame with an OPT-ID without a handler (a newer PoPT on the other
side) wrote two WARNING lines per frame, with no throttle - 486 lines in one suite run, and in operation every
such frame of the remote. Now one combined WARNING per (remote, OPT-ID) and minute through log_throttled; the
frame itself is handled as before (no answer, no side effect)."""
import logging
import unittest
from unittest import mock

from cfg import log_helpers
from tests.test_proto_prp_frame import OPT_UNKNOWN, _frame, _prp


class UnknownOptLogTest(unittest.TestCase):
    def setUp(self):
        self.throttle = log_helpers.Throttle()
        p = mock.patch.object(log_helpers, '_THROTTLE', self.throttle)
        p.start()
        self.addCleanup(p.stop)

    def lines(self, cm):
        return [r.getMessage() for r in cm.records if 'OPT-ID' in r.getMessage() or 'older PoPT' in r.getMessage()]

    def test_many_frames_one_line(self):
        p, seen = _prp()
        f = _frame(p, OPT_UNKNOWN, b'x')
        with self.assertLogs('PoPT', logging.WARNING) as cm:
            for _ in range(50):
                p.prp_rx_processor.process(f)
        self.assertEqual(len(seen), 50)                                       # every frame still dispatched
        lines = self.lines(cm)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f'Unknown OPT-ID({OPT_UNKNOWN}) from MD1TWA:MD2TWB', lines[0])
        self.assertIn('older PoPT version', lines[0])

    def test_later_line_carries_the_summary(self):
        p, _ = _prp()
        with self.assertLogs('PoPT', logging.WARNING) as cm:
            for _ in range(3):
                p.prp_rx_processor.process(_frame(p, OPT_UNKNOWN, b'x'))
            self.throttle.interval = 0.0                                      # the minute is over
            p.prp_rx_processor.process(_frame(p, OPT_UNKNOWN, b'x'))
        lines = self.lines(cm)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn('(+2 suppressed', lines[1])


if __name__ == '__main__':
    unittest.main()
