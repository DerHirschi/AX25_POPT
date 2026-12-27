"""
R73 RE-DOLLAR (Testwache RE_MATCH_DOLLAR_R72): the line patterns of core/ext_process end with \\Z, not '$' - a
'$' lets one closing '\\n' through. Dire Wolf's log lines come with '\\n': the readers strip it first, so they
still see them (counter-checks per pattern).
"""
import unittest

from core.ext_process import rx_quality as rq
from core.ext_process import tx_confirm as tc

LEVEL = 'MD1ABC audio level = 52(10/9)    _|__'


class PatternsEndWithZ(unittest.TestCase):
    def test_tx_confirm_patterns(self):
        for rx, line in ((tc._PTT_RE, 'PTT 0 = 1'), (tc._DCD_RE, 'DCD 0 = 0'),
                         (tc._TX_RE, '[0L] MD1ABC>MD2ABC:(UI cmd)'),
                         (tc._MON_RE, 'MD1ABC>MD2ABC,MD3ABC*:(UI cmd)')):
            with self.subTest(pattern=rx.pattern):
                self.assertIsNotNone(rx.match(line))
                if rx is not tc._MON_RE:            # DOTALL: its last group takes any rest, '\n' too
                    self.assertIsNone(rx.match(line + '\n'))
                self.assertFalse(rx.pattern.endswith('$'))

    def test_rx_quality_patterns(self):
        too_long = 'FX.25[0]: Frame length of 250 + overhead is too large to encode.'
        for rx, line in ((rq._FIELD_RE, '_|__'), (rq._FX25_TOO_LONG_RE, too_long), (rq._LEVEL_RE, LEVEL)):
            with self.subTest(pattern=rx.pattern):
                self.assertIsNotNone(rx.match(line))
                self.assertIsNone(rx.match(line + '\n'))
                self.assertFalse(rx.pattern.endswith('$'))

    def test_lines_with_newline_still_read(self):
        """ the readers strip the line end of Dire Wolf's log first: the same lines with '\\n' and '\\r\\n' """
        for end in ('\n', '\r\n'):
            with self.subTest(end=repr(end)):
                self.assertEqual(tc.parse_line('PTT 0 = 1' + end), ('ptt', 0, True))
                self.assertEqual(tc.parse_line('DCD 1 = 0' + end), ('dcd', 1, False))
                self.assertIsNotNone(rq.parse_level(LEVEL + end))
                m = rq.RxMatcher(lambda s: None, lambda k, ch: self.hints.append(k))
                self.hints = []
                m.feed('FX.25[0]: Frame length of 250 + overhead is too large to encode.' + end, 1.0)
                self.assertEqual(self.hints, ['fx25_too_long'])


if __name__ == '__main__':
    unittest.main()
