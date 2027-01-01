"""
TESTWACHE-207 M2 (standard test, every full run; KOORDINATION>PRP-156): CLI states 30 (file area FS), 21 (game
lobby), 20 (game table) and 50 (SYS login, BayCom method) seen by the user at the other end of a real link, in the
forms of tests/cli_states_harness.py. Per state: entry, input, exit, cancel, another command, disconnect and a new
connect. The yardstick is the manual (doc/AX25_PoPT.odt) and the CLI help (data/help/de), not the code:

- FS: manual "Dateiübertragung > Dateibereich (FS)" and CLI reference "Dateien"; help fs.txt. Prompt "FS:/ordner>",
  DIR, CD, QUIT / EXIT leave, //<befehl> runs a normal CLI command, FS <befehl> without the mode. Right FS: basic
  and extended, guests not ("basic, nicht BOX"). PUT: after "Ready ..." the file has to start within 120 s
  (the value is checked against the manual, the test instance waits 3 s).
- Games: CLI reference "Spiele"; help game.txt (with @sub LOBBY). GAME leads into the lobby, EXIT leaves the
  table, the lobby too (help, LOBBY), //<cmd> runs a CLI command at the table and in the lobby. "Reißt die
  Verbindung ab, bleibt Ihr Platz 10 min frei"; GAME leads back.
- SYS: CLI reference "SYS (SY)", "SYS-Login: Ablauf und Anzeige", "Login-Wartezeit und Regeln je Dienst"; help
  sys.txt. Five positions of the password, the answer may carry other characters before and after, PoPT does not
  say whether it was right; LOGOUT ends the sysop status. From the 5th failed try of a call PoPT does not compare
  for 30 s (doubling up to 1 h), silently: the station still gets its query.
Forms: mock (the hard case), real and delay (tests/cli_states_harness.py).
The state numbers (20/21/30/50) are those of the plan TESTWACHE>KOORDINATION-455. Each test has its own user call,
so a session never carries over. The SYS password is made up here, in the test only.
"""
import ast
import os
import re
import time
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL, PROMPT, SRC

PW = 'Qx7tE3mz9Kp2'                 # the SYS password of the test users (made up, test only)
GRANT_WAIT_TEST = 3                 # PUT: seconds the test instance waits for the file (manual: 120)
FS_PROMPT = r'FS:/[^\r>]*>'
LOBBY_END = r'={20,}\r'             # the lobby picture ends with its lower rule
# leaving the lobby / a table: the line of the game server, then the prompt (a //cmd in the lobby leaves a prompt
# of its own behind, so EXIT waits for its own line)
LEFT = r'(?i)(?:left the lobby|lobby verlassen|left table|tisch \d+ verlassen)[^\r]*\r'
SYS_QUERY = r'(\d+) (\d+) (\d+) (\d+) (\d+)\r'
SYSOP_ONLY = 'DUMP'                 # CLI reference "Sysop und Diagnose": only after the SYS login
REFUSED = r'Invalid command|Ungültig|unbekannt|Unknown'
FILES = {'liesmich.txt': 'hallo\n', 'karten/jo40.txt': 'karte\n'}


def _basic():
    return {'attrs': {'rights': 'basic'}}


def _sysop():
    return {'attrs': {'rights': 'admin', 'auth_password': PW}}


def sys_answer(query: str, pw: str = PW) -> str:
    """ the five characters at the given positions (1 = first), hidden between other characters """
    nums = re.findall(SYS_QUERY, query)[-1]
    return 'k3' + ''.join(pw[int(n) - 1] for n in nums) + 'w9'


def wrong_answer(query: str) -> str:
    """ five characters that are not the asked ones (the password has no 'Z' and no '0') """
    return 'ZZ0ZZ'


FS_USERS = {'MD1TFA': _basic(), 'MD1TFB': _basic(), 'MD1TFC': _basic(), 'MD1TFD': _basic(),
            'MD1TFE': _basic(), 'MD1TFF': {}, 'MD1TFH': _sysop(), 'MD1TFI': _basic()}
