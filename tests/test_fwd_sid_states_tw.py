"""
TESTWACHE-208-BBS (KOORDINATION>BBS-305): the box recognises a forward partner by its SID, sends its own SID with
the flags its settings give, and switches from the user CLI into the forward and back - black box on the 207
harness (tests/cli_states_harness.py), mock-up full duplex (main form), real and delay as counter-checks.

Measure: doc/protokolle/bbs_forward.md 2.1 (SID of PoPTBOX, when it is sent), 2.2 (flags), 2.3 (foreign SIDs),
3.1 (choice of mode), 3.2 (session, partner check, 'No forward partner here') - not the code. Calls MD<n>xxx, one per
test (a call is used once per instance). The partners come over the registered way: port 0, AXIP without address
(accepted by default, N148). Nothing of the core is changed.
"""
import re
import unittest

from cfg.default_config import getNew_BBS_FWD_cfg
from cli.cli_main.login_pw import md5_response
from cli_states_harness import BOX_CALL, NODE_CALL, PROMPT, PairCase, form_classes

VERSION = r'\d+(?:\.\d+)+'


def sid_re(flags: str) -> str:
    """ 2.1: '[PoPTBOX-<version>-<flags>$]' on a line of its own """
    return r'\[PoPTBOX-%s-%s\$\]\r' % (VERSION, re.escape(flags))


PLAIN_PROMPT = re.escape(BOX_CALL) + r'>\r'      # 2.1: prompt = box-call ">" CR (the partner's prompt)
FBB_SID = '[FBB-7.00-ABFHM$]'
BCM_SID = '[OpenBCM-1.08-AB1FHMRX$]'

# partners (2.2 / 3.1): default, bin_mode on (global bin_mode default on), fixed to W0RLI (+ bin_mode: B goes with F)
PARTNERS = {
    'MD3FA': {}, 'MD3FB': {}, 'MD3FC': {}, 'MD3FD': {}, 'MD3FE': {}, 'MD3FF': {}, 'MD3FG': {}, 'MD3FH': {},
    'MD3BA': {'bin_mode': True},
    'MD3WA': {'fwd_mode': 'W0RLI', 'bin_mode': True},
    # 3.5: S&F password MD5 (the password is the BBS password of the partner in the user DB; MD3PC has none)
    'MD3PA': {'sf_pw_type': 'MD5'}, 'MD3PB': {'sf_pw_type': 'MD5'}, 'MD3PC': {'sf_pw_type': 'MD5'},
}
USERS = ('MD4UA', 'MD4UB', 'MD4UC')
SF_PW = 'md3pw2718'                              # invented
MD5_CH = r' \[(\d{10})\]'                         # 3.5: the MD5 challenge behind the own SID, same line
KNOWN_PROMPT = ('208-BBS-1: the box sends CR, an empty line and the time stamped prompt "(HH:MM:SS) CALL>" '
                'after its SID, bbs_forward.md 2.1 says "prompt = box-call > CR" (cliBOX._s0, get_ts_prompt)')


def _partner(call: str, extra: dict) -> dict:
    cfg = getNew_BBS_FWD_cfg()
    cfg.update(dest_call=call, port_id=0, axip_add=('', 0), noConnect=True, reverseFWD=False)
    cfg.update(extra)
    return cfg


