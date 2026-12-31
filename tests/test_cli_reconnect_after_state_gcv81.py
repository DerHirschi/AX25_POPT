"""
GCV-81 (regression, standard test): after every end of a session the NEXT connect of the same station gets its C
text and its prompt again. The second connect of a station that had just finished its first-contact registration
at the box got nothing at all for 45 s (test_cli_states_newuser_tw NewUser_mock.test_full_registration, bisected
to 6c7094bdb GCV-44/48). This test on be63fcee2 (before it) is red in the same mock cases (ws2 and vps, 31.12.): a
new SABM right after the user's DISC meets the old link of S, still up - the line buffer is not the cause.
Fixed by DEV-Core in e6a2e48df: a hard test, no KNOWN marks.

Cases, each with its own station (one session never carries over by the call):
  (a) registration done (state 9 -> 1), end of the session, new connect - the live case
  (b) registration broken off in state 9 (menu / Locator question), new connect
  (c) a known station, normal session, end, new connect; also three times in a row
  (d) the session ends with an open half line (no CR), or with CR LF / LF CR cut by the frame border, right before
      the disconnect: the line buffer of GCV-44/48/66/67 (cliMain._complete_lines, fnc/line_end.eol_border) must
      not reach into the next session, and no rest of the old half line runs as a command there
  (e) at the box (BOX_CALL), at the node (NODE_CALL) and in the sysop CLI (SYS login at the node)
  (f) the end by the user (U sends DISC) and by us (S: box 'B', node 'B' - BYE, CMD_MIN_LEN 1)
The measure: a connect gives the C text (box SID '[PoPTBOX-...]', node '{PoPTNode-...}', handbook "Systemmeldungen")
and the prompt; doc/protokolle/zeilenende.md rule 4 (a line end cut by the frame border, a half line waits - within
ONE link). "Nothing comes" is red after at most RECONNECT_WAIT s with what is missing: C text or prompt, case,
station. Forms mock, real and delay of tests/cli_states_harness.py; one module per form (each block under 5 min):
real and delay in test_cli_reconnect_after_state_gcv81_real / _delay.
"""
import re
import time
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL, PROMPT, T

# s: C text and prompt of the new connect (30 s by default, below the 45 s of GCV-81; a match returns at once)
RECONNECT_WAIT = T + 5
SID = {BOX_CALL: r'\[PoPTBOX-[^\]]+\]', NODE_CALL: r'\{PoPTNode-[^}]+\}'}
MENU_END = r'ESP[ *]> 10\r>\r'      # the language menu of the first contact (test_cli_states_newuser_tw)
MENU = 'Please choose a language'
OP_OFF = r'OP : No side stop'
UNKNOWN = 'XYZZY'
HALF = b'OP '                       # the open half line; with the next line it would be 'OP XYZZY' - an OP answer
PW = 'Rk4wN8sq2Tz6'                 # SYS password of the sysop test calls (made up, test only)
SYS_QUERY = r'(\d+) (\d+) (\d+) (\d+) (\d+)\r'
SYSOP_ONLY = 'DUMP'
REFUSED = r'Invalid command|Ungültig|unbekannt|Unknown'

NEW = ('MD1TKA', 'MD1TKB', 'MD1TKC', 'MD1TKD')
SYSOPS = ('MD1TKI', 'MD1TKJ')
KNOWN = ('MD1TKE', 'MD1TKF', 'MD1TKG', 'MD1TKH', 'MD1TKK', 'MD1TKL', 'MD1TKM', 'MD1TKN', 'MD1TKO', 'MD1TKP',
         'MD1TKQ', 'MD1TKR', 'MD1TKS', 'MD1TKT')


def cli_buf(core, call: str, own: str):
    """ hook in S: the line buffers of the CLI of call's link to own (None: no link) """
    for c in core.connection_manager.get_all_connections().values():
        if str(c.to_call_str).upper().split('-')[0] == call and str(c.my_call_str).upper().split('-')[0] == own:
            cl = getattr(c, 'cli', None)
            if cl is None:
                return {}
            out = {k: repr(bytes(getattr(cl, k, b'') or b'')) for k in ('_node_line_buf', '_raw_input')}
            out['eol_open'] = repr(cl.__dict__.get('_rx_eol_open'))
            return out
    return None


def sys_answer(query: str) -> str:
    nums = re.findall(SYS_QUERY, query)[-1]
    return 'k3' + ''.join(PW[int(n) - 1] for n in nums) + 'w9'


