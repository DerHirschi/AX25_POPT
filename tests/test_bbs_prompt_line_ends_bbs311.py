""" KOORDINATION>BBS-311 / CORE-284 (1): a mail typed at the box prompt from a CRLF terminal was stored with LF
(b'one\\ntwo\\n': the prompt kept CRLF, the local store turned CRLF into LF). The line end rule: CRLF and LFCR are one
line end, LF alone is one, all stored (and sent) as CR; CR CR / CRLF CRLF stay a blank line; also over frame
borders. Calls MD<n>xxx only. """
import unittest
from unittest import mock

from bbs import bbs_submit as sub
from cli_states_harness import PairCase, form_classes, BOX_CALL
from test_cli_states_bbs_tw import _Bbs, TO, OK_LOCAL, TITLE_Q, TEXT_Q


class TestCrLineEnds(unittest.TestCase):
    def test_prompt_uses_the_shared_helper(self):
        from fnc import line_end
        with mock.patch.object(sub, 'to_cr', wraps=line_end.to_cr) as to_cr:
            sub.check_text('T', b'one\r\ntwo\r\n')
        to_cr.assert_called_once_with(b'one\r\ntwo\r\n')

    def test_prompt_rule(self):
        cases = {b'one\r\ntwo\r\n': b'one\rtwo\r', b'one\n\rtwo\n\r': b'one\rtwo\r', b'one\ntwo\n': b'one\rtwo\r',
                 b'one\rtwo\r': b'one\rtwo\r', b'a\r\rb': b'a\r\rb', b'a\r\n\r\nb': b'a\r\rb', b'a\n\nb': b'a\r\rb',
                 b'no end': b'no end', b'tab\there\r': b'tab\there\r',
                 'Grüße\r\n'.encode('cp437'): 'Grüße\r'.encode('cp437')}
        for raw, want in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(sub.check_text('T', raw)[1:3], (want, ''))

    def test_prompt_text_cr(self):
        _s, body, key, _a = sub.check_text('T', b'one\r\ntwo\r\n/EX\r\nafter\r\n')
        self.assertEqual((body, key), (b'one\rtwo\r', ''))

    def test_web_way_unchanged(self):
        _s, body, key, _a = sub.check_text('T', b'one\r\ntwo\n', normalize=True)
        self.assertEqual((body, key), (b'one\rtwo\r', ''))

    def test_counter_check_cut_at_end_keeps_typed_ends(self):
        """ cut_at_end alone (B5 / FBB end mark) still keeps the ends as typed - the rule is applied after it """
        self.assertEqual(sub.cut_at_end(b'one\r\ntwo\r\n/EX\r\n'), b'one\r\ntwo\r\n')


class _PromptLineEnds(PairCase):
    USERS = {'MD1TL%s' % c: {} for c in 'ABCD'}
    USERS[TO] = {}
    stored = _Bbs.stored
    body = _Bbs.body

    def _sp(self, title: str, parts, user='MD1TLA'):
        s = self.pair.connect(user, BOX_CALL)
        for part in parts:
            s.send(part, eol=b'')
        s.expect(OK_LOCAL)
        got = self.body(title)
        s.disc()
        return got

    def test_crlf_one_frame(self):
        got = self._sp('T311A x', [('SP %s\r\nT311A x\r\none\r\ntwo\r\n\r\nend\r\n/EX\r\n' % TO).encode()])
        self.assertTrue(got.startswith(b'one\rtwo\r\rend\r'), got)
        self.assertNotIn(b'\n', got)

    def test_lf_lines(self):
        got = self._sp('T311B x', [('SP %s\nT311B x\none\ntwo\n\nend\n/EX\n' % TO).encode()], 'MD1TLB')
        self.assertTrue(got.startswith(b'one\rtwo\r\rend\r'), got)
        self.assertNotIn(b'\n', got)

    @unittest.expectedFailure
    def test_lfcr_lines(self):
        """ KNOWN (GCV-66, DEV-Core): the frame line split of the CLI (GCV-44/48)
            takes LF CR as two line ends - the title is empty, the mail cancelled. BBS-311 rule 2: one line end """
        got = self._sp('T311D x', [('SP %s\n\rT311D x\n\rone\n\rtwo\n\r/EX\n\r' % TO).encode()], 'MD1TLD')
        self.assertTrue(got.startswith(b'one\rtwo\r'), got)

    def test_crlf_over_the_frame_border(self):
        s = self.pair.connect('MD1TLC', BOX_CALL)
        s.send(('SP %s\r\n' % TO).encode(), eol=b'')
        s.expect(TITLE_Q)
        s.send(b'T311C x\r\n', eol=b'')
        s.expect(TEXT_Q)
        for part in (b'one\r', b'\ntwo\r\n', b'/EX\r\n'):
            s.send(part, eol=b'')
        s.expect(OK_LOCAL)
        got = self.body('T311C x')
        s.disc()
        self.assertTrue(got.startswith(b'one\rtwo\r'), got)
        self.assertNotIn(b'\n', got)

globals().update(form_classes(_PromptLineEnds))


if __name__ == '__main__':
    unittest.main()
