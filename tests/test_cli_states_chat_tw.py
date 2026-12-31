"""
TESTWACHE-207-M1 (standard test, every full run): CLI states 10 (ACHAT, APRS chat), 11 (TALK, talk mode) and 12
(BEACON text) seen by the user at the other end of a real link, in the three forms of tests/cli_states_harness.py
(mock-up = full duplex without TXD/T2, real AXIP over localhost with the smallest timings, AXIP with delay).
Per state: entry, input, exit, abort, another command, disconnect and connect again.

The measure is the handbook (CLI help, data/help/de), not today's code:
  achat.txt   "Öffnet den APRS-Chat ... Eingegebene Zeilen gehen als APRS-Nachricht hinaus. Im Chat: //H Hilfe,
              //EXIT oder //Q Chat verlassen, //ACHAT <call> [port] Ziel wechseln"
  talk.txt    "Ohne Text beginnt ein Gespräch: Jede Zeile geht an die Station, ihre Antworten erscheinen sofort.
              Ende mit /Q oder Strg-Z; nach 10 Minuten ohne Eingabe oder wenn die Station geht, endet es von
              selbst."  The 10 minutes are shortened in the test instance (S_PATCHES), the original value is
              checked against the handbook on its own.
  beacon.txt  "Eine neue Bake: BEACON <Port> <Min> <Ziel> [via ...], danach fragt PoPT nach dem Text (eine Zeile,
              höchstens 79 einfache Zeichen; leer bricht ab)." Writing needs SYS or beacon_sysop for a proven call.
The test instance S has no APRS service: a chat line then cannot go out - what counts here is the state (the line
is a message, never a command). Each test uses its own user call, so a session never carries over.
"""
import re
import time
import unittest

from cli_states_harness import PairCase, form_classes, NODE_CALL, PROMPT

TALK_IDLE_TEST = 40                 # s: TALK_IDLE of the test instance (handbook: 10 minutes); above every other wait
IDLE_END = ': no input'             # the end by idle time names its reason (the other ends must not be this one)
BEACON_RIGHT = ('MD1TBB', 'MD1TBC', 'MD1TBD', 'MD1TBE', 'MD1TBF')    # get beacon_sysop by the setup hook
ACHAT_USERS = ('MD1TAA', 'MD1TAB', 'MD1TAC', 'MD1TAD', 'MD1TAE', 'MD1TAF')


def grant_beacon_right(_cfg):
    """ setup hook of S: BEACON_RIGHT may write beacons without SYS (the function right is never in 'all') """
    from UserDB.rights_manager import set_custom_rights, set_rights_level
    for call in BEACON_RIGHT:
        err = set_custom_rights(call, ['all', 'beacon_sysop'], [])
        assert not err, (call, err)
    for call in ACHAT_USERS:            # ACHAT sends on the air: not in the level 'guest' of a new call
        err = set_rights_level(call, 'basic')
        assert not err, (call, err)


def _count(regex: str, text: str) -> int:
    return len(re.findall(regex, text))


