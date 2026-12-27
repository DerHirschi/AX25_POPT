"""
Testwache P99 (KOORDINATION): blind spec tests for doc/protokolle/DW_EMPFANGSGUETE.md (draft ad4fb0237) - the level
line (L), the receive line (R), known filler and the matching of section 4. Synthetic lines only (calls MD<n>xxx).
The parser core/ext_process/rx_quality.py is not built yet: the tests run against a Testwache oracle written from
the spec (OracleTest, now) and against the implementation once it exists (ImplTest, skipped until then; the
contract names are entered in IMPL below, as for pacsat_spec_adapter).
Contract (proposal to DEV-Direwolf):
  parse_level(line) -> None | dict(call, level, m, s, fec (True/False), field)
  parse_rx(line) -> None | dict(k, s, src, digipeated (bool))
  Matcher(): feed(line) -> None | dict(call, level, fec, k); counters() -> {'unmatched': n, ...}
"""
import importlib
import re
import unittest

CALL = r'[A-Z0-9]{1,6}(?:-[0-9]{1,2})?'
L_RE = re.compile(r'^(' + CALL + r') audio level = ([0-9]{1,3})\(([0-9]{1,3})/([0-9]{1,3})\)'
                  r'(?: {4}| {3}(FX\.25) {3})([0-9_|+]{1,16})$')
R_RE = re.compile(r'^\[([0-9]{1,2})\.([0-9]{1,2})\] (' + CALL + r')>(' + CALL + r')((?:,' + CALL + r'\*?)*):')
FILLER = (
    'Audio input level is too high. This may cause distortion and reduced decode performance.',
    'Solution is to decrease the audio input level.',
    'Setting audio input level so most stations are around 50 will provide good dyanmic range.',
)


class Oracle:
    @staticmethod
    def parse_level(line):
        m = L_RE.match(line)
        if not m:
            return None
        return dict(call=m.group(1), level=int(m.group(2)), m=m.group(3), s=m.group(4), fec=bool(m.group(5)),
                    field=m.group(6))

    @staticmethod
    def parse_rx(line):
        m = R_RE.match(line)
        if not m:
            return None
        return dict(k=int(m.group(1)), s=int(m.group(2)), src=m.group(3), digipeated='*' in m.group(5))

    class Matcher:
        def __init__(self):
            self.slot, self.fill, self.c = None, 0, {'unmatched': 0, 'other_src': 0}

        def counters(self):
            return dict(self.c)

        def feed(self, line):
            lv = Oracle.parse_level(line)
            if lv is not None:
                if self.slot is not None:
                    self.c['unmatched'] += 1
                self.slot, self.fill = lv, 0
                return None
            if self.slot is None:
                return None
            if line in FILLER and self.fill < 3:
                self.fill += 1
                return None
            slot, self.slot = self.slot, None
            rx = Oracle.parse_rx(line)
            if rx is None or (line in FILLER):
                self.c['unmatched'] += 1
                return None
            if rx['src'] != slot['call'] or rx['digipeated']:
                self.c['other_src'] += 1
                return None
            return dict(call=slot['call'], level=slot['level'], fec=slot['fec'], k=rx['k'])


def impl():
    """ the real rx_quality (429f167ca) wrapped into the contract of this file """
    try:
        rq = importlib.import_module('core.ext_process.rx_quality')
    except ImportError:
        return None

    class Impl:
        @staticmethod
        def parse_level(line):
            got = rq.parse_level(line)
            if got is None:
                return None
            call, level, m, s_, fec, field = got
            return dict(call=call, level=level, m=str(m), s=str(s_), fec=fec == rq.FEC_FX25, field=field)

        @staticmethod
        def parse_rx(line):
            got = rq.parse_rx(line)
            if got is None:
                return None
            k, s_, src, _dst, _via, digi = got
            return dict(k=k, s=s_, src=src, digipeated=digi)

        class Matcher:
            def __init__(self):
                self.m = rq.RxMatcher(lambda sample: None)
                self.t = 0.0

            def feed(self, line):
                self.t += 0.1
                got = self.m.feed(line, self.t)
                if got is None:
                    return None
                return dict(call=got.call, level=got.level, fec=got.fec == rq.FEC_FX25, k=got.channel)

            def counters(self):
                return dict(self.m.stats)
    return Impl


RX = '[0.2] MD2ABC>APDW17,WIDE1-1:>some text'
RX_DIGI = '[0.2] MD2ABC>APDW17,MD3DIG*,WIDE1-1:>some text'