GAME_USERS = {'MD1TGA': {}, 'MD1TGB': {}, 'MD1TGC': {}, 'MD1TGD': {}, 'MD1TGE': {}, 'MD1TGF': {}, 'MD1TGG': {}}
SYS_USERS = {'MD1TSA': _sysop(), 'MD1TSB': _sysop(), 'MD1TSC': _sysop(), 'MD1TSD': _sysop(), 'MD1TSE': {},
             'MD1TSF': _sysop(), 'MD1TSG': _sysop(), 'MD1TSH': _sysop()}


class _FsTests:
    """ state 30 (mixed into _M2: one pair per form for all three parts, the start of S costs the most) """

    def fs(self, s):
        out = s.cmd('FS', until=FS_PROMPT)
        self.assertEqual(self.pair.srv_state(s.own, NODE_CALL), 30)
        return out

    def test_enter_dir_cd_quit(self):
        s = self.pair.connect('MD1TFA', NODE_CALL)
        self.assertRegex(self.fs(s), r'FS:/>')
        listing = s.cmd('DIR', until=FS_PROMPT)
        self.assertIn('liesmich.txt', listing)
        self.assertIn('karten', listing)
        self.assertRegex(s.cmd('CD karten', until=FS_PROMPT), r'FS:/karten>')
        self.assertIn('jo40.txt', s.cmd('DIR', until=FS_PROMPT))
        self.assertRegex(s.cmd('CD ..', until=FS_PROMPT), r'FS:/>')
        s.cmd('CD karten', until=FS_PROMPT)
        self.assertRegex(s.cmd('CD /', until=FS_PROMPT), r'FS:/>')
        left = s.cmd('QUIT', until=PROMPT[NODE_CALL])
        self.assertNotRegex(left, FS_PROMPT)
        self.assertEqual(self.pair.srv_state('MD1TFA', NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_exit_leaves_too(self):
        s = self.pair.connect('MD1TFB', NODE_CALL)
        self.fs(s)
        s.cmd('EXIT', until=PROMPT[NODE_CALL])
        self.assertEqual(self.pair.srv_state('MD1TFB', NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_slash_command_and_other_line(self):
        """ //OP runs the CLI command, the mode stays; a CLI command without // is no FS command: the mode
        stays (what is answered the manual does not say) """
        s = self.pair.connect('MD1TFC', NODE_CALL)
        self.fs(s)
        ans = s.cmd('//OP', until=FS_PROMPT)
        self.assertIn('OP :', ans)
        self.assertEqual(self.pair.srv_state('MD1TFC', NODE_CALL), 30)
        s.cmd('MH', until=FS_PROMPT)
        self.assertEqual(self.pair.srv_state('MD1TFC', NODE_CALL), 30)
        s.cmd('QUIT', until=PROMPT[NODE_CALL])
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_single_command_without_mode(self):
        s = self.pair.connect('MD1TFD', NODE_CALL)
        ans = s.cmd('FS DIR', until=PROMPT[NODE_CALL])
        self.assertIn('liesmich.txt', ans)
        self.assertNotRegex(ans, FS_PROMPT)
        self.assertEqual(self.pair.srv_state('MD1TFD', NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_disconnect_in_fs_and_new_connect(self):
        """ the mode belongs to the link: a new connect starts at the normal prompt, FS works again """
        s = self.pair.connect('MD1TFE', NODE_CALL)
        self.fs(s)
        s.cmd('CD karten', until=FS_PROMPT)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TFE'), 'S kept the session after the disconnect in FS')
        s2 = self.pair.connect('MD1TFE', NODE_CALL)
        self.assertNotRegex(s2.ctext, FS_PROMPT)
        self.assertEqual(self.pair.srv_state('MD1TFE', NODE_CALL), 1)
        self.assertRegex(self.fs(s2), r'FS:/>')
        s2.cmd('QUIT', until=PROMPT[NODE_CALL])
        s2.send('Q')
        self.assertTrue(s2.wait_gone())

    def test_guest_has_no_fs(self):
        """ "Gäste haben es ab Werk nicht": no FS prompt, the session stays in the command state """
        s = self.pair.connect('MD1TFF', NODE_CALL)
        ans = s.cmd('FS', until=PROMPT[NODE_CALL])
        self.assertNotRegex(ans, FS_PROMPT)
        self.assertEqual(self.pair.srv_state('MD1TFF', NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_box_has_no_fs(self):
        """ CLI reference: FS "(basic, nicht BOX)" """
        s = self.pair.connect('MD1TFI', BOX_CALL)
        ans = s.cmd('FS', until=PROMPT[BOX_CALL])
        self.assertNotRegex(ans, FS_PROMPT)
        self.assertNotEqual(self.pair.srv_state('MD1TFI', BOX_CALL), 30)
        s.cmd('Q', until=r'\r')
        self.assertTrue(s.wait_gone())

    def test_put_waits_its_time_then_fs_goes_on(self):
        """ PUT after the SYS login: 'Ready', the file has to start within the time (here 3 s); none comes - no
        upload waits, the mode goes on """
        s = self.pair.connect('MD1TFH', NODE_CALL)
        q = s.cmd('SYS', until=SYS_QUERY)
        s.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.fs(s)
        ready = s.cmd('PUT probe.txt', until=FS_PROMPT)
        self.assertRegex(ready, r'(?i)ready')
        self.assertIn(str(GRANT_WAIT_TEST), ready, 'the time named after Ready')
        time.sleep(GRANT_WAIT_TEST + 1.5)  # the time limit itself is what is tested: no text marks its end
        self.assertNotIn('probe.txt', s.cmd('UPL', until=FS_PROMPT))
        self.assertEqual(self.pair.srv_state('MD1TFH', NODE_CALL), 30)
        self.assertIn('liesmich.txt', s.cmd('DIR', until=FS_PROMPT))
        s.cmd('QUIT', until=PROMPT[NODE_CALL])
        s.send('Q')
        self.assertTrue(s.wait_gone())


class TestFsPutTimeHandbook(unittest.TestCase):
    """ the original wait of the core against the manual ("innerhalb von 120 s"), read from the source """
    def test_grant_wait_is_120_s(self):
        path = os.path.join(SRC, 'ax25', 'ax25_ft', 'share_upload.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        values = [n.value.value for n in tree.body if isinstance(n, ast.Assign) and
                  any(getattr(t, 'id', '') == 'GRANT_WAIT_S' for t in n.targets)]
        self.assertEqual(values, [120])


class _GameTests:
    """ states 21 (lobby) and 20 (table) """

    def lobby(self, s):
        out = s.cmd('GAME', until=LOBBY_END)
        self.assertEqual(self.pair.srv_state(s.own, NODE_CALL), 21)
        return out

    def table(self, s):
        self.lobby(s)
        out = s.cmd('NEW TTT AI', until=r'(?i)your move|dein zug')
        self.assertEqual(self.pair.srv_state(s.own, NODE_CALL), 20)
        return out

    def test_lobby_enter_exit(self):
        s = self.pair.connect('MD1TGA', NODE_CALL)
        self.assertIn('MD1TGA', self.lobby(s), 'the lobby lists who is in it')
        s.cmd('EXIT', until=LEFT)
        self.assertEqual(self.pair.wait_srv_state('MD1TGA', 1, NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_lobby_slash_command_stays(self):
        s = self.pair.connect('MD1TGB', NODE_CALL)
        self.lobby(s)
        self.assertIn('OP :', s.cmd('//OP', until=r'OP :[^\r]*\r'))
        self.assertEqual(self.pair.wait_srv_state('MD1TGB', 21, NODE_CALL, t=3), 21)
        s.cmd('EXIT', until=LEFT)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_lobby_other_line_stays(self):
        """ a CLI command without // in the lobby: no CLI command, the lobby stays """
        s = self.pair.connect('MD1TGC', NODE_CALL)
        self.lobby(s)
        s.cmd('MH', until=r'\r')
        self.assertEqual(self.pair.wait_srv_state('MD1TGC', 21, NODE_CALL, t=3), 21)
        s.cmd('EXIT', until=LEFT)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_table_enter_board_exit(self):
        s = self.pair.connect('MD1TGD', NODE_CALL)
        self.assertIn('1 | 2 | 3', self.table(s))
        self.assertIn('4 | 5 | 6', s.cmd('.', until=r'7 \| 8 \| 9\r'))
        s.cmd('EXIT', until=LEFT)
        self.assertNotEqual(self.pair.srv_state('MD1TGD', NODE_CALL), 20, 'EXIT leaves the table')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TGD'))

    def test_table_slash_command_stays(self):
        s = self.pair.connect('MD1TGE', NODE_CALL)
        self.table(s)
        self.assertIn('OP :', s.cmd('//OP', until=r'OP :[^\r]*\r'))
        self.assertEqual(self.pair.wait_srv_state('MD1TGE', 20, NODE_CALL, t=3), 20)
        s.cmd('EXIT', until=LEFT)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TGE'))

    def test_table_other_line_stays(self):
        """ a CLI command without // at the table is no CLI command: the table stays """
        s = self.pair.connect('MD1TGG', NODE_CALL)
        self.table(s)
        s.cmd('MH', until=r'\r')
        self.assertEqual(self.pair.wait_srv_state('MD1TGG', 20, NODE_CALL, t=3), 20)
        s.cmd('EXIT', until=LEFT)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TGG'))

    def test_table_disconnect_and_back(self):
        """ "Reißt die Verbindung ab, bleibt Ihr Platz 10 min frei"; GAME leads back to the table """
        s = self.pair.connect('MD1TGF', NODE_CALL)
        self.table(s)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TGF'))
        s2 = self.pair.connect('MD1TGF', NODE_CALL)
        self.assertEqual(self.pair.srv_state('MD1TGF', NODE_CALL), 1, 'a new connect starts at the prompt')
        back = s2.cmd('GAME', until=r'(?i)tic-tac-toe[^\r]*\r|' + LOBBY_END)
        self.assertRegex(back, r'(?i)tic-tac-toe', 'GAME did not lead back to the kept seat')
        self.assertEqual(self.pair.wait_srv_state('MD1TGF', 20, NODE_CALL, t=3), 20)
        s2.cmd('EXIT', until=LEFT)
        s2.disc()
        self.assertTrue(self.pair.srv_gone('MD1TGF'))


class _SysTests:
    """ state 50 (SYS login, BayCom method) """

    def query(self, s, dest=NODE_CALL):
        q = s.cmd('SYS', until=SYS_QUERY)
        self.assertEqual(self.pair.srv_state(s.own, dest), 50)
        nums = [int(n) for n in re.findall(SYS_QUERY, q)[-1]]
        self.assertTrue(all(1 <= n <= len(PW) for n in nums), nums)
        return q

    def sysop(self, s, dest=NODE_CALL) -> bool:
        """ DUMP answers with a notice and a prompt, the table follows with a second prompt (read both) """
        ans = s.cmd(SYSOP_ONLY, until=PROMPT[dest])
        if re.search(REFUSED, ans):
            return False
        s.expect(r'Process:[^\r]*\r[^>]*' + PROMPT[dest])
        return True

    def test_right_answer_logout(self):
        s = self.pair.connect('MD1TSA', NODE_CALL)
        self.assertFalse(self.sysop(s), 'a sysop command before the login')
        q = self.query(s)
        ans = s.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.assertEqual(self.pair.srv_state('MD1TSA', NODE_CALL), 1)
        self.assertNotRegex(ans, r'(?i)wrong|falsch|denied|incorrect', 'PoPT does not say whether it was right')
        self.assertTrue(self.sysop(s), 'no sysop command after the right answer')
        s.cmd('LOGOUT', until=PROMPT[NODE_CALL])
        self.assertFalse(self.sysop(s), 'LOGOUT did not end the sysop status')
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_wrong_answer_is_silent(self):
        s = self.pair.connect('MD1TSB', NODE_CALL)
        q = self.query(s)
        ans = s.cmd(wrong_answer(q), until=PROMPT[NODE_CALL])
        self.assertNotRegex(ans, r'(?i)wrong|falsch|denied|incorrect|not allowed', 'a wrong answer stays silent')
        self.assertEqual(self.pair.srv_state('MD1TSB', NODE_CALL), 1)
        self.assertFalse(self.sysop(s))
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_other_command_instead_of_answer(self):
        """ a command instead of the answer ends the query without a login (what it answers the manual does not
        say); the next SYS asks again """
        s = self.pair.connect('MD1TSC', NODE_CALL)
        self.query(s)
        s.cmd('OP', until=PROMPT[NODE_CALL])
        self.assertEqual(self.pair.srv_state('MD1TSC', NODE_CALL), 1)
        self.assertFalse(self.sysop(s))
        q = self.query(s)
        s.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.assertTrue(self.sysop(s), 'the query after an aborted one does not take the right answer')
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_disconnect_in_query_and_new_connect(self):
        s = self.pair.connect('MD1TSD', NODE_CALL)
        q = self.query(s)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TSD'))
        s2 = self.pair.connect('MD1TSD', NODE_CALL)
        self.assertEqual(self.pair.srv_state('MD1TSD', NODE_CALL), 1)
        self.assertFalse(self.sysop(s2), 'the new connect is no sysop session')
        s2.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.assertFalse(self.sysop(s2), 'the answer to the old query logged in on a new connect')
        q2 = self.query(s2)
        s2.cmd(sys_answer(q2), until=PROMPT[NODE_CALL])
        self.assertTrue(self.sysop(s2))
        s2.send('Q')
        self.assertTrue(s2.wait_gone())

    def test_no_password_no_query(self):
        """ help sys.txt: 'Login not allowed', when the station has no sysop password for the call """
        s = self.pair.connect('MD1TSE', NODE_CALL)
        ans = s.cmd('SYS', until=PROMPT[NODE_CALL])
        self.assertRegex(ans, r'(?i)login not allowed|nicht erlaubt')
        self.assertNotRegex(ans, SYS_QUERY)
        self.assertEqual(self.pair.srv_state('MD1TSE', NODE_CALL), 1)
        s.send('Q')
        self.assertTrue(s.wait_gone())

    def test_sys_at_the_box(self):
        s = self.pair.connect('MD1TSF', BOX_CALL)
        q = self.query(s, BOX_CALL)
        s.cmd(sys_answer(q), until=PROMPT[BOX_CALL])
        self.assertEqual(self.pair.srv_state('MD1TSF', BOX_CALL), 1)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TSF'))

    def test_five_failures_on_the_link(self):
        """ help sys.txt: 'Login not allowed' after 5 failed tries on this connection """
        self.not_in_delay()
        s = self.pair.connect('MD1TSG', NODE_CALL)
        for _ in range(5):
            q = self.query(s)
            s.cmd(wrong_answer(q), until=PROMPT[NODE_CALL])
        ans = s.cmd('SYS', until=PROMPT[NODE_CALL])
        self.assertRegex(ans, r'(?i)login not allowed|nicht erlaubt')
        self.assertNotRegex(ans, SYS_QUERY)
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TSG'))

    def test_brake_of_the_call_after_five_failures(self):
        """ manual (Login-Wartezeit und Regeln je Dienst): from the 5th failed try of a call PoPT does not compare
        its answers for 30 s, silently - on a new connect the station still gets its query, and a right answer
        within the 30 s gives no login """
        self.not_in_delay()
        s = self.pair.connect('MD1TSH', NODE_CALL)
        for _ in range(5):
            q = self.query(s)
            s.cmd(wrong_answer(q), until=PROMPT[NODE_CALL])
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TSH'))
        s2 = self.pair.connect('MD1TSH', NODE_CALL)
        q = self.query(s2)
        ans = s2.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.assertNotRegex(ans, r'(?i)not allowed|wrong|falsch|gesperrt|locked', 'the brake is silent')
        self.assertFalse(self.sysop(s2), 'a right answer within 30 s after 5 failures logged in')
        s2.send('Q')
        self.assertTrue(s2.wait_gone())


class _M2(_FsTests, _GameTests, _SysTests, PairCase):
    USERS = dict(FS_USERS, **GAME_USERS, **SYS_USERS)
    S_CFG = {'ft': {'share_enabled': True, 'share_upload_enabled': True}, 'files': FILES}
    S_PATCHES = {'ax25.ax25_ft.share_upload.GRANT_WAIT_S': GRANT_WAIT_TEST}

    def not_in_delay(self):
        """ the counters of failed SYS tries do not depend on the timing: mock and real only (10+ round trips,
        25 s in delay - the module stays below the block time) """
        if self.FORM == 'delay':
            self.skipTest('a counter test: mock and real')


globals().update(form_classes(_M2))


if __name__ == '__main__':
    unittest.main()
