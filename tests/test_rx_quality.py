""" Receive quality from Dire Wolf's level lines (doc/protokolle/DW_EMPFANGSGUETE.md sections 3-5, 8).
    Lines are synthetic, built after the shapes of the spec; calls MD<n>xxx. """
import unittest

from core.ext_process import rx_quality as rq

HIGH = rq.LEVEL_HIGH_LINES
L_FX = 'MD1ABC audio level = 52(25/26)   FX.25   20000+___'
L_PLAIN = 'MD1ABC audio level = 48(23/24)    _|||||___'
R_DIRECT = '[0.2] MD1ABC>MD1DEF:(I cmd, n(s)=1, n(r)=0, p=0, pid=0xf0)<payload 36>'


def run(lines, **kw):
    got = []
    m = rq.RxMatcher(got.append, **kw)
    for i, line in enumerate(lines):
        m.feed(line, float(i))
    return got, m


class ParseLevel(unittest.TestCase):
    def test_fx25_and_plain(self):
        self.assertEqual(rq.parse_level(L_FX), ('MD1ABC', 52, 25, 26, rq.FEC_FX25, '20000+___'))
        self.assertEqual(rq.parse_level(L_PLAIN), ('MD1ABC', 48, 23, 24, rq.FEC_PLAIN, '_|||||___'))
        self.assertEqual(rq.parse_level('MD1ABC-12 audio level = 7(3/4)   FX.25   |0000____')[0], 'MD1ABC-12')

    def test_field_shapes_of_the_spec(self):
        fx, plain = '   FX.25   ', '    '
        for sep, field in ((fx, '00000____'), (fx, '20000+___'), (fx, '|0000____'), (fx, '000007___'),
                           (fx, '+1____'), (fx, '1|2+___'), (plain, '_|||||___'), (plain, '||||||___')):
            self.assertIsNotNone(rq.parse_level(f'MD1ABC audio level = 50(20/21){sep}{field}'), field)

    def test_no_match(self):
        bad = [
            'MD1ABC audio level = 50(20/21)  FX.25   00000____',         # 2 spaces before FX.25
            'MD1ABC audio level = 50(20/21)   _|||||___',               # 3 spaces without FX.25
            'MD1ABC audio level = 1000(20/21)    _|||||___',            # level > 999
            'MD1ABC audio level = ５0(20/21)    _|||||___',              # non-ASCII digit
            'MD1ABC audio level = 50(20/21)    _||x||___',              # other character in the field
            'Digipeater MD1ABC audio level = 50(20/21)   FX.25   00000____',   # spec 3.1: ignored form
            'md1abc audio level = 50(20/21)    _|||||___',              # lower case call
            'MD1ABC audio level = 50(20/21)    ',                        # empty field
        ]
        for line in bad:
            self.assertIsNone(rq.parse_level(line), line)

    def test_rx_line(self):
        self.assertEqual(rq.parse_rx(R_DIRECT)[:4], (0, 2, 'MD1ABC', 'MD1DEF'))
        rx = rq.parse_rx('[0.3] MD1ABC>MD1DEF,MD1GHI*,MD1JKL-6:<payload 91>')
        self.assertEqual(rx[4], ('MD1GHI*', 'MD1JKL-6'))
        self.assertTrue(rx[5])
        for line in ('[0L] MD1ABC>MD1DEF:(UI cmd, p=1)<payload 95>', '[ig] MD1ABC>MD1DEF:<payload 85>',
                     '[0H] MD1ABC>MD1DEF,MD1GHI*:(RR res, n(r)=2, f=0)<payload 0>'):
            self.assertIsNone(rq.parse_rx(line), line)


