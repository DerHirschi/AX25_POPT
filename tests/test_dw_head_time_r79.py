""" Dire Wolf head lines with the time of '-T fmt' ('[0.2 12:34:56] ...', '[0L 12:34:56] ...'), KOORDINATION>
    DIREWOLF-34 S1. A live station runs with '-T': without this the receive quality got no sample and the TX
    confirmation 'ptt' no '[nL]' line. Lines are synthetic, calls MD<n>xxx. """
import unittest

from core.ext_process import rx_quality as rq
from core.ext_process.timing_advice import TimingLog
from core.ext_process.tx_confirm import parse_line, key_from_bytes
from test_tx_confirm import LINES

TIMES = ('12:34:56', '2026-12-28 12:34:56', '2026-12-28T12:34:56Z', '12:34:56.789', 'x' * 40)
BAD_TIMES = ('', ' 12:34', '12]34', 'x' * 41, '12:34\t56', '12:34ä56')
L_FX = 'MD1ABC audio level = 52(25/26)   FX.25   00000____'
L_DIGI = 'Digipeater MD3DIG audio level = 50(24/25)    _|||||___'


def with_time(line: str, ts: str) -> str:
    head, rest = line.split(']', 1)
    return f'{head} {ts}]{rest}'


class ReceiveLine(unittest.TestCase):
    def test_time_is_accepted_and_not_used(self):
        for ts in TIMES:
            with self.subTest(ts=ts):
                self.assertEqual(rq.parse_rx(f'[0.2 {ts}] MD1ABC>MD1DEF,MD3DIG*:<x>'),
                                 (0, 2, 'MD1ABC', 'MD1DEF', ('MD3DIG*',), True))

    def test_bad_time_is_no_receive_line(self):
        for ts in BAD_TIMES:
            with self.subTest(ts=ts):
                self.assertIsNone(rq.parse_rx(f'[0.2 {ts}] MD1ABC>MD1DEF:<x>'))

    def test_sample_with_time(self):
        got = []
        m = rq.RxMatcher(got.append)
        for i, line in enumerate((L_FX, *rq.LEVEL_HIGH_LINES, '[0.3 12:00:01] MD1ABC>MD1DEF:<x>',
                                  L_DIGI, '[0.2 12:00:02] MD1ABC>MD1DEF,MD3DIG*,WIDE2-1:<x>')):
            m.feed(line, float(i))
        self.assertEqual([(s.call, s.level, s.fec) for s in got],
                         [('MD1ABC', 52, rq.FEC_FX25), ('MD3DIG', 50, rq.FEC_PLAIN)])

    def test_sent_line_with_time_is_no_receive_line(self):
        self.assertIsNone(rq.parse_rx('[0L 12:00:00] MD1ABC>MD1DEF:<x>'))
        self.assertIsNone(rq.parse_rx('[0H 12:00:00] MD1ABC>MD1DEF:<x>'))


class SentLine(unittest.TestCase):
    def test_tx_key_with_time(self):
        for raw, line in LINES.items():
            for ts in TIMES:
                with self.subTest(line=line, ts=ts):
                    parsed = parse_line(with_time(line, ts))
                    self.assertEqual(parsed[:2], ('tx', 0))
                    self.assertTrue(key_from_bytes(raw).matches(parsed[2]))

    def test_bad_time_and_digipeat(self):
        line = next(iter(LINES.values()))
        for ts in BAD_TIMES:
            with self.subTest(ts=ts):
                self.assertIsNone(parse_line(with_time(line, ts)))
        self.assertIsNone(parse_line('[0H 12:00:00] MD1TST>MD2TST,MD9DW*:(UI cmd)x'))
        self.assertIsNone(parse_line('[0.3 12:00:00] MD1TST>MD2TST:hello'))


class TimingStation(unittest.TestCase):
    def test_station_heard_with_time(self):
        log = TimingLog(channel=0)
        log.note_line('[0.2 12:00:00] MD1ABC>MD1DEF:<x>', 1.0)
        log.note_line('[1.2 12:00:00] MD2ABC>MD1DEF:<x>', 1.0)      # other channel
        self.assertEqual(list(log._calls), ['MD1ABC'])


if __name__ == '__main__':
    unittest.main()