class Rules:
    P = Oracle

    # ---- 3.1 level line
    def test_level_without_fx25(self):
        for field in ('_|||||___', '||||||___'):
            got = self.P.parse_level(f'MD2ABC audio level = 160(54/32)    {field}')
            self.assertEqual((got['call'], got['level'], got['fec'], got['field']), ('MD2ABC', 160, False, field))
            self.assertEqual((got['m'], got['s']), ('54', '32'), 'M and S kept raw')

    def test_level_with_fx25(self):
        for field in ('00000____', '20000+___', '|0000____'):
            got = self.P.parse_level(f'MD2ABC-7 audio level = 187(99/9)   FX.25   {field}')
            self.assertIsNotNone(got, field)
            self.assertEqual((got['call'], got['level'], got['fec'], got['field']), ('MD2ABC-7', 187, True, field))

    def test_level_bounds(self):
        self.assertEqual(self.P.parse_level('MD2ABC audio level = 0(0/0)    _________')['level'], 0)
        self.assertEqual(self.P.parse_level('MD2ABC audio level = 999(1/1)    _________')['level'], 999)

    def test_level_garbage_no_match(self):
        bad = [
            'MD2ABC audio level = 1000(54/32)    _|||||___',      # level > 999
            'MD2ABC audio level = 160(54/32)   _|||||___',        # 3 spaces without FX.25
            'MD2ABC audio level = 160(54/32)     _|||||___',      # 5 spaces
            'MD2ABC audio level = 160(54/32)    FX.25   0000____',  # FX.25 with 4 spaces
            'MD2ABC audio level = 160(54/32)  FX.25  00000____',  # FX.25 with 2 spaces
            'MD2ABC audio level = 160(54/32)    _|x||____',       # other character in the field
            'MD2ABC audio level = 160(54/32)    _||:||____',      # ':' is no field character
            'MD2ABC audio level = 160(54/32)    ',                # empty field
            'MD2ABC audio level = 160(54/32)    ' + '_' * 17,     # field too long
            'MD2ABC audio level = ١٦٠(54/32)    _||||____',  # non-ASCII digits
            'md2abc audio level = 160(54/32)    _||||____',       # lower-case call
            'MD2ABCDE audio level = 160(54/32)    _||||____',     # call too long
            'MD2ABC-123 audio level = 160(54/32)    _||||____',   # SSID 3 digits
            'MD2ABC audio level = 160(54)    _||||____',          # no /S
            'MD2ABC audio level = 160(54/32)    _||||____ ',      # trailing space
            ' MD2ABC audio level = 160(54/32)    _||||____',      # leading space
            'Digipeater MD2ABC audio level = 160(54/32)   FX.25   00000____',  # digipeater form ignored
            '',
        ]
        for line in bad:
            with self.subTest(line=line):
                self.assertIsNone(self.P.parse_level(line))

    # ---- 3.2 receive line
    def test_rx_head(self):
        got = self.P.parse_rx(RX)
        self.assertEqual((got['k'], got['s'], got['src'], got['digipeated']), (0, 2, 'MD2ABC', False))
        self.assertTrue(self.P.parse_rx(RX_DIGI)['digipeated'])

    def test_rx_not_receive(self):
        for line in ('[0L] MD1XYZ>APDW17:>sent', '[0H] MD1XYZ>APDW17:>sent', '[ig] MD2ABC>APDW17:>igate',
                     'MD2ABC>APDW17:>no head', '[0.2]MD2ABC>APDW17:>no space'):
            with self.subTest(line=line):
                self.assertIsNone(self.P.parse_rx(line))

    # ---- section 4 matching (test list 8.2-8.5)
    def feed(self, lines):
        m = self.P.Matcher()
        out = [x for x in (m.feed(line) for line in lines) if x]
        return out, m.counters()

    def level(self, call='MD2ABC', level=160, fx=False):
        return (f'{call} audio level = {level}(54/32)   FX.25   00000____' if fx
                else f'{call} audio level = {level}(54/32)    _||||____')

    def test_match_plain_and_fx(self):
        for fx in (False, True):
            with self.subTest(fx=fx):
                out, _c = self.feed([self.level(fx=fx), RX])
                self.assertEqual(len(out), 1)
                self.assertEqual((out[0]['call'], out[0]['level'], bool(out[0]['fec']), out[0]['k']),
                                 ('MD2ABC', 160, fx, 0))

    def test_filler_up_to_three(self):
        for n in range(4):
            with self.subTest(n=n):
                out, _c = self.feed([self.level()] + list(FILLER[:n]) + [RX])
                self.assertEqual(len(out), 1)

    def test_four_filler_lines_no_sample(self):
        out, _c = self.feed([self.level()] + list(FILLER) + [FILLER[0], RX])
        self.assertEqual(out, [])

    def test_other_line_between_unmatched(self):
        out, c = self.feed([self.level(), 'Some other Dire Wolf line', RX])
        self.assertEqual(out, [])
        self.assertEqual(c.get('unmatched'), 1)

    def test_digipeated_no_level(self):
        out, _c = self.feed([self.level(), RX_DIGI])
        self.assertEqual(out, [])

    def test_other_src_no_sample(self):
        out, _c = self.feed([self.level(call='MD3OTH'), RX])
        self.assertEqual(out, [])

    def test_two_levels_in_a_row_first_unmatched(self):
        out, c = self.feed([self.level(level=150), self.level(level=170), RX])
        self.assertEqual([o['level'] for o in out], [170])
        self.assertEqual(c.get('unmatched'), 1)

    def test_rx_without_level_no_sample(self):
        out, _c = self.feed([RX, RX])
        self.assertEqual(out, [])

    def test_fake_level_inside_a_payload_is_no_line(self):
        """ section 6: a level text inside the payload of an R line is part of that line, not a line of its own """
        out, _c = self.feed([f'[0.2] MD9BAD>APDW17:>MD2ABC audio level = 50(25/25)    _||||____', RX])
        self.assertEqual(out, [])


class OracleTest(Rules, unittest.TestCase):
    P = Oracle


@unittest.skipIf(impl() is None, 'core/ext_process/rx_quality.py not built yet (DW_EMPFANGSGUETE draft)')
class ImplTest(Rules, unittest.TestCase):
    P = impl()


class SpecExamples(unittest.TestCase):
    """ the field examples of section 3.1 against the pattern of section 3.1 (same document) """

    def test_examples_match_the_pattern(self):
        bad = [f for f in ('_|||||___', '||||||___', '00000____', '20000+___', '|0000____', '00000d___')
               if not re.fullmatch(r'[0-9_|+]{1,16}', f)]
        self.assertEqual(bad, [], 'example fields of 3.1 outside the pattern of 3.1')


if __name__ == '__main__':
    unittest.main()