class Matching(unittest.TestCase):
    def test_level_then_rx(self):
        got, m = run([L_FX, R_DIRECT])
        self.assertEqual(len(got), 1)
        s = got[0]
        self.assertEqual((s.call, s.channel, s.level, s.fec, s.field, s.t), ('MD1ABC', 0, 52, rq.FEC_FX25,
                                                                              '20000+___', 0.0))

    def test_filler_up_to_three(self):
        got, _m = run([L_PLAIN, *HIGH, R_DIRECT])
        self.assertEqual(len(got), 1)
        got, m = run([L_PLAIN, *HIGH, HIGH[1], R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_other_line_between(self):
        got, m = run([L_FX, '[0L] MD1DEF>MD1ABC:(RR res, n(r)=2, f=0)<payload 0>', R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_two_level_lines(self):
        got, m = run([L_FX, L_PLAIN, R_DIRECT])
        self.assertEqual([s.level for s in got], [48])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_via_digipeater_gives_no_level(self):
        got, m = run([L_FX, '[0.2] MD1ABC>MD1DEF,MD1GHI*:<payload 91>'])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['via_digi'], 1)
        got, _m = run(['Digipeater MD1GHI audio level = 50(20/21)   FX.25   00000____',
                       '[0.2] MD1ABC>MD1DEF,MD1GHI*:<payload 91>'])
        self.assertEqual(got, [])

    def test_other_source(self):
        got, m = run([L_FX, '[0.2] MD1XYZ>MD1DEF:(UA res, f=1)<payload 0>'])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['other_src'], 1)

    def test_rx_without_level(self):
        got, m = run([R_DIRECT, R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(sum(m.stats.values()), 0)

    def test_fec_unknown_with_q_x(self):
        got, _m = run([L_FX, R_DIRECT], fec_known=False)
        self.assertIsNone(got[0].fec)

    def test_hints(self):
        hints = []
        m = rq.RxMatcher(lambda s: None, on_hint=lambda kind, ch: hints.append((kind, ch)))
        for line in (L_PLAIN, *HIGH, R_DIRECT, '[0L] MD1DEF>MD1XYZ:(UI cmd, p=1)<payload 244>',
                     'FX.25[0]: Frame length of 247 + overhead is too large to encode.',
                     'Unable to send FX.25.  Falling back to regular AX.25.'):
            m.feed(line)
        self.assertEqual(hints, [('level_high', -1), ('fx25_too_long', 0)])

    def test_fake_level_text_needs_its_own_line(self):
        """ spec 6: a level text inside the rest of a receive line is no level line """
        got, _m = run(['[0.2] MD1XYZ>MD1DEF:MD1ABC audio level = 1(1/1)    _|||||___', R_DIRECT])
        self.assertEqual(got, [])


class Args(unittest.TestCase):
    def test_quiet_args(self):
        self.assertEqual(rq.quiet_args(['direwolf', '-t', '0', '-q', 'd']), {'level': False, 'fx25': False})
        self.assertEqual(rq.quiet_args(['-q', 'hd']), {'level': True, 'fx25': False})
        self.assertEqual(rq.quiet_args(['-qx', '-q', 'd']), {'level': False, 'fx25': True})
        self.assertEqual(rq.quiet_args(None), {'level': False, 'fx25': False})


class Aggregate(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.agg = rq.RxAggregate(max_calls=3, clock=lambda: self.now)

    def sample(self, level, fec=rq.FEC_PLAIN, call='MD1ABC'):
        return rq.Sample(call, 0, level, fec, '_|||||___', 0.0)

    def test_one_entry_per_minute(self):
        for i in range(100):
            self.agg.add(1, self.sample(40 + i % 3))
            self.now += 0.5                          # 50 s in all: at most two minutes touched
        s = self.agg.summary('MD1ABC', 1)
        self.assertLessEqual(s['rx_level']['n'], 2)
        self.assertEqual(s['field']['frames'], 100)

    def test_ring_and_median(self):
        for i in range(40):
            self.agg.add(1, self.sample(i, fec=rq.FEC_FX25 if i % 4 == 0 else rq.FEC_PLAIN))
            self.now += rq.MINUTE_S
        s = self.agg.summary('MD1ABC', 1)
        self.assertEqual(s['rx_level']['n'], rq.RING_LEN)
        self.assertEqual(s['rx_level']['med'], 23.5)            # values 8..39
        self.assertAlmostEqual(s['rx_fec']['fx25_share'], 8 / 32)
        self.assertEqual((s['last_level'], s['last_fec']), (39, rq.FEC_PLAIN))

    def test_level_bounded_and_fec_unknown(self):
        self.agg.add(1, self.sample(5000, fec=None))
        s = self.agg.summary('MD1ABC', 1)
        self.assertEqual(s['rx_level']['med'], 999)
        self.assertEqual(s['rx_fec']['n'], 0)

    def test_eviction_and_ports(self):
        for call in ('MD1AAA', 'MD1BBB', 'MD1CCC', 'MD1DDD'):
            self.agg.add(1, self.sample(50, call=call))
            self.now += 1
        self.assertEqual(len(self.agg), 3)
        self.assertIsNone(self.agg.summary('MD1AAA', 1))
        self.agg.add(2, self.sample(60, call='MD1BBB'))
        self.assertEqual(self.agg.summary('MD1BBB', 2)['last_level'], 60)
        self.assertIsNone(self.agg.summary('MD1CCC', 2))

    def test_take_dirty(self):
        self.agg.add(1, self.sample(50))
        first = self.agg.take_dirty()
        self.assertEqual([(d['call'], d['port']) for d in first], [('MD1ABC', 1)])
        self.assertEqual(first[0]['samples']['rx_level'][0][:2], [50, 1.0])
        self.assertEqual(self.agg.take_dirty(), [])


if __name__ == '__main__':
    unittest.main()
