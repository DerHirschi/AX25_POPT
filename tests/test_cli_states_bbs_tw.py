"""
TESTWACHE-207 (standard test, every full run): CLI state 8 of the box, writing a mail (SP, SB, S), seen by the
user at the other end of a real link, in the three forms of tests/cli_states_harness.py. Help data/help/de sp.txt
/ sb.txt / s.txt: "Danach fragt PoPT nach dem Titel (leerer Titel bricht ab) und dem Text. Den Text mit /EX oder
Strg-Z in einer eigenen Zeile beenden." /ABORT (cliBOX/bbs_submit.is_abort, like FBB) throws the mail away. What
is stored is read in S itself (hook box_mails): subject and text exactly as typed (the mail footer of PoPT behind
the text, bbs_footer_out), nothing half stored when the link ends while writing.
"""
import binascii
import re
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, PROMPT

TO = 'MD1TBZ'
TITLE_Q = r'Title of message to [^\r]*:\r'
TEXT_Q = r'Enter text \.\.\. \(End with /EX or Ctrl-Z\):\r'
OK_LOCAL = r'Ok\. Message to address [^\r]* remains local\.[^>]*' + PROMPT[BOX_CALL]
CTRL_Z = b'\x1a'


def box_mails(core, marker: str) -> list:
    """ hook in S: the stored mails (in and out tables) whose subject contains marker, bytes as hex """
    db = core.get_bbs().get_db()
    out = []
    for table in ('pms_in_msg', 'pms_out_msg'):
        cols = [r[1] for r in db._send_query("SELECT * FROM pragma_table_info('%s')" % table)]
        for row in db._send_query('SELECT * FROM %s' % table) or []:
            d = dict(zip(cols, row))
            subj = d.get('subject')
            subj_b = subj if isinstance(subj, (bytes, bytearray)) else str(subj or '').encode('utf-8')
            if marker.encode('utf-8') not in subj_b and marker.encode('latin-1', 'ignore') not in subj_b:
                continue
            out.append({'table': table,
                        **{k: ('hex:' + binascii.hexlify(v).decode()) if isinstance(v, (bytes, bytearray)) else v
                           for k, v in d.items() if k in ('subject', 'msg', 'to_call', 'from_call', 'typ',
                                                          'message_type', 'size')}})
    return out


def _b(v):
    """ stored value as bytes: hex of a bytes column; a str subject holds one char per byte (subject_from_bytes) """
    if isinstance(v, str) and v.startswith('hex:'):
        return binascii.unhexlify(v[4:])
    if isinstance(v, str):
        try:
            return v.encode('latin-1')
        except UnicodeEncodeError:
            return v.encode('utf-8')
    return bytes(v or b'')


