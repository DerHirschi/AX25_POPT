"""
GCV-44 / GCV-48 (TESTWACHE>KOORDINATION-470 and the 208 report, KOORDINATION>CORE-284): every CLI takes a frame line
by line - CR, LF and CRLF alike; a half line waits for its end over the frame border (as the NODE, PRIO 25).
- BOX, command state: the lines of one frame run one by one; a line that starts a dialog (SP: title, text, /EX)
  gives it the rest of the frame (help sp.txt: "Danach fragt PoPT nach dem Titel ... und dem Text"). Before, all
  lines were joined into one command ('Invalid Call > MD1TBZT207...') and the mail was lost.
- USER CLI ('//'): every '//' line of a frame runs (handbook SI: "schicken Name, QTH und Locator ... als //NAME, //QTH
  und //LOC zurück" - PoPT's own answer is one frame); before only the first one, QTH and LOC were lost.
Counter-checks: one line per frame as before, text lines of the QSO are no commands, the rest of the frame after SP
is the mail. Forms mock, real and delay of tests/cli_states_harness.py.
"""
import re
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, PROMPT
from test_cli_states_bbs_tw import _Bbs, TO, OK_LOCAL, TITLE_Q, TEXT_Q
from test_station_data_states_tw import _Base, _user

OP_SET = r'OP : Page stop set to \d+'
OP_OFF = r'OP : No side stop'


class _BoxLines(PairCase):
    USERS = {'MD1TL%s' % c: {} for c in 'ABCDEFG'}
    USERS[TO] = {}
    stored = _Bbs.stored
    body = _Bbs.body

    def _answers(self, s, data: bytes, n: int) -> str:
        s.send(data, eol=b'')
        return s.expect('(?:.*?' + PROMPT[BOX_CALL] + '){%d}' % n)

    def test_sp_all_in_one_frame_crlf(self):
        s = self.pair.connect('MD1TLA', BOX_CALL)
        s.send(('SP %s\r\nT208L crlf\r\none\r\ntwo\r\n/EX\r\n' % TO).encode(), eol=b'')
        s.expect(OK_LOCAL)
        # the lines of the text, whatever end of line the box stores for a CRLF terminal (state 8, DEV-BBS)
        self.assertEqual(self.body('T208L crlf').replace(b'\r\n', b'\r').replace(b'\n', b'\r')[:8], b'one\rtwo\r')
        self.assertEqual(self.pair.srv_state('MD1TLA', BOX_CALL), 1)
        s.disc()

    def test_sp_title_in_frame_text_later(self):
        """ SP and the title in one frame, the text in the next ones """
        s = self.pair.connect('MD1TLB', BOX_CALL)
        s.send(('SP %s\rT208L early\r' % TO).encode(), eol=b'')
        s.expect(TEXT_Q)
        s.send('later text')
        s.cmd('/EX', until=OK_LOCAL)
        self.assertEqual(self.body('T208L early')[:11], b'later text\r')
        s.disc()

    def test_two_commands_in_one_frame(self):
        s = self.pair.connect('MD1TLC', BOX_CALL)
        ans = self._answers(s, b'OP 5\rOP\r', 2)
        self.assertRegex(ans, '(?s)' + OP_SET + '.*' + OP_OFF, ans)
        s.disc()

    def test_lf_lines(self):
        s = self.pair.connect('MD1TLD', BOX_CALL)
        ans = self._answers(s, b'OP 5\nOP\n', 2)
        self.assertRegex(ans, '(?s)' + OP_SET + '.*' + OP_OFF, ans)
        s.disc()

    def test_half_line_waits_for_its_end(self):
        """ 'OP' and ' 5' + CR in two frames: one command OP 5, never OP alone (before: OP ran at once; in the
            real form the terminal may join both pieces into one frame) """
        s = self.pair.connect('MD1TLE', BOX_CALL)
        s.send(b'OP', eol=b'')
        s.send(b' 5\r', eol=b'')
        ans = s.expect(PROMPT[BOX_CALL])
        self.assertRegex(ans, OP_SET)
        self.assertNotRegex(ans, OP_OFF)
        s.disc()

    def test_one_line_per_frame(self):
        """ counter-check: as before """
        s = self.pair.connect('MD1TLF', BOX_CALL)
        self.assertRegex(s.cmd('OP 5'), OP_SET)
        self.assertRegex(s.cmd('OP'), OP_OFF)
        s.disc()

    def test_sp_dialog_line_by_line(self):
        """ counter-check: SP with the questions answered one by one, as before """
        s = self.pair.connect('MD1TLG', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send('T208L steps')
        s.expect(TEXT_Q)
        s.send('step text')
        s.cmd('/EX', until=OK_LOCAL)
        self.assertEqual(self.body('T208L steps')[:10], b'step text\r')
        s.disc()


class _UserLines(_Base):
    USERS = {'MD1TLH': _user(), 'MD1TLI': _user(), 'MD1TLJ': _user(), 'MD1TLK': _user()}

    def test_si_answer_in_one_frame(self):
        s = self.start('MD1TLH')
        s.send(b'//NAME Willi\r//QTH Wstadt\r//LOC JO42CC\r', eol=b'')
        self.stored('MD1TLH', Name='Willi', QTH='Wstadt', LOC='JO42CC')
        s.disc()

    def test_text_and_crlf_lines(self):
        """ QSO text in front stays text; CRLF lines; the last line without its end runs too (as before) """
        s = self.start('MD1TLI')
        s.send(b'hello there\r\n//QTH Xstadt\r\n//LOC JO43DD', eol=b'')
        self.stored('MD1TLI', QTH='Xstadt', LOC='JO43DD')
        s.disc()

    def test_one_line_per_frame(self):
        """ counter-check: one '//' line per frame, as before """
        s = self.start('MD1TLJ')
        self.line(s, '//QTH Ystadt', r': Ystadt\r')
        self.line(s, '//LOC JO44EE', r': JO44EE')
        self.stored('MD1TLJ', QTH='Ystadt', LOC='JO44EE')
        s.disc()

    def test_text_only_frame(self):
        """ counter-check: lines without '//' are QSO text - nothing stored, nothing answered """
        s = self.start('MD1TLK')
        s.send(b'QTH Zstadt\rLOC JO45FF\r', eol=b'')
        self.line(s, '//QTH Wort', r': Wort\r')
        got = self.stored('MD1TLK', QTH='Wort')
        self.assertEqual(got.get('LOC'), '')
        self.assertNotIn('Zstadt', s.rest() if hasattr(s, 'rest') else '')
        s.disc()


globals().update(form_classes(_BoxLines))
# delay: the PoPT terminal of the user side sends its own '//N' (station ID '?') into the test's lines - as in
# test_station_data_states_tw (CORE_FORMS) the user CLI is checked in mock and real
globals().update(form_classes(_UserLines, forms=('mock', 'real')))

if __name__ == '__main__':
    unittest.main()