class _Reconnect(PairCase):
    USERS = dict({c: {'new': True} for c in NEW}, **{c: {} for c in KNOWN},
                 **{c: {'attrs': {'rights': 'admin', 'auth_password': PW}} for c in SYSOPS})

    # ---------------------------------------------------------------- helpers
    def reconnect(self, call: str, dest: str, case: str):
        """ the new connect: C text (SID) and prompt within RECONNECT_WAIT s together; a clear message otherwise """
        tag = 'GCV-81 case %s, station %s > %s [%s]' % (case, call, dest, self.FORM)
        start = time.monotonic()
        try:
            s = self.pair.open(call, dest)
        except AssertionError as ex:
            self.fail('%s: no link on the new connect: %s' % (tag, ex))
        left = max(1.0, RECONNECT_WAIT - (time.monotonic() - start))
        ok, pos, text = s.link.wait(SID[dest], 0, left)
        if not ok:
            self.fail('%s: no C text (%s) within %.0f s of the new connect - nothing of the station: %r; '
                      'links of the call at S: %s' % (tag, SID[dest], RECONNECT_WAIT, text[-600:],
                                                       self.pair.srv_clis(dest=call)))
        left = max(1.0, RECONNECT_WAIT - (time.monotonic() - start))
        ok, pos, text = s.link.wait(PROMPT[dest], 0, left)
        if not ok:
            self.fail('%s: C text came, but no prompt within %.0f s of the new connect: %r; links of the call at '
                      'S: %s' % (tag, RECONNECT_WAIT, text[-600:], self.pair.srv_clis(dest=call)))
        s.ctext = text[:pos]
        s.pos = pos
        self.assertEqual(len(re.findall(PROMPT[dest], s.ctext)), 1, '%s: one prompt: %r' % (tag, s.ctext))
        self.assertNotIn(MENU, s.ctext, '%s: the registration again' % tag)
        self.assertEqual(self.pair.srv_state(call, dest), 1, '%s: %s' % (tag, self.pair.srv_clis(dest=call)))
        return s

    def works(self, s, case: str):
        """ the new session takes a command: one OP answer, one prompt """
        ans = s.cmd('OP')
        self.assertRegex(ans, OP_OFF, 'GCV-81 case %s %s: OP' % (case, s.own))
        self.assertEqual(len(re.findall(s.prompt, ans)), 1, ans)

    def bye(self, s, case: str):
        """ S ends the link: 'B' (BYE) at box and node """
        s.send('B')
        self.assertTrue(s.wait_gone(), 'GCV-81 case %s %s: S did not end the link after B' % (case, s.own))

    def end(self, s, by: str, case: str):
        if by == 'S':
            self.bye(s, case)
        else:
            s.disc()

    def register(self, call: str):
        s = self.pair.connect(call, BOX_CALL, ctext_end=MENU_END)
        self.assertIn(MENU, s.ctext)
        self.assertEqual(self.pair.srv_state(call, BOX_CALL), 9)
        s.send('1')
        s.expect(r'First Name:')
        s.send('Kurt')
        s.expect(r'QTH +:')
        s.send('Prüfdorf')
        s.expect(r'Locator +:')
        s.send('jo41bb')
        s.expect(r'home BBS\? Y/N> ')
        s.send('Y')
        s.expect(r'You did well![^>]*' + PROMPT[BOX_CALL])
        self.assertEqual(self.pair.srv_state(call, BOX_CALL), 1)
        self.works(s, 'a')
        return s

    def acked(self, s):
        """ mock-up: what the user sent is acknowledged by S (in S before the DISC); the PoPT terminal of the
        real forms sends its data before its DISC """
        if self.FORM == 'mock':
            lk = s.link.lk
            end = time.monotonic() + T
            while not lk.idle() and time.monotonic() < end:
                time.sleep(0.02)

    def at_srv(self, s, dest: str, piece: bytes, gone_ok: bool = False):
        """ the piece the user sent is at S: in the line buffer of its CLI, or its last input (a CLI that does not
        wait for the line end ran it); gone_ok: or the link is gone at S already (B) """
        end = time.monotonic() + T
        got = None
        while time.monotonic() < end:
            got = self.pair.hook('test_cli_reconnect_after_state_gcv81:cli_buf', call=s.own, own=dest)
            if got is None and gone_ok:
                return
            if got and any(repr(piece)[2:-1] in v for v in got.values()):
                return
            time.sleep(0.05)
        self.fail('%r of %s did not reach S: %s' % (piece, s.own, got))

    def fresh_buffers(self, s, dest: str, case: str):
        got = self.pair.hook('test_cli_reconnect_after_state_gcv81:cli_buf', call=s.own, own=dest)
        self.assertTrue(got is not None, 'GCV-81 case %s %s: no link at S' % (case, s.own))
        self.assertEqual(got.get('_node_line_buf'), repr(b''),
                         'GCV-81 case %s %s: the line buffer of the old session in the new one: %s' % (case, s.own, got))
        self.assertIn(got.get('eol_open'), ('None', repr(b'')), 'GCV-81 case %s %s: %s' % (case, s.own, got))

    # ---------------------------------------------------------------- (a) registration done
    def test_a_registered_user_disc_box(self):
        """ (a)(e box)(f U): the live case """
        s = self.register('MD1TKA')
        s.disc()
        s2 = self.reconnect('MD1TKA', BOX_CALL, 'a/U')
        self.works(s2, 'a/U')
        s2.disc()

    def test_a_registered_bye_box(self):
        """ (a)(f S): the box ends the link after the registration """
        s = self.register('MD1TKB')
        self.bye(s, 'a/S')
        s2 = self.reconnect('MD1TKB', BOX_CALL, 'a/S')
        self.works(s2, 'a/S')
        s2.disc()

    # ---------------------------------------------------------------- (b) registration broken off
    def test_b_disc_at_the_locator_question(self):
        s = self.pair.connect('MD1TKC', BOX_CALL, ctext_end=MENU_END)
        s.send('1')
        s.expect(r'First Name:')
        s.send('Grete')
        s.expect(r'QTH +:')
        s.send('Prüfdorf')
        s.expect(r'Locator +:')
        self.assertEqual(self.pair.srv_state('MD1TKC', BOX_CALL), 9)
        s.disc()
        s2 = self.reconnect('MD1TKC', BOX_CALL, 'b/locator')
        self.works(s2, 'b/locator')
        s2.disc()

    def test_b_disc_at_the_language_menu(self):
        s = self.pair.connect('MD1TKD', BOX_CALL, ctext_end=MENU_END)
        self.assertEqual(self.pair.srv_state('MD1TKD', BOX_CALL), 9)
        s.disc()
        s2 = self.reconnect('MD1TKD', BOX_CALL, 'b/menu')
        self.works(s2, 'b/menu')
        s2.disc()

    # ---------------------------------------------------------------- (c) known station, three times
    def _three_times(self, call: str, dest: str, by: str):
        case = 'c/%s/%s' % ('box' if dest == BOX_CALL else 'node', by)
        s = self.pair.connect(call, dest)
        self.works(s, case)
        for n in range(3):
            self.end(s, by, '%s #%d' % (case, n + 1))
            s = self.reconnect(call, dest, '%s #%d' % (case, n + 1))
            self.works(s, '%s #%d' % (case, n + 1))
        s.disc()

    def test_c_box_user_disc_3x(self):
        self._three_times('MD1TKE', BOX_CALL, 'U')

    def test_c_box_bye_3x(self):
        self._three_times('MD1TKF', BOX_CALL, 'S')

    def test_c_node_user_disc_3x(self):
        self._three_times('MD1TKG', NODE_CALL, 'U')

    def test_c_node_bye_3x(self):
        self._three_times('MD1TKH', NODE_CALL, 'S')

    def _after_gone(self, call: str, dest: str):
        """ counter-check: the same as (c) with the user's DISC, but the new connect only when S has no link of
        the call left - the end itself is clean then, the new link gets its C text """
        case = 'c/%s/U-gone' % ('box' if dest == BOX_CALL else 'node')
        s = self.pair.connect(call, dest)
        self.works(s, case)
        s.disc()
        self.assertTrue(self.pair.srv_gone(call), 'GCV-81 case %s %s: S keeps the link: %s' % (
            case, call, self.pair.srv_clis(dest=call)))
        s2 = self.reconnect(call, dest, case)
        self.works(s2, case)
        s2.disc()

    def test_c_box_user_disc_after_gone(self):
        self._after_gone('MD1TKS', BOX_CALL)

    def test_c_node_user_disc_after_gone(self):
        self._after_gone('MD1TKT', NODE_CALL)

    # ---------------------------------------------------------------- (e) sysop CLI
    def _sysop(self, s) -> bool:
        ans = s.cmd(SYSOP_ONLY, until=PROMPT[NODE_CALL])
        if re.search(REFUSED, ans):
            return False
        s.expect(r'Process:[^\r]*\r[^>]*' + PROMPT[NODE_CALL])
        return True

    def _sys_session(self, call: str, by: str):
        case = 'e/sysop/%s' % by
        s = self.pair.connect(call, NODE_CALL)
        q = s.cmd('SYS', until=SYS_QUERY)
        s.cmd(sys_answer(q), until=PROMPT[NODE_CALL])
        self.assertTrue(self._sysop(s), 'no sysop CLI after the SYS login')
        self.end(s, by, case)
        s2 = self.reconnect(call, NODE_CALL, case)
        # a new link starts without the sysop status of the old one (SYS-Login: per link)
        self.assertFalse(self._sysop(s2), 'GCV-81 case %s %s: the sysop status of the old link' % (case, call))
        self.works(s2, case)
        s2.disc()

    def test_e_sysop_bye(self):
        self._sys_session('MD1TKI', 'S')

    def test_e_sysop_user_disc(self):
        self._sys_session('MD1TKJ', 'U')

    # ---------------------------------------------------------------- (d) line buffer at the end
    def _half_line(self, call: str, dest: str):
        case = 'd/half/%s' % ('box' if dest == BOX_CALL else 'node')
        s = self.pair.connect(call, dest)
        self.works(s, case)
        s.send(HALF, eol=b'')
        self.at_srv(s, dest, HALF)
        s.disc()
        s2 = self.reconnect(call, dest, case)
        self.fresh_buffers(s2, dest, case)
        ans = s2.cmd(UNKNOWN)
        self.assertNotIn('OP :', s2.ctext + ans,
                         'GCV-81 case %s %s: the rest %r of the old session ran with the new line' % (case, call, HALF))
        self.works(s2, case)
        s2.disc()

    def test_d_half_line_box(self):
        self._half_line('MD1TKK', BOX_CALL)

    def test_d_half_line_node(self):
        self._half_line('MD1TKL', NODE_CALL)

    def _cut_eol(self, call: str, dest: str, first: bytes, second: bytes):
        """ the line runs at the first byte of its line end; the partner byte comes as a frame of its own, right
        before the DISC """
        case = 'd/%s/%s' % ('crlf' if first == b'\r' else 'lfcr', 'box' if dest == BOX_CALL else 'node')
        s = self.pair.connect(call, dest)
        s.send(b'OP' + first, eol=b'')
        # the partner byte only when the first piece is at S: a frame of its own in every form (the PoPT terminal
        # joins what it has in its buffer)
        self.at_srv(s, dest, b'OP')
        s.send(second, eol=b'')
        # what the old session answers to its last line is the matter of GCV-66/67 (test_gcv67_eol_frame_border):
        # here only its prompt, then the end
        s.expect(s.prompt)
        self.acked(s)
        s.disc()
        s2 = self.reconnect(call, dest, case)
        self.fresh_buffers(s2, dest, case)
        self.works(s2, case)
        s2.disc()

    def test_d_cr_lf_cut_box(self):
        self._cut_eol('MD1TKM', BOX_CALL, b'\r', b'\n')

    def test_d_cr_lf_cut_node(self):
        self._cut_eol('MD1TKN', NODE_CALL, b'\r', b'\n')

    def test_d_lf_cr_cut_box(self):
        self._cut_eol('MD1TKO', BOX_CALL, b'\n', b'\r')

    def test_d_lf_cr_cut_node(self):
        self._cut_eol('MD1TKP', NODE_CALL, b'\n', b'\r')

    def _bye_cut(self, call: str, dest: str, first: bytes, second: bytes):
        """ (d)(f S): 'B' with its line end cut by the frame border - S ends the link, the partner byte is the
        last frame of the user """
        case = 'd/bye-%s/%s' % ('crlf' if first == b'\r' else 'lfcr', 'box' if dest == BOX_CALL else 'node')
        s = self.pair.connect(call, dest)
        s.send(b'B' + first, eol=b'')
        self.at_srv(s, dest, b'B', gone_ok=True)
        try:
            s.send(second, eol=b'')
        except AssertionError:
            pass                        # the PoPT terminal: the link may be gone already (S was quicker)
        self.assertTrue(s.wait_gone(), 'GCV-81 case %s %s: S did not end the link after B' % (case, call))
        s2 = self.reconnect(call, dest, case)
        self.fresh_buffers(s2, dest, case)
        self.works(s2, case)
        s2.disc()

    def test_d_bye_cr_lf_cut_box(self):
        self._bye_cut('MD1TKQ', BOX_CALL, b'\r', b'\n')

    def test_d_bye_lf_cr_cut_node(self):
        self._bye_cut('MD1TKR', NODE_CALL, b'\n', b'\r')


def _classes(forms, cases: str = None) -> dict:
    """ the form classes; cases: only the tests of these case letters (e.g. 'abc'), the others hidden """
    out = form_classes(_Reconnect, forms=forms)
    for form, cls in ((n.rsplit('_', 1)[1], c) for n, c in out.items()):
        for name in dir(_Reconnect):
            if name.startswith('test_') and cases and name[5] not in cases:
                setattr(cls, name, None)
    if cases:
        out = {'%s_%s' % (n, cases): type('%s_%s' % (n, cases), (c,), {'__module__': c.__module__})
               for n, c in out.items()}
    return out


# one module per block under 5 min: mock (a, b, c) here, mock (d, e) in test_cli_reconnect_after_state_gcv81_mock_de,
# real and delay in test_cli_reconnect_after_state_gcv81_real / _delay
globals().update(_classes(('mock',), 'abc'))

if __name__ == '__main__':
    unittest.main()