class _Bbs(PairCase):
    USERS = dict({'MD1TB%s' % c: {} for c in 'ABCDEFGHIJKLMNOPQRS'},
                 MD1TBU={'attrs': {'Encoding': 'UTF-8'}}, MD1TBV={'attrs': {'Encoding': 'CP437'}},
                 MD1TBW={'attrs': {'Encoding': 'LATIN-1'}}, MD1TBZ={})

    def stored(self, marker: str, table: str = 'pms_in_msg', enc: str = 'utf-8') -> list:
        """ the mails in table whose subject is exactly marker (in enc) """
        return [m for m in self.pair.hook('test_cli_states_bbs_tw:box_mails', marker=marker.split(' ')[0] + ' ')
                if m['table'] == table and _b(m['subject']) == marker.encode(enc)]

    def assert_none_stored(self, marker: str):
        got = [m for m in self.pair.hook('test_cli_states_bbs_tw:box_mails', marker=marker.split(' ')[0] + ' ')
               if _b(m['subject']) == marker.encode()]
        self.assertEqual(got, [], 'mail stored: %r' % got)

    def body(self, marker: str, enc: str = 'utf-8') -> bytes:
        got = self.stored(marker, enc=enc)
        self.assertEqual(len(got), 1, got)
        return _b(got[0]['msg'])

    def write(self, s, cmd: str, title, lines, end=b'/EX'):
        s.send(cmd)
        s.expect(TITLE_Q)
        s.send(title)
        s.expect(TEXT_Q)
        for ln in lines:
            s.send(ln)
        return s.cmd(end, until=OK_LOCAL + '|' + PROMPT[BOX_CALL])

    # ---- SP / SB / S, ends
    def test_sp_multiline_ex(self):
        s = self.pair.connect('MD1TBA', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 sp ex', ['line one', 'line two', '', 'line four'])
        self.assertRegex(ans, OK_LOCAL)
        self.assertEqual(self.pair.srv_state('MD1TBA', BOX_CALL), 1)
        self.assertTrue(self.body('T207 sp ex').startswith(b'line one\rline two\r\rline four\r'))
        m = self.stored('T207 sp ex')[0]
        self.assertEqual(_b(m['subject']), b'T207 sp ex')
        s.disc()

    def test_sp_ctrl_z(self):
        s = self.pair.connect('MD1TBB', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 sp ctrlz', ['zeile a', 'zeile b'], end=CTRL_Z)
        self.assertRegex(ans, OK_LOCAL)
        self.assertTrue(self.body('T207 sp ctrlz').startswith(b'zeile a\rzeile b\r'))
        self.assertNotIn(CTRL_Z, self.body('T207 sp ctrlz'))
        s.disc()

    def test_ex_lower_case_and_blanks(self):
        s = self.pair.connect('MD1TBC', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 sp ex lower', ['text'], end=b' /ex ')
        self.assertRegex(ans, OK_LOCAL)
        self.assertTrue(self.body('T207 sp ex lower').startswith(b'text\r'))
        s.disc()

    def test_sb_bulletin(self):
        s = self.pair.connect('MD1TBD', BOX_CALL)
        ans = self.write(s, 'SB TEST', 'T207 sb', ['bulletin text'])
        self.assertRegex(ans, r'Ok\.[^>]*' + PROMPT[BOX_CALL])
        got = self.stored('T207 sb')
        self.assertEqual(len(got), 1, self.pair.hook('test_cli_states_bbs_tw:box_mails', marker='T207 '))
        self.assertTrue(_b(got[0]['msg']).startswith(b'bulletin text\r'), got)
        s.disc()

    def test_s_personal_and_bulletin(self):
        s = self.pair.connect('MD1TBE', BOX_CALL)
        self.assertRegex(self.write(s, 'S ' + TO, 'T207 s pn', ['pn text']), OK_LOCAL)
        self.assertTrue(self.body('T207 s pn').startswith(b'pn text\r'))
        self.assertRegex(self.write(s, 'S TEST', 'T207 s bl', ['bl text']), r'Ok\.[^>]*' + PROMPT[BOX_CALL])
        self.assertEqual(len(self.stored('T207 s bl')), 1)
        s.disc()

    # ---- abort, empty
    def test_empty_title_aborts(self):
        s = self.pair.connect('MD1TBF', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        ans = s.cmd('')
        self.assertNotRegex(ans, TEXT_Q)
        self.assertEqual(self.pair.srv_state('MD1TBF', BOX_CALL), 1)
        # the next lines are commands again
        self.assertRegex(s.cmd('OP'), 'OP :')
        s.disc()

    def test_abort_in_text(self):
        s = self.pair.connect('MD1TBG', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 abort', ['text that goes'], end=b'/ABORT')
        self.assertNotRegex(ans, r'Ok\.')
        self.assertEqual(self.pair.srv_state('MD1TBG', BOX_CALL), 1)
        self.assert_none_stored('T207 abort')
        self.assertRegex(s.cmd('OP'), 'OP :')
        s.disc()

    def test_abort_as_title(self):
        s = self.pair.connect('MD1TBH', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        ans = s.cmd('/ABORT')
        self.assertNotRegex(ans, TEXT_Q)
        self.assertEqual(self.pair.srv_state('MD1TBH', BOX_CALL), 1)
        s.disc()

    def test_empty_text(self):
        """ title, then /EX at once: the help says nothing - the mail is stored with the footer only """
        s = self.pair.connect('MD1TBI', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 empty', [])
        self.assertEqual(self.pair.srv_state('MD1TBI', BOX_CALL), 1)
        got = self.stored('T207 empty')
        self.assertRegex(ans, r'Ok\.', 'empty text refused: %r' % ans)
        if re.search(r'Ok\.', ans):
            self.assertEqual(len(got), 1, got)
        else:
            self.assertEqual(got, [])
        s.disc()

    # ---- other command inside the text stays text
    def test_command_line_is_text(self):
        s = self.pair.connect('MD1TBJ', BOX_CALL)
        ans = self.write(s, 'SP ' + TO, 'T207 cmdtext', ['L', 'OP 5', 'Q', 'C MD1TBZ'])
        self.assertRegex(ans, OK_LOCAL)
        self.assertNotIn('OP :', ans)
        self.assertTrue(self.body('T207 cmdtext').startswith(b'L\rOP 5\rQ\rC MD1TBZ\r'))
        self.assertIsNotNone(s.l3(), 'Q in the text ended the link')
        s.disc()

    # ---- charset
    def _umlaut(self, call, enc):
        title, lines = 'T207 Grüße %s' % enc, ['äöü ÄÖÜ ß', 'Straße Öfen']
        s = self.pair.connect(call, BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send(title.encode(enc), eol=b'\r')
        s.expect(TEXT_Q)
        for ln in lines:
            s.send(ln.encode(enc), eol=b'\r')
        self.assertRegex(s.cmd('/EX', until=OK_LOCAL + '|' + PROMPT[BOX_CALL]), OK_LOCAL)
        body = self.body(title, enc=enc)
        self.assertTrue(body.startswith(('\r'.join(lines) + '\r').encode(enc)), body)
        s.disc()

    def test_umlauts_utf8(self):
        self._umlaut('MD1TBU', 'utf-8')

    def test_umlauts_cp437(self):
        self._umlaut('MD1TBV', 'cp437')

    def test_umlauts_latin1(self):
        self._umlaut('MD1TBW', 'latin-1')

    # ---- long
    def test_long_mail(self):
        lines = ['T207 long line %03d ' % i + 'x' * 50 for i in range(200)]
        s = self.pair.connect('MD1TBK', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send('T207 long')
        s.expect(TEXT_Q)
        s.send(('\r'.join(lines) + '\r').encode(), eol=b'')
        self.assertRegex(s.cmd('/EX', until=OK_LOCAL + '|' + PROMPT[BOX_CALL], t=90), OK_LOCAL)
        body = self.body('T207 long')
        self.assertTrue(body.startswith(('\r'.join(lines) + '\r').encode()), len(body))
        s.disc()

    # ---- link ends while writing
    def test_disc_while_writing_nothing_stored(self):
        s = self.pair.connect('MD1TBL', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send('T207 half')
        s.expect(TEXT_Q)
        s.send('first line')
        s.send('second line')
        self.assertEqual(self.pair.srv_state('MD1TBL', BOX_CALL), 8)
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone('MD1TBL'), self.pair.srv_clis())
        self.assert_none_stored('T207 half')
        s2 = self.pair.connect('MD1TBL', BOX_CALL)
        self.assertEqual(self.pair.srv_state('MD1TBL', BOX_CALL), 1)
        self.assertRegex(s2.cmd('OP'), 'OP :')
        s2.disc()
        self.assert_none_stored('T207 half')

    def test_disc_at_title_then_clean(self):
        s = self.pair.connect('MD1TBM', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TBM'))
        s2 = self.pair.connect('MD1TBM', BOX_CALL)
        ans = s2.cmd('T207 not a title')
        self.assertNotRegex(ans, TEXT_Q)
        self.assertEqual(self.pair.srv_state('MD1TBM', BOX_CALL), 1)
        s2.disc()

    # ---- hard case: typed ahead, one frame
    def test_typed_ahead_no_wait(self):
        """ SP, title, text and /EX sent at once behind each other (the user does not wait for the questions) """
        s = self.pair.connect('MD1TBN', BOX_CALL)
        for ln in ('SP ' + TO, 'T207 ahead', 'ahead one', 'ahead two', '/EX'):
            s.send(ln)
        s.expect(OK_LOCAL)
        self.assertTrue(self.body('T207 ahead').startswith(b'ahead one\rahead two\r'))
        self.assertEqual(self.pair.srv_state('MD1TBN', BOX_CALL), 1)
        s.disc()

    @unittest.expectedFailure   # KNOWN GCV-44 (B207-4): box state 1 joins the lines of one frame
    def test_all_in_one_frame(self):
        s = self.pair.connect('MD1TBO', BOX_CALL)
        s.send(('SP %s\rT207 oneframe\rone\rtwo\r/EX\r' % TO).encode(), eol=b'')
        s.expect(OK_LOCAL)
        self.assertTrue(self.body('T207 oneframe').startswith(b'one\rtwo\r'))
        s.disc()

    def test_ex_in_frame_of_last_line(self):
        s = self.pair.connect('MD1TBP', BOX_CALL)
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send('T207 exframe')
        s.expect(TEXT_Q)
        s.send(b'one\rtwo\r/EX\r', eol=b'')
        s.expect(OK_LOCAL)
        self.assertTrue(self.body('T207 exframe').startswith(b'one\rtwo\r'))
        s.disc()

    @unittest.expectedFailure   # KNOWN GCV-44 (B207-4): box state 1 joins the lines of one frame
    def test_text_before_title_question(self):
        """ the title comes in the same frame as SP (before the question is out) """
        s = self.pair.connect('MD1TBQ', BOX_CALL)
        s.send(('SP %s\rT207 early\r' % TO).encode(), eol=b'')
        s.expect(TITLE_Q)
        s.expect(TEXT_Q)
        s.send('early text')
        s.send('/EX')
        s.expect(OK_LOCAL)
        self.assertTrue(self.body('T207 early').startswith(b'early text\r'))
        s.disc()

    # ---- node way
    def test_via_node_sp(self):
        s = self.pair.via_node('MD1TBR')
        self.assertRegex(self.write(s, 'SP ' + TO, 'T207 via node', ['node line']), OK_LOCAL)
        self.assertTrue(self.body('T207 via node').startswith(b'node line\r'))
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TBR'))

    def test_via_node_disc_while_writing(self):
        s = self.pair.via_node('MD1TBS')
        s.send('SP ' + TO)
        s.expect(TITLE_Q)
        s.send('T207 node half')
        s.expect(TEXT_Q)
        s.send('half line')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TBS'), self.pair.srv_clis())
        self.assert_none_stored('T207 node half')


globals().update(form_classes(_Bbs, forms=('mock',)))   # real / delay: test_cli_states_bbs_forms_tw

if __name__ == '__main__':
    unittest.main()
