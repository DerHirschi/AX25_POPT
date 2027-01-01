"""
The line end rule (doc/protokolle/zeilenende.md, KOORDINATION>CORE-287) on fnc/line_end.py: CR, LF, CR LF (DOS),
LF CR and mixed; empty lines stay data; across frame borders one line end stays one.
"""
import unittest

from fnc.line_end import LineSplitter, split_lines, to_cr

FORMS = {'cr': b'\r', 'crlf': b'\r\n', 'lf': b'\n', 'lfcr': b'\n\r'}


class TestSplit(unittest.TestCase):

    def test_each_form_one_line_end(self):
        for name, eol in FORMS.items():
            with self.subTest(name):
                self.assertEqual(split_lines(b'one' + eol + b'two' + eol), ([b'one', b'two'], b''))
                self.assertEqual(to_cr(b'one' + eol + b'two' + eol), b'one\rtwo\r')

    def test_empty_line_is_data(self):
        for name, eol in FORMS.items():
            with self.subTest(name):
                self.assertEqual(split_lines(b'one' + eol + eol + b'two' + eol)[0], [b'one', b'', b'two'])

    def test_mixed(self):
        self.assertEqual(split_lines(b'a\r\nb\nc\rd\n\re\r')[0], [b'a', b'b', b'c', b'd', b'e'])
        self.assertEqual(split_lines(b'a\r\n\rb\r')[0], [b'a', b'', b'b'])     # CR LF, then CR: an empty line

    def test_tail_waits(self):
        self.assertEqual(split_lines(b'one\rtw'), ([b'one'], b'tw'))
        self.assertEqual(split_lines(b''), ([], b''))


class TestFrames(unittest.TestCase):

    def _feed(self, *frames):
        sp = LineSplitter()
        return [sp.feed(f) for f in frames], sp.tail

    def test_eol_cut_by_frame_border_is_one(self):
        for a, b in ((b'\r', b'\n'), (b'\n', b'\r')):
            with self.subTest(repr(a + b)):
                got, tail = self._feed(b'one' + a, b + b'two\r')
                self.assertEqual(got, [[b'one'], [b'two']])
                self.assertEqual(tail, b'')

    def test_line_runs_at_its_cr(self):
        self.assertEqual(self._feed(b'one\r')[0], [[b'one']])     # does not wait for a LF

    def test_empty_line_across_border(self):
        for name, eol in FORMS.items():
            with self.subTest(name):
                got, _t = self._feed(b'one' + eol, eol + b'two' + eol)
                self.assertEqual(got, [[b'one'], [b'', b'two']])

    def test_half_line_waits(self):
        got, tail = self._feed(b'on', b'e\r\n', b'two')
        self.assertEqual(got, [[], [b'one'], []])
        self.assertEqual(tail, b'two')

    def test_crlf_then_cr_not_paired(self):
        # 'a CR LF CR' then 'LF b': the second CR LF is an empty line, not swallowed
        got, _t = self._feed(b'a\r\n\r', b'\nb\r')
        self.assertEqual(got, [[b'a', b''], [b'b']])

    def test_partner_only_right_at_the_start(self):
        got, _t = self._feed(b'a\r', b'x\nb\r')
        self.assertEqual(got, [[b'a'], [b'x', b'b']])
        got, _t = self._feed(b'a\r', b'', b'\nb\r')     # an empty piece changes nothing
        self.assertEqual(got, [[b'a'], [], [b'b']])


if __name__ == '__main__':
    unittest.main()
