"""
GCV-67 (KOORDINATION>CORE-290, doc/protokolle/zeilenende.md rule 4): a CR LF (or LF CR) cut by the frame border
is ONE line end in every state of a CLI - the line runs at its CR, the LF that starts the next frame is dropped
(cliMain.cli_exec, fnc/line_end.eol_border). Before, it was an empty line of its own: one more Return at the side
stop (a page skipped), an empty title (the mail annulled) or empty lines in a mail.
Counter-checks: CR CR stays an empty line (rule 3), one Return per frame pages once, LF CR in one frame as before.
Form mock (a frame is a frame there; the PoPT terminal of the real form joins frames).
"""
import time
import unittest

from cli_states_harness import PairCase, form_classes, NODE_CALL, BOX_CALL, OP_PROMPT, PROMPT
from fnc.line_end import eol_border
from test_cli_states_bbs_tw import _Bbs, TO, OK_LOCAL, TEXT_Q
from test_cli_states_paging_tw import ANY_OP

N = 5


class TestBorder(unittest.TestCase):

    def run_frames(self, *frames):
        state, out = None, []
        for f in frames:
            data, state = eol_border(state, f)
            out.append(data)
        return out

    def test_partner_dropped(self):
        self.assertEqual(self.run_frames(b'a\r', b'\nb\r'), [b'a\r', b'b\r'])
        self.assertEqual(self.run_frames(b'a\n', b'\rb\n'), [b'a\n', b'b\n'])
        self.assertEqual(self.run_frames(b'\r', b'\n'), [b'\r', b''])

    def test_empty_line_stays(self):
        self.assertEqual(self.run_frames(b'a\r', b'\rb\r'), [b'a\r', b'\rb\r'])     # CR CR: rule 3
        self.assertEqual(self.run_frames(b'a\r\n', b'\nb\r'), [b'a\r\n', b'\nb\r'])  # CR LF was whole
        self.assertEqual(self.run_frames(b'a\r', b'x\nb'), [b'a\r', b'x\nb'])        # only right at the start
        self.assertEqual(self.run_frames(b'a\r', b'', b'\nb'), [b'a\r', b'', b'b'])  # an empty piece keeps it


class _Border(PairCase):
    USERS = {'MD1TXA': {'op': N}, 'MD1TXB': {'op': N}, 'MD1TXC': {}, 'MD1TXD': {}}
    USERS[TO] = {}
    stored = _Bbs.stored
    body = _Bbs.body

    def _at_stop(self, call):
        s = self.pair.connect(call, NODE_CALL)
        s.send('HELP ALL')
        s.expect(OP_PROMPT)
        return s

    def _quiet(self, s, wait=2.0) -> str:
        time.sleep(wait)                      # mock-up on one host: a page would be here long before
        return s.rest()

    def test_return_cut_by_the_frame_border_one_page(self):
        s = self._at_stop('MD1TXA')
        s.send(b'\r', eol=b'')
        s.expect(ANY_OP)
        s.send(b'\n', eol=b'')               # the LF of the CR LF before: no Return of its own
        self.assertNotRegex(self._quiet(s), ANY_OP)
        s.send('A')
        s.expect(PROMPT[NODE_CALL])
        s.disc()

    def test_return_per_frame(self):
        """ counter-check: CR, then CR again (rule 3: two Returns) - the second one pages too """
        s = self._at_stop('MD1TXB')
        s.send(b'\r', eol=b'')
        s.expect(ANY_OP)
        s.send(b'\r', eol=b'')
        s.expect(ANY_OP)
        s.send('A')
        s.expect(PROMPT[NODE_CALL])
        s.disc()

    def test_sp_with_crlf_cut_by_frames(self):
        s = self.pair.connect('MD1TXC', BOX_CALL)
        s.send(('SP %s\r' % TO).encode(), eol=b'')
        s.send(b'\nT67B border\r', eol=b'')
        s.expect(TEXT_Q)
        s.send(b'\none\r', eol=b'')
        s.send(b'\n\r', eol=b'')              # LF of the CR LF before, then an empty line (CR)
        s.send(b'two\r', eol=b'')
        s.send(b'\n/EX\r', eol=b'')
        s.expect(OK_LOCAL)
        self.assertEqual(self.body('T67B border').replace(b'\r\n', b'\r').replace(b'\n', b'\r')[:9], b'one\r\rtwo\r')
        s.disc()

    def test_sp_lfcr_in_one_frame(self):
        """ counter-check: line ends inside a frame as before """
        s = self.pair.connect('MD1TXD', BOX_CALL)
        s.send(('SP %s\rT67B inside\rone\rtwo\r/EX\r' % TO).encode(), eol=b'')
        s.expect(OK_LOCAL)
        self.assertEqual(self.body('T67B inside')[:8], b'one\rtwo\r')
        s.disc()


# mock only: the PoPT terminal of the real form joins frames and sends no bare LF frame - here a frame is a frame
globals().update(form_classes(_Border, forms=('mock',)))

if __name__ == '__main__':
    unittest.main()