class _Chat(PairCase):
    USERS = {c: {} for c in ACHAT_USERS + (
        'MD1TTA', 'MD1TTB', 'MD1TTC', 'MD1TTD', 'MD1TTE', 'MD1TTF', 'MD1TTG',     # TALK (pairs)
        'MD1TTH', 'MD1TTI', 'MD1TTJ', 'MD1TTK', 'MD1TTL',
        'MD1TBA') + BEACON_RIGHT}                                                 # BEACON
    S_PATCHES = {'cli.cli_commands.cli_cmd_tnn.TALK_IDLE': TALK_IDLE_TEST}
    S_CFG = {'hook': 'test_cli_states_chat_tw:grant_beacon_right'}

    def _state(self, call, want, t=None):
        return self.pair.wait_srv_state(call, want, NODE_CALL, t=t)

    # ================================================================ state 10: ACHAT
    def _achat(self, call):
        s = self.pair.connect(call, NODE_CALL)
        s.send('ACHAT MD2XYZ')
        # the whole entry: title, help line, the recent messages (a ' # ...' line) - then the chat waits
        s.expect(r'MD2XYZ[\s\S]*?\r # [^\r]*\r\r')
        self.assertEqual(self._state(call, 10), 10, '%s %r' % (self.pair.srv_clis(), s.rest()))
        return s

    def test_achat_enter_help_exit(self):
        """ entry: title with the target, state 10; //H shows the help; //Q leaves with exactly one prompt """
        s = self._achat('MD1TAA')
        help_text = s.cmd('//H', until=r'//WIDE[^\r]*\r')       # the help page names //WIDE, the entry does not
        self.assertRegex(help_text, r'//EXIT|//Q')
        self.assertEqual(self._state('MD1TAA', 10), 10)
        mark = len(s.all_text())
        s.send('//Q')
        back = s.expect(PROMPT[NODE_CALL])
        self.assertEqual(_count(PROMPT[NODE_CALL], s.all_text()[mark:]), 1, back)
        self.assertEqual(self._state('MD1TAA', 1), 1)
        self.assertIn('OP :', s.cmd('OP'))
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TAA'))

    def test_achat_exit_long_form(self):
        s = self._achat('MD1TAB')
        s.send('//EXIT')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self._state('MD1TAB', 1), 1)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TAB'))

    def test_achat_line_is_a_message_not_a_command(self):
        """ input: a plain line goes out as APRS message - 'OP' is not run as a command, the chat stays """
        s = self._achat('MD1TAC')
        mark = len(s.all_text())
        s.send('OP')
        self._message_out(s, 'OP')
        s.send('//H')
        s.expect(r'//WIDE[^\r]*\r')
        self.assertNotIn('OP :', s.all_text()[mark:])
        self.assertEqual(self._state('MD1TAC', 10), 10)
        s.send('//Q')
        s.expect(PROMPT[NODE_CALL])
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TAC'))

    def _message_out(self, s, text):
        """ the chat line went out as an APRS message: S shows it as '[<own>]>: <text>' (no prompt in the chat);
            in the test instance without an APRS service nothing comes - then the next line waits for nothing """
        if self.FORM != 'mock':
            s.expect(r'\]>: ' + re.escape(text) + r'\r')

    # KNOWN GCV-44/48 (state 10, TESTWACHE>PLAN-AUTOMATION-3): the lines of one frame become ONE message
    # ('[MD1TAF]>: hallo //Q') - //Q is not seen. achat.txt: 'Eingegebene Zeilen gehen als APRS-Nachricht hinaus'
    @unittest.expectedFailure
    def test_achat_lines_in_one_frame(self):
        s = self._achat('MD1TAF')
        s.send(b'hallo\r//Q\r', eol=b'')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self._state('MD1TAF', 1), 1)
        s.disc()

    def test_achat_switch_target(self):
        """ //ACHAT <call>: another target, still in the chat """
        s = self._achat('MD1TAD')
        s.send('//ACHAT MD3ABC')
        s.expect(r'MD3ABC')
        self.assertEqual(self._state('MD1TAD', 10), 10)
        s.send('//Q')
        s.expect(PROMPT[NODE_CALL])
        s.disc()

    def test_achat_disc_then_fresh(self):
        """ disconnect in the chat; the next link of the call starts in 0/1, not in the chat """
        s = self._achat('MD1TAE')
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone('MD1TAE'), self.pair.srv_clis())
        s2 = self.pair.connect('MD1TAE', NODE_CALL)
        self.assertEqual(self.pair.srv_state('MD1TAE', NODE_CALL), 1)
        self.assertIn('OP :', s2.cmd('OP'))
        s2.disc()
        self.assertTrue(self.pair.srv_gone('MD1TAE'))

    # ================================================================ state 11: TALK
    def _talk(self, a, b):
        sb = self.pair.connect(b, NODE_CALL)
        sa = self.pair.connect(a, NODE_CALL)
        sa.send('TALK ' + b)
        sa.expect(r'Talk with ' + b)
        sb.expect(r'Answer: TALK ' + a + r'[^\r]*\r' + PROMPT[NODE_CALL])   # B learns who talks to it (notice + prompt)
        self.assertEqual(self._state(a, 11), 11, '%s %r' % (self.pair.srv_clis(), sa.rest()))
        return sa, sb

    def test_talk_lines_and_q(self):
        """ every line goes to the partner; /Q ends with one prompt, then commands again """
        sa, sb = self._talk('MD1TTA', 'MD1TTB')
        sa.send('hallo partner')
        sb.expect(r'hallo partner')
        sa.send('OP')                               # in the talk a line is text for the partner, no command
        sb.expect(r'OP')
        self.assertNotIn('OP :', sa.rest())
        self.assertEqual(self._state('MD1TTA', 11), 11)
        mark = len(sa.all_text())
        sa.send('/Q')
        end = sa.expect(r'ended[^\r]*\r[^>]*' + PROMPT[NODE_CALL], t=TALK_IDLE_TEST / 4)
        self.assertNotIn(IDLE_END, end)
        self.assertEqual(_count(PROMPT[NODE_CALL], sa.all_text()[mark:]), 1, sa.all_text()[mark:])
        self.assertEqual(self._state('MD1TTA', 1), 1)
        self.assertIn('OP :', sa.cmd('OP'))
        sa.disc()
        sb.disc()
        self.assertTrue(self.pair.srv_gone('MD1TTA'))

    def test_talk_ctrl_z(self):
        sa, sb = self._talk('MD1TTC', 'MD1TTD')
        sa.send(b'\x1a')
        end = sa.expect(r'ended[^\r]*\r[^>]*' + PROMPT[NODE_CALL], t=TALK_IDLE_TEST / 4)
        self.assertNotIn(IDLE_END, end)
        self.assertEqual(self._state('MD1TTC', 1), 1)
        sa.disc()
        sb.disc()

    def test_talk_partner_answers_at_once(self):
        """ the partner's answer (TALK <a> <text>) appears at once, without a prompt of its own in the talk """
        sa, sb = self._talk('MD1TTE', 'MD1TTF')
        sb.send('TALK MD1TTE gruss zurueck')
        sa.expect(r'gruss zurueck')
        self.assertEqual(self._state('MD1TTE', 11), 11)
        sa.send('/Q')
        self.assertNotIn(IDLE_END, sa.expect(PROMPT[NODE_CALL], t=TALK_IDLE_TEST / 4))
        sa.disc()
        sb.disc()

    # KNOWN GCV-62 (TW207-M1-F1, mock, real and delay): the talk mode notices the gone partner only at the next own
    # line (cli_cmd_tnn.talk_state); handbook talk.txt: 'wenn die Station geht, endet es von selbst'. Fix 52a0b8b23
    # (fix/auto-r83-talk-end): after its pick this test is green - take the expectedFailure out then
    @unittest.expectedFailure
    def test_talk_partner_goes_ends_by_itself(self):
        """ handbook: 'wenn die Station geht, endet es von selbst' - without a line of the user """
        sa, sb = self._talk('MD1TTG', 'MD1TTH')
        sb.disc()
        self.assertTrue(self.pair.srv_gone('MD1TTH'))
        end = sa.expect(r'ended[^\r]*\r[^>]*' + PROMPT[NODE_CALL], t=TALK_IDLE_TEST / 2,
                        msg='talk did not end when the partner went')
        self.assertNotIn(IDLE_END, end)
        self.assertEqual(self._state('MD1TTG', 1), 1)
        sa.disc()

    def test_talk_idle_ends_by_itself(self):
        """ handbook: ends without input after the idle time (test instance: TALK_IDLE_TEST s) """
        sa, sb = self._talk('MD1TTI', 'MD1TTJ')
        t0 = time.monotonic()
        end = sa.expect(r'ended[^\r]*\r[^>]*' + PROMPT[NODE_CALL], t=TALK_IDLE_TEST + 20)
        self.assertIn(IDLE_END, end)
        self.assertGreaterEqual(time.monotonic() - t0, TALK_IDLE_TEST - 1)
        self.assertEqual(self._state('MD1TTI', 1), 1)
        self.assertIn('OP :', sa.cmd('OP'))
        sa.disc()
        sb.disc()

    def test_talk_disc_then_fresh(self):
        """ the talking user leaves; the next link starts in 0/1; the partner keeps its session """
        sa, sb = self._talk('MD1TTK', 'MD1TTL')
        sa.disc()
        # both ends of the old link gone first: a PoPT terminal (real/delay) else takes the next SSID (MD1TTK-1)
        self.assertTrue(sa.wait_gone(), 'old link of the user side still there')
        self.assertTrue(self.pair.srv_gone('MD1TTK'), self.pair.srv_clis())
        self.assertIn('OP :', sb.cmd('OP'))
        sa2 = self.pair.connect('MD1TTK', NODE_CALL)
        # the new link: wait for its CLI (the old one may still be in the list a moment on a slow host)
        self.assertEqual(self._state('MD1TTK', 1), 1, self.pair.srv_clis())
        sa2.disc()
        sb.disc()

    # ================================================================ state 12: BEACON text
    def _beacon_ask(self, call):
        s = self.pair.connect(call, NODE_CALL)
        s.send('BEACON 0 30 BEACON')
        # the question names the limit (one line, at most 79 characters) and ends with the prompt
        s.expect(r'79[^\r]*\r[^>]*' + PROMPT[NODE_CALL])
        self.assertEqual(self._state(call, 12), 12, '%s %r' % (self.pair.srv_clis(), s.rest()))
        return s

    def test_beacon_without_right_no_text_state(self):
        """ without SYS / beacon_sysop: refused, never the text question """
        s = self.pair.connect('MD1TBA', NODE_CALL)
        ans = s.cmd('BEACON 0 30 BEACON')
        self.assertIn('beacon_sysop', ans)
        self.assertEqual(self.pair.srv_state('MD1TBA', NODE_CALL), 1)
        s.disc()

    def test_beacon_text_creates(self):
        """ entry, input: the next line is the text; the beacon is there, one prompt, back in 1 """
        s = self._beacon_ask(BEACON_RIGHT[0])
        mark = len(s.all_text())
        s.send('T207 Bake MD1TBB')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(_count(PROMPT[NODE_CALL], s.all_text()[mark:]), 1, s.all_text()[mark:])
        self.assertEqual(self._state(BEACON_RIGHT[0], 1), 1)
        listing = s.cmd('BEACON')
        self.assertIn('T207 Bake MD1TBB', listing)
        s.disc()

    def test_beacon_empty_line_aborts(self):
        """ handbook: 'leer bricht ab' - nothing made, back in 1 """
        s = self._beacon_ask(BEACON_RIGHT[1])
        s.send('')
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self._state(BEACON_RIGHT[1], 1), 1)
        self.assertNotIn('T207 leer', s.cmd('BEACON'))
        s.disc()

    def test_beacon_too_long_refused(self):
        """ more than 79 characters: refused, no beacon, back in 1 """
        s = self._beacon_ask(BEACON_RIGHT[2])
        s.send('L' * 80)
        s.expect(PROMPT[NODE_CALL])
        self.assertEqual(self._state(BEACON_RIGHT[2], 1), 1)
        self.assertNotIn('L' * 80, s.cmd('BEACON'))
        s.disc()

    def test_beacon_command_word_is_the_text(self):
        """ another command in the state: the line is the beacon text (one line), never run as a command """
        s = self._beacon_ask(BEACON_RIGHT[3])
        mark = len(s.all_text())
        s.send('OP')
        s.expect(PROMPT[NODE_CALL])
        self.assertNotIn('OP :', s.all_text()[mark:])
        self.assertEqual(self._state(BEACON_RIGHT[3], 1), 1)
        s.disc()

    def test_beacon_disc_in_text_state_then_fresh(self):
        """ disconnect while PoPT waits for the text: nothing made; the next link starts in 0/1 """
        s = self._beacon_ask(BEACON_RIGHT[4])
        s.disc()
        self.assertTrue(s.wait_gone())
        self.assertTrue(self.pair.srv_gone(BEACON_RIGHT[4]), self.pair.srv_clis())
        s2 = self.pair.connect(BEACON_RIGHT[4], NODE_CALL)
        self.assertEqual(self.pair.srv_state(BEACON_RIGHT[4], NODE_CALL), 1)
        self.assertIn('OP :', s2.cmd('OP'))
        s2.disc()


class TalkIdleHandbookTest(unittest.TestCase):
    """ the original idle time of the talk mode against the handbook (talk.txt: 'nach 10 Minuten ohne Eingabe') """

    def test_ten_minutes(self):
        import cli  # noqa: F401  (import order)
        from cli.cli_commands import cli_cmd_tnn
        self.assertEqual(cli_cmd_tnn.TALK_IDLE, 10 * 60)

    def test_beacon_text_limit(self):
        import cli  # noqa: F401
        from cli.cli_commands import cli_cmd_beacon
        self.assertEqual(cli_cmd_beacon.TEXT_MAX, 79)


globals().update(form_classes(_Chat))

if __name__ == '__main__':
    unittest.main()