class _SidStates(PairCase):
    USERS = dict({c: {'op': 0} for c in list(PARTNERS) + list(USERS)},
                 MD3PA={'op': 0, 'attrs': {'bbs_pw': SF_PW}}, MD3PB={'op': 0, 'attrs': {'bbs_pw': SF_PW}})
    S_CFG = {'bbs': {'enable_fwd': True, 'auto_conn': False, 'bin_mode': True,
                     'fwd_bbs_cfg': {c: _partner(c, x) for c, x in PARTNERS.items()}}}

    # ---- helpers
    def partner_link(self, call: str):
        """ the partner connects the box; 2.1: at once the SID line, then the plain prompt - nothing before """
        s = self.pair.open(call, BOX_CALL)
        head = s.expect(PLAIN_PROMPT, msg=call + ': SID + prompt')
        return s, head

    def end_forward(self, s, msg: str):
        """ 2.4 / 3.2: nothing to send on our side: FF; the box ends (FQ) or hands back FF - then we end with FQ """
        s.send('FF')
        got = s.expect(r'F[FQ]\r', msg=msg + ': FF/FQ of the box')
        if got.endswith('FF\r'):
            s.send('FQ')
        self.assertTrue(s.wait_gone(), msg + ': link not ended after FQ')
        return got

    def assert_no_user_text(self, text: str, msg: str):
        """ 3.2 F3 / BBS-305: in the forward stream no prompt, no C text, no menu of the user CLI """
        self.assertNotRegex(text, PROMPT[BOX_CALL], msg + ': user prompt in the forward stream')
        self.assertNotRegex(text, PROMPT[NODE_CALL], msg + ': node prompt in the forward stream')
        self.assertNotIn('Tester', text, msg + ': greeting (C text) in the forward stream')

    # ---- own SID (2.1 / 2.2)
    @unittest.expectedFailure      # KNOWN_PROMPT (208-BBS-1), reported, not fixed here
    def test_partner_gets_sid_and_prompt_only(self):
        s, head = self.partner_link('MD3FA')
        self.assertRegex(head, r'^' + sid_re('FMH') + PLAIN_PROMPT + r'$', head)
        s.disc()

    def test_partner_gets_sid_then_a_prompt_line(self):
        """ 2.1 without the prompt's form (KNOWN_PROMPT): the SID is the first line, nothing before it, the prompt
            line ends with "<box-call>>" CR - what an FBB partner waits for """
        s, head = self.partner_link('MD3FH')
        self.assertRegex(head, r'^' + sid_re('FMH'), head)
        self.assertTrue(head.endswith(BOX_CALL + '>\r'), head)
        self.assert_no_user_text(head.replace(BOX_CALL + '>\r', ''), 'MD3FH')
        s.disc()

    def test_bin_partner_offers_b_in_front(self):
        """ 2.2: B only with bin_mode global and for the partner, placed in front; counter-check: MD3FA without """
        s, head = self.partner_link('MD3BA')
        self.assertRegex(head, r'^' + sid_re('BFMH'), head)
        s.disc()

    def test_w0rli_partner_offers_neither_f_nor_b(self):
        """ 2.2 / 3.1: fwd_mode W0RLI -> no F; B is dropped together with F (bin_mode on for this partner) """
        s, head = self.partner_link('MD3WA')
        self.assertRegex(head, r'^' + sid_re('MH'), head)
        s.disc()

    def test_user_gets_base_sid_then_c_text(self):
        """ 2.1: a normal user gets the SID line of the box first, then the C text; 2.2: base set, never B """
        s = self.pair.open('MD4UA', BOX_CALL)
        text = s.expect(PROMPT[BOX_CALL], msg='MD4UA: user prompt')
        self.assertRegex(text, r'^' + sid_re('FMH'), text)
        self.assertNotRegex(text, r'PoPTBOX-%s-B' % VERSION, text)
        s.disc()

    # ---- foreign SIDs (2.3) and the switch into the forward (3.2)
    def test_fbb_sid_starts_the_forward_without_user_text(self):
        s, _ = self.partner_link('MD3FB')
        s.send(FBB_SID)
        got = self.end_forward(s, 'MD3FB')
        self.assert_no_user_text(got + s.rest(), 'MD3FB')

    def test_bcm_sid_starts_the_forward(self):
        """ 2.3: the common flags are the intersection - an OpenBCM SID with more flags is a SID too """
        s, _ = self.partner_link('MD3FC')
        s.send(BCM_SID)
        got = self.end_forward(s, 'MD3FC')
        self.assert_no_user_text(got + s.rest(), 'MD3FC')

    def test_empty_first_line_keeps_waiting_for_the_sid(self):
        """ 2.1: an empty first line does not count; PoPT keeps waiting for the SID """
        s, _ = self.partner_link('MD3FD')
        s.send('')
        s.send(FBB_SID)
        got = self.end_forward(s, 'MD3FD')
        self.assert_no_user_text(got + s.rest(), 'MD3FD')

    def test_partner_text_first_is_a_human(self):
        """ 2.1: a partner whose first input is text instead of a SID is treated as a human (user BBS) """
        s, _ = self.partner_link('MD3FE')
        s.send('H')
        s.expect(PROMPT[BOX_CALL], msg='MD3FE: user prompt after text')
        s.disc()

    def test_line_without_dollar_is_no_sid(self):
        """ 2.3: a SID's last field ends with '$]' - '[FBB-7.00-FHM]' is text: the partner is a human """
        s, _ = self.partner_link('MD3FF')
        s.send('[FBB-7.00-FHM]')
        s.expect(PROMPT[BOX_CALL], msg='MD3FF: user prompt after a line without $')
        s.disc()

    def test_non_partner_sid_refused(self):
        """ 3.2: a BBS that is not a partner sends its SID -> '*** No forward partner here' and disconnect """
        s = self.pair.open('MD4UB', BOX_CALL)
        s.expect(PROMPT[BOX_CALL], msg='MD4UB: user prompt')
        s.send(FBB_SID)
        s.expect(r'\*\*\* No forward partner here', msg='MD4UB: refusal')
        self.assertTrue(s.wait_gone(), 'MD4UB: link not ended after the refusal')

    # ---- S&F password (3.5)
    def test_sf_pw_challenge_behind_the_sid_and_right_answer_forwards(self):
        """ 3.5: MD5 - 10 digits in [] behind the own SID on the same line; the answer behind the partner's SID
            (MD5 of digits + password, as OpenBCM) starts the forward """
        s, head = self.partner_link('MD3PA')
        m = re.search(r'^' + sid_re('FMH')[:-2] + MD5_CH + r'\r', head)
        self.assertIsNotNone(m, head)
        s.send(FBB_SID + ' ' + md5_response(m.group(1), SF_PW))
        got = self.end_forward(s, 'MD3PA')
        self.assertNotIn('pw failure', got, got)
        self.assert_no_user_text(got + s.rest(), 'MD3PA')

    def test_sf_pw_wrong_answer_fails_and_disconnects(self):
        """ 3.5: wrong answer -> '*** pw failure', then PoPT disconnects """
        s, head = self.partner_link('MD3PB')
        m = re.search(MD5_CH + r'\r', head)
        self.assertIsNotNone(m, head)
        s.send(FBB_SID + ' ' + md5_response(m.group(1), SF_PW + 'x'))
        s.expect(r'\*\*\* pw failure', msg='MD3PB: refusal')
        self.assertTrue(s.wait_gone(), 'MD3PB: link not ended after pw failure')

    def test_sf_pw_without_stored_password_fails_closed(self):
        """ 3.5: a procedure set but no password stored -> the forward is refused (fail closed), whatever the
            partner answers """
        s, head = self.partner_link('MD3PC')
        m = re.search(MD5_CH + r'\r', head)
        digits = m.group(1) if m else '0123456789'
        s.send(FBB_SID + ' ' + md5_response(digits, SF_PW))
        s.expect(r'\*\*\* pw failure', msg='MD3PC: refusal')
        self.assertTrue(s.wait_gone(), 'MD3PC: link not ended')

    # ---- CLI -> forward -> back (BBS-305)
    def test_over_the_node_forward_and_back_to_the_node(self):
        """ 3.2: a partner over the own node (local link, origin by base call): SID, forward, the box ends -
            the partner is back at the node CLI; between the SID and the end no user text of the box """
        s = self.pair.open('MD3FG', NODE_CALL)
        s.expect(PROMPT[NODE_CALL], msg='MD3FG: node prompt')
        s.send('C ' + BOX_CALL)
        head = s.expect(PLAIN_PROMPT, msg='MD3FG: SID + prompt of the box over the node')
        self.assertRegex(head, sid_re('FMH'), head)
        s.send(FBB_SID)
        s.send('FF')
        got = s.expect(r'F[FQ]\r', msg='MD3FG: FF/FQ of the box')
        if got.endswith('FF\r'):
            s.send('FQ')
        back = s.expect(PROMPT[NODE_CALL], msg='MD3FG: back at the node')
        self.assert_no_user_text(got, 'MD3FG')
        self.assertNotRegex(back, PROMPT[BOX_CALL], back)
        s.disc()


class _SidNoBin(PairCase):
    """ 2.2 counter-check of the switch: bin_mode off globally -> no B, also for a partner with bin_mode """
    USERS = {'MD3BB': {'op': 0}}
    S_CFG = {'bbs': {'enable_fwd': True, 'auto_conn': False, 'bin_mode': False,
                     'fwd_bbs_cfg': {'MD3BB': _partner('MD3BB', {'bin_mode': True})}}}

    def test_global_bin_mode_off_drops_b(self):
        s = self.pair.open('MD3BB', BOX_CALL)
        head = s.expect(PLAIN_PROMPT, msg='MD3BB: SID + prompt')
        self.assertRegex(head, r'^' + sid_re('FMH'), head)
        s.disc()


globals().update(form_classes(_SidStates))
globals().update(form_classes(_SidNoBin))

if __name__ == '__main__':
    unittest.main()
