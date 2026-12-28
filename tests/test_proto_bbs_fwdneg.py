"""
Protocol tests of FWDNEG, the forward negotiation between two PoPT BBS (doc/protokolle/bbs_fwdneg.md, version 1),
written from the spec (section 9.2, order of DEV-Koordination 22.12.), black box against the core bbs/bbs_fwdneg.py:
NegA (initiator) and NegB (answerer) play against each other, the test carries the lines and the clock.

Covered (spec section):
  sequence: accept, counter offer, refuse, timeout per step and in total (3.2, 4, 5.1)
  access: S&F password, one-time code; wrong answer, old code, code of another call, same code twice, rate 3 per
          day, 1 hour of silence after 'auth'; neither password nor code on the line or in the log (2.3, 6.1, 6.3)
  input: long lines, control characters, unknown keys (ignored, counted), more than 40 lines, missing NEG END,
         missing HADDR, PATH absent / empty / switched off (2.2, 2.4, 5.3)
  digipeater in the via list refused, switch off by default, blocked call, busy (2.1, 5.1, 6.4)
  nothing stored without a click: the result is only a draft on both sides (3.3, 6.2)
  foreign box: no PoPT SID -> A sends nothing (3.1, 8)
  the summary: two lines, B first, same on both sides (2.5)
  over the radio channel model: the lines through two AX.25 links on funk_cb_2212 (tests/funk_sim.py)

Calls invented (MD<n>xxx). Passwords invented.
"""
import hashlib
import random
import re
import unittest

from bbs import bbs_fwdneg as F

A_CALL, B_CALL = 'MD1BBS', 'MD2BBS'
A_HADDR, B_HADDR = 'MD1BBS.#AB.DEU.EU', 'MD2BBS.#AB.DEU.EU'
SF_PW = 'geheimes-sf-passwort'
GREETING = '[PoPTBOX-2.127-BFMH$]\rHallo bei MD2BBS\r'
T0 = 1797900000.0                       # invented clock (2026-12)
LINE_RE = re.compile(r'^[\x20-\x7e]{1,200}$')


def md5(challenge, secret):
    return hashlib.md5((challenge + secret).encode()).hexdigest()


def offer_a(**kw):
    base = dict(haddr=A_HADDR, path=('MD7NOD',), bin_caps=('B', 'B1', 'B2'), pn=True, bl=True, window='22:00-06:00')
    base.update(kw)
    return F.new_offer(**base)


def caps_b(**kw):
    base = dict(haddr=B_HADDR, path=(), bin_caps=('B', 'B1', 'B2'), pn=True, bl=True)
    base.update(kw)
    return F.new_offer(**base)


def env_b(**kw):
    env = dict(enabled=True, via_digi=False, blocked=set(), sf_password=lambda call: SF_PW if call == A_CALL else '',
               codes=F.OneTimeCodes(rng=random.Random(5)), rate=F.RateGuard(), busy=set(), caps=caps_b(),
               rng=random.Random(7))
    env.update(kw)
    return env


class Pair:
    """ A and B with a wire between them: every line both sides send is kept (A->B and B->A) """

    def __init__(self, env=None, offer=None, secret=('AUTH', SF_PW), send_path=True, now=T0, peer_a=A_CALL):
        self.now = now
        self.env = env if env is not None else env_b()
        self.a = F.NegA(B_CALL, offer or offer_a(), secret, now, send_path=send_path)
        self.b = None
        self.peer_a = peer_a
        self.wire = []          # ('A'|'B', line)

    def _check_lines(self, who, lines):
        for line in lines:
            assert LINE_RE.match(line), (who, line)
            self.wire.append((who, line))
        return lines

    def to_b(self, lines):
        out = []
        for line in lines:
            if self.b is None:
                self.b = F.NegB(self.peer_a, self.env, self.now)
                got = self.b.start(line, self.now)
            else:
                got = self.b.feed(line, self.now)
            out += self._check_lines('B', got)
        return out

    def to_a(self, lines):
        out = []
        for line in lines:
            out += self._check_lines('A', self.a.feed(line, self.now))
        return out

    def run(self, greeting=GREETING, max_rounds=50):
        """ the greeting of B, then lines back and forth until both are done or nobody sends """
        pending_b = self._check_lines('A', self.a.greeting(greeting, self.now))
        for _ in range(max_rounds):
            if not pending_b:
                break
            pending_a = self.to_b(pending_b)
            pending_b = self.to_a(pending_a) if pending_a else []
        return self

    def sent(self, who):
        return [line for w, line in self.wire if w == who]


class TestSequence(unittest.TestCase):
    """ spec 3.2, 4: the four ways of a negotiation """

    def test_accept(self):
        p = Pair().run()
        self.assertEqual(p.sent('A')[0], 'FWDNEG 1')
        self.assertTrue(p.sent('B')[0].startswith('NEG HELLO 1 '))
        self.assertIn('NEG AUTH OK', p.sent('B'))
        self.assertIn('NEG ACCEPT', p.sent('B'))
        self.assertNotIn('NEG COUNTER', p.sent('B'))
        self.assertEqual((p.a.state, p.b.state), (F.S_DONE, F.S_DONE), (p.a.reason, p.b.reason, p.wire))
        self.assertTrue(p.a.disconnect, 'A disconnects at the end')
        self.assertIsNotNone(p.a.draft)
        self.assertIsNotNone(p.b.draft)

    def test_challenge_is_10_digits_and_new_per_connection(self):
        seen = set()
        for i in range(5):
            p = Pair(env=env_b(rng=random.Random(100 + i))).run()
            ch = p.sent('B')[0].split()[3]
            self.assertRegex(ch, r'^\d{10}$')
            seen.add(ch)
        self.assertEqual(len(seen), 5)

    def test_auth_answer_is_md5_of_challenge_and_password(self):
        p = Pair().run()
        ch = p.sent('B')[0].split()[3]
        self.assertIn(f'NEG AUTH {md5(ch, SF_PW)}', p.sent('A'))

    def test_counter_offer(self):
        # B can less than offered: no B2, no bulletins -> one counter round, A accepts, HADDR of B in A's draft
        p = Pair(env=env_b(caps=caps_b(bin_caps=('B1',), bl=False))).run()
        b = p.sent('B')
        self.assertIn('NEG COUNTER', b)
        block = b[b.index('NEG COUNTER') + 1:]
        self.assertIn(f'NEG HADDR {B_HADDR}', block)
        self.assertEqual(b.count('NEG COUNTER'), 1)
        self.assertIn('NEG ACCEPT', p.sent('A'))
        self.assertEqual((p.a.state, p.b.state), (F.S_DONE, F.S_DONE), (p.a.reason, p.b.reason, p.wire))
        self.assertIn(B_HADDR, repr(p.a.draft))

    def test_accept_names_haddr_of_b_in_baddr(self):
        # spec 2.5 / 3.3, rule F5 (R75, PRIO 127 a): after NEG ACCEPT B names its H address in NEG BADDR, before its
        # summary; it lands only in the draft of A. Before R75 A did not learn it (the sysop typed it)
        p = Pair().run()
        sent = p.sent('B')
        i = sent.index('NEG ACCEPT')
        self.assertEqual(sent[i + 1], f'NEG BADDR {B_HADDR}')
        self.assertTrue(sent[i + 2].startswith('NEG SUMMARY'))
        self.assertEqual(p.a.draft['haddr'], B_HADDR)

    def test_summary_two_lines_b_first_and_equal(self):
        p = Pair(env=env_b(caps=caps_b(bl=False))).run()
        sb = [x for x in p.sent('B') if x.startswith('NEG SUMMARY')]
        sa = [x for x in p.sent('A') if x.startswith('NEG SUMMARY')]
        self.assertEqual([x.split()[2] for x in sb], ['A<B', 'B<A'])
        self.assertEqual(sb, sa)
        for line in sb:
            for key in ('PN=', 'BL=', 'DIST=', 'TOPIC=', 'WINDOW='):
                self.assertIn(key, line)
            self.assertNotIn('HADDR', line)
        # B's block comes first: B's last summary line before A's first one
        order = [w for w, line in p.wire if line.startswith('NEG SUMMARY')]
        self.assertEqual(order, ['B', 'B', 'A', 'A'])
        # each block ends with NEG END
        self.assertEqual(p.sent('B')[-1], 'NEG END')
        self.assertEqual(p.sent('A')[-1], 'NEG END')

    def test_summary_differs_is_proto(self):
        # A gets a summary of B that does not match its own: NEG NO proto, no draft
        p = Pair()
        lines = p.a.greeting(GREETING, p.now)
        pending = p.to_b(lines)
        while pending and not any(x.startswith('NEG SUMMARY') for x in pending):
            pending = p.to_b(p.to_a(pending))
        self.assertTrue(pending, p.wire)
        forged = [x.replace('PN=yes', 'PN=no').replace('PN=ja', 'PN=nein') if 'A<B' in x else x for x in pending]
        if forged == pending:
            forged = [x + 'X' if x.startswith('NEG SUMMARY A<B') else x for x in pending]
        out = p.to_a(forged)
        self.assertEqual(p.a.state, F.S_ABORT, (p.a.reason, out))
        self.assertEqual(p.a.reason, F.R_PROTO)
        self.assertIsNone(p.a.draft)

    def test_refused_switch_off_by_default(self):
        p = Pair(env=env_b(enabled=False)).run()
        self.assertEqual(p.sent('B'), ['NEG NO off'])
        self.assertEqual(p.b.state, F.S_ABORT)
        self.assertEqual(p.a.state, F.S_ABORT)
        self.assertIsNone(p.a.draft)
        self.assertIsNone(p.b.draft)

    def test_refused_blocked_call(self):
        p = Pair(env=env_b(blocked={A_CALL})).run()
        self.assertEqual(p.sent('B'), ['NEG NO sysop'])

    def test_refused_busy(self):
        p = Pair(env=env_b(busy={A_CALL})).run()
        self.assertEqual(p.sent('B'), ['NEG NO busy'])

    def test_version_not_supported(self):
        # no common version (A knows only a version below 1)
        b = F.NegB(A_CALL, env_b(), T0)
        self.assertEqual(b.start('FWDNEG 0', T0), ['NEG NO version'])

    def test_version_2_answered_with_1(self):
        # spec 7: B answers with the highest common version
        b = F.NegB(A_CALL, env_b(), T0)
        out = b.start('FWDNEG 2', T0)
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith('NEG HELLO 1 ') or out[0] == 'NEG NO version', out)

    def test_refused_via_digipeater(self):
        p = Pair(env=env_b(via_digi=True)).run()
        self.assertEqual(p.sent('B'), ['NEG NO digi'])
        self.assertIsNone(p.a.draft)


class TestTimeout(unittest.TestCase):
    """ spec 4, 5.1: 120 s per step, 10 minutes in total """

    def test_step_timeout_at_b(self):
        b = F.NegB(A_CALL, env_b(), T0)
        b.start('FWDNEG 1', T0)
        self.assertEqual(b.tick(T0 + F.STEP_S - 1), [])
        self.assertNotEqual(b.state, F.S_ABORT)
        out = b.tick(T0 + F.STEP_S + 1)
        self.assertEqual(out, ['NEG NO timeout'])
        self.assertEqual(b.state, F.S_ABORT)
        self.assertTrue(b.disconnect)

    def test_step_timeout_at_a(self):
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
        a.greeting(GREETING, T0)
        out = a.tick(T0 + F.STEP_S + 1)
        self.assertEqual(out, ['NEG NO timeout'])
        self.assertEqual(a.state, F.S_ABORT)
        self.assertTrue(a.disconnect)

    def test_missing_end_of_block_is_timeout(self):
        p = Pair()
        pending = p.to_b(p.a.greeting(GREETING, p.now))
        pending = p.to_b(p.to_a(pending))          # HELLO -> AUTH -> AUTH OK
        self.assertIn('NEG AUTH OK', pending)
        p.to_b([f'NEG HADDR {A_HADDR}', 'NEG PN yes'])   # no NEG END
        self.assertEqual(p.b.tick(p.now + F.STEP_S + 1), ['NEG NO timeout'])

    def test_whole_negotiation_10_minutes(self):
        # each step in time, but the whole run longer than 10 minutes: timeout
        b = F.NegB(A_CALL, env_b(), T0)
        out = b.start('FWDNEG 1', T0)
        ch = out[0].split()[3]
        t = T0
        b.feed(f'NEG AUTH {md5(ch, SF_PW)}', t)
        lines = [f'NEG HADDR {A_HADDR}'] + [f'NEG X{i} y' for i in range(30)]
        res = []
        for line in lines:
            t += 100.0                                   # every line within the 120 s of a step
            res += b.feed(line, t) + b.tick(t)
            if b.state == F.S_ABORT:
                break
        self.assertEqual(b.state, F.S_ABORT, res)
        self.assertEqual(b.reason, F.R_TIMEOUT)
        self.assertLessEqual(t - T0, F.TOTAL_S + 100.0 + 1)


class TestAccess(unittest.TestCase):
    """ spec 6.1, 6.3 """

    def _b_after_hello(self, env, peer=A_CALL, now=T0):
        b = F.NegB(peer, env, now)
        out = b.start('FWDNEG 1', now)
        self.assertTrue(out and out[0].startswith('NEG HELLO 1 '), out)
        return b, out[0].split()[3]

    def test_wrong_answer(self):
        env = env_b()
        b, ch = self._b_after_hello(env)
        self.assertEqual(b.feed(f'NEG AUTH {md5(ch, "falsch")}', T0), ['NEG NO auth'])
        self.assertEqual(b.state, F.S_ABORT)
        self.assertIsNone(b.draft)

    def test_no_sf_password_known(self):
        env = env_b(sf_password=lambda call: '')
        b, ch = self._b_after_hello(env)
        self.assertEqual(b.feed(f'NEG AUTH {md5(ch, "")}', T0), ['NEG NO auth'])

    def test_one_time_code(self):
        env = env_b()
        code = env['codes'].issue(A_CALL, T0)
        self.assertEqual(len(code), 8)
        p = Pair(env=env, secret=('CODE', code)).run()
        self.assertIn('NEG AUTH OK', p.sent('B'))
        self.assertTrue(any(x.startswith('NEG CODE ') for x in p.sent('A')))
        self.assertEqual((p.a.state, p.b.state), (F.S_DONE, F.S_DONE), p.wire)

    def test_old_code(self):
        env = env_b()
        code = env['codes'].issue(A_CALL, T0)
        t = T0 + 15 * 60 + 1
        b, ch = self._b_after_hello(env, now=t)
        self.assertEqual(b.feed(f'NEG CODE {md5(ch, code)}', t), ['NEG NO auth'])

    def test_code_still_valid_before_15_minutes(self):
        env = env_b()
        code = env['codes'].issue(A_CALL, T0)
        t = T0 + 15 * 60 - 5
        b, ch = self._b_after_hello(env, now=t)
        self.assertEqual(b.feed(f'NEG CODE {md5(ch, code)}', t), ['NEG AUTH OK'])

    def test_code_of_another_call(self):
        env = env_b()
        code = env['codes'].issue('MD3BBS', T0)
        b, ch = self._b_after_hello(env)
        self.assertEqual(b.feed(f'NEG CODE {md5(ch, code)}', T0), ['NEG NO auth'])

    def test_same_code_twice(self):
        env = env_b()
        code = env['codes'].issue(A_CALL, T0)
        b, ch = self._b_after_hello(env)
        self.assertEqual(b.feed(f'NEG CODE {md5(ch, code)}', T0), ['NEG AUTH OK'])
        env['busy'].discard(A_CALL)
        t = T0 + 10
        b2, ch2 = self._b_after_hello(env, now=t)
        self.assertEqual(b2.feed(f'NEG CODE {md5(ch2, code)}', t), ['NEG NO auth'])

    def test_replayed_answer_of_an_old_challenge(self):
        # the answer of an earlier connection does not fit the new challenge
        env = env_b()
        b, ch = self._b_after_hello(env)
        old = md5(ch, SF_PW)
        b.feed(old, T0)
        env['busy'].discard(A_CALL)
        t = T0 + 30
        b2, ch2 = self._b_after_hello(env, now=t)
        self.assertNotEqual(ch, ch2)
        self.assertEqual(b2.feed(f'NEG AUTH {old}', t), ['NEG NO auth'])

    def test_rate_3_per_day(self):
        env = env_b()
        outs = []
        for i in range(4):
            env['busy'].discard(A_CALL)
            b = F.NegB(A_CALL, env, T0 + i * 60)
            outs.append(b.start('FWDNEG 1', T0 + i * 60))
            if b.state != F.S_ABORT:
                b.close()
        self.assertTrue(all(o and o[0].startswith('NEG HELLO') for o in outs[:3]), outs)
        self.assertEqual(outs[3], ['NEG NO rate'])

    def test_one_hour_silence_after_auth(self):
        env = env_b()
        b, ch = self._b_after_hello(env)
        b.feed(f'NEG AUTH {md5(ch, "falsch")}', T0)
        env['busy'].discard(A_CALL)
        b2 = F.NegB(A_CALL, env, T0 + 60)
        self.assertEqual(b2.start('FWDNEG 1', T0 + 60), ['NEG NO rate'])
        env['busy'].discard(A_CALL)
        b3 = F.NegB(A_CALL, env, T0 + 3600 + 60)
        out = b3.start('FWDNEG 1', T0 + 3600 + 60)
        self.assertTrue(out and out[0].startswith('NEG HELLO'), out)

    def test_secret_never_on_the_line_nor_in_the_log(self):
        env = env_b()
        code = env['codes'].issue(A_CALL, T0)
        for secret in (('AUTH', SF_PW), ('CODE', code)):
            env['busy'].discard(A_CALL)
            p = Pair(env=env, secret=secret).run()
            text = '\n'.join(line for _w, line in p.wire) + '\n'.join(p.a.log_lines + p.b.log_lines)
            self.assertNotIn(secret[1], text, secret[0])
            answer = [x.split()[2] for x in p.sent('A') if x.startswith(('NEG AUTH ', 'NEG CODE '))]
            self.assertTrue(answer)
            self.assertNotIn(answer[0], '\n'.join(p.a.log_lines + p.b.log_lines), 'answer in the log')


class TestInput(unittest.TestCase):
    """ spec 2.2, 2.4, 5.3: lines and blocks """

    def _b_in_offer(self, env=None):
        env = env or env_b()
        b = F.NegB(A_CALL, env, T0)
        ch = b.start('FWDNEG 1', T0)[0].split()[3]
        self.assertEqual(b.feed(f'NEG AUTH {md5(ch, SF_PW)}', T0), ['NEG AUTH OK'])
        return b

    def _feed(self, b, lines):
        out = []
        for line in lines:
            out += b.feed(line, T0)
            if b.state == F.S_ABORT:
                break
        return out

    def test_line_too_long(self):
        b = self._b_in_offer()
        out = self._feed(b, [f'NEG HADDR {A_HADDR}', 'NEG DIST ' + 'X' * 200, 'NEG END'])
        self.assertEqual(out, ['NEG NO proto'])

    def test_line_of_200_is_fine(self):
        b = self._b_in_offer()
        filler = 'NEG ZZFUTURE ' + 'x' * (200 - len('NEG ZZFUTURE '))
        self.assertEqual(len(filler), 200)
        out = self._feed(b, [f'NEG HADDR {A_HADDR}', filler, 'NEG END'])
        self.assertNotIn('NEG NO proto', out)

    def test_control_characters(self):
        for bad in ('\x07', '\x1b[1m', '\x00', '\x7f', '\xe4'):
            with self.subTest(repr(bad)):
                b = self._b_in_offer()
                out = self._feed(b, [f'NEG HADDR {A_HADDR}', f'NEG DIST ALL{bad}', 'NEG END'])
                self.assertEqual(out, ['NEG NO proto'])

    def test_unknown_keys_ignored(self):
        b = self._b_in_offer()
        out = self._feed(b, [f'NEG HADDR {A_HADDR}', 'NEG PORTS 1,2', 'NEG ZUKUNFT etwas', 'NEG PN yes', 'NEG END'])
        self.assertIn(out[0], ('NEG ACCEPT', 'NEG COUNTER'), out)

    def test_unknown_keys_count_to_40(self):
        b = self._b_in_offer()
        lines = [f'NEG HADDR {A_HADDR}'] + [f'NEG ZUKUNFT{i} x' for i in range(39)] + ['NEG END']
        self.assertEqual(len(lines), 41)
        out = self._feed(b, lines)
        self.assertEqual(out, ['NEG NO proto'])

    def test_40_lines_with_end_are_fine(self):
        b = self._b_in_offer()
        lines = [f'NEG HADDR {A_HADDR}'] + [f'NEG ZUKUNFT{i} x' for i in range(38)] + ['NEG END']
        self.assertEqual(len(lines), 40)
        out = self._feed(b, lines)
        self.assertIn(out[0], ('NEG ACCEPT', 'NEG COUNTER'), out)

    def test_missing_haddr(self):
        b = self._b_in_offer()
        self.assertEqual(self._feed(b, ['NEG PN yes', 'NEG END']), ['NEG NO proto'])

    def test_bad_haddr(self):
        for bad in ('X' * 41, 'MD1 BBS'):
            with self.subTest(bad):
                b = self._b_in_offer()
                out = self._feed(b, [f'NEG HADDR {bad}', 'NEG END'])
                self.assertEqual(out[-1:], ['NEG NO proto'], out)

    def test_missing_pn_bl_mean_no_and_missing_lists_mean_all(self):
        b = self._b_in_offer(env_b(caps=caps_b()))
        out = self._feed(b, [f'NEG HADDR {A_HADDR}', 'NEG END'])
        self.assertIn('NEG ACCEPT', out, out)
        summ = [x for x in out if x.startswith('NEG SUMMARY')]
        self.assertEqual(len(summ), 2, out)
        line_ba = next(x for x in summ if 'B<A' in x)
        self.assertRegex(line_ba, r'PN=(no|nein|0)\b')
        self.assertRegex(line_ba, r'BL=(no|nein|0)\b')
        self.assertRegex(line_ba, r'DIST=(\s|$)')
        self.assertRegex(line_ba, r'WINDOW=(\s|$)')

    def test_garbage_instead_of_neg(self):
        b = self._b_in_offer()
        self.assertEqual(self._feed(b, ['HALLO WELT']), ['NEG NO proto'])

    def test_path_calls_only(self):
        for path in (('192.0.2.1',), ('host.example.org',), ('MD7NOD', '10.0.0.1')):
            with self.subTest(path):
                b = self._b_in_offer()
                out = self._feed(b, [f'NEG HADDR {A_HADDR}', 'NEG PATH ' + ','.join(path), 'NEG END'])
                self.assertEqual(out[-1:], ['NEG NO proto'], out)

    def test_path_missing_or_empty_is_no_error(self):
        for lines in ([], ['NEG PATH']):
            with self.subTest(lines):
                b = self._b_in_offer()
                out = self._feed(b, [f'NEG HADDR {A_HADDR}'] + lines + ['NEG END'])
                self.assertNotIn('NEG NO proto', out)
                self.assertIn(out[0], ('NEG ACCEPT', 'NEG COUNTER'))

    def test_send_path_switch(self):
        on = Pair(send_path=True).run()
        off = Pair(send_path=False).run()
        self.assertTrue(any(x.startswith('NEG PATH') for x in on.sent('A')))
        self.assertFalse(any(x.startswith('NEG PATH') for x in off.sent('A')))
        self.assertEqual(off.b.state, F.S_DONE, off.wire)

    def test_offer_has_no_ports_key(self):
        p = Pair().run()
        self.assertFalse(any(x.split()[1] in ('PORT', 'PORTS') for x in p.sent('A') if x.startswith('NEG ')))

    def test_broken_counter_offer_at_a(self):
        # spec 3.2: NEG NO from A after NEG COUNTER only on form errors (proto)
        p = Pair()
        pending = p.to_b(p.a.greeting(GREETING, p.now))
        while pending and 'NEG AUTH OK' not in pending:
            pending = p.to_b(p.to_a(pending))
        offer = p.to_a(pending)
        self.assertTrue(offer and offer[-1] == 'NEG END', offer)
        out = p.to_a(['NEG COUNTER', 'NEG BIN B1', 'NEG END'])       # no HADDR
        self.assertEqual(out, ['NEG NO proto'])
        self.assertIsNone(p.a.draft)


class TestNoStoreWithoutClick(unittest.TestCase):
    """ spec 3.3, 6.2: the result is a draft on both sides, nothing entered by the negotiation itself """

    def test_draft_only(self):
        p = Pair().run()
        for side in (p.a, p.b):
            self.assertIsInstance(side.draft, dict)
        # the core has no storage: the env of B is unchanged apart from busy/rate
        self.assertEqual(sorted(p.env), sorted(env_b()))

    def test_no_draft_after_abort(self):
        for env in (env_b(enabled=False), env_b(via_digi=True), env_b(sf_password=lambda c: 'anders')):
            p = Pair(env=env).run()
            self.assertIsNone(p.a.draft)
            self.assertIsNone(p.b.draft)


class TestForeignBox(unittest.TestCase):
    """ spec 3.1, 8: A sends FWDNEG only after the PoPT SID; a foreign answer ends it without consequences """

    def test_no_popt_sid_nothing_sent(self):
        for greeting in ('[FBB-7.00-AB1FHMR$]\rHallo\r', '[BPQ-6.0.24-B1FWIHJM$]\r', '[OpenBCM-1.08-AB1FHMRX$]\r',
                         'Welcome\r', '[PoPTBOX-2.127-BFMH]\r', 'PoPTBOX-2.127-BFMH$\r'):
            with self.subTest(greeting):
                a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
                self.assertEqual(a.greeting(greeting, T0), [])
                # the greeting is over (prompt): the caller ends it, A sends nothing at all, not even NEG NO
                self.assertEqual(a.no_sid(), [])
                self.assertTrue(a.disconnect)
                self.assertIsNone(a.draft)

    # TESTWACHE 22.12. (FWD-F1, fixed by DEV-BBS): A in CONNECT without a PoPT SID ends after one step (120 s)
    # without any command (spec 3.1/4)
    def test_connect_step_timeout_without_sid(self):
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
        self.assertEqual(a.greeting('[FBB-7.00-AB1FHMR$]\r', T0), [])
        later = a.tick(T0 + F.STEP_S + 1)
        self.assertFalse([x for x in later if x.startswith(('FWDNEG', 'NEG'))], later)
        self.assertTrue(a.disconnect)
        self.assertIsNone(a.draft)

    def test_popt_sid_anywhere_in_greeting(self):
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
        self.assertEqual(a.greeting('Willkommen\r[PoPTBOX-2.127-BFMH$]\r>\r', T0), ['FWDNEG 1'])

    def test_unknown_command_answer(self):
        # B is a PoPT box without FWDNEG (or FWDNEG off and answers as to an unknown command)
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
        a.greeting(GREETING, T0)
        out = a.feed('Unbekannter Befehl: FWDNEG', T0)
        self.assertNotIn('NEG AUTH', ' '.join(out))
        # spec 3.1.3 (N3, DEV-BBS): lines without 'NEG ' are skipped; one step without NEG HELLO ends it silently
        out += a.tick(T0 + F.STEP_S + 1)
        self.assertFalse([x for x in out if x.startswith(('FWDNEG', 'NEG'))], out)
        self.assertEqual(a.state, F.S_ABORT)
        self.assertTrue(a.disconnect)
        self.assertIsNone(a.draft)

    def test_no_sid_helper(self):
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), T0)
        self.assertEqual(a.no_sid(), [])
        self.assertTrue(a.disconnect)


def radio_run(hoeren: str, seed: int):
    """ one negotiation over the radio channel model -> (NegA, NegB, seconds). R75 (127 a F5, KOORDINATION decision
        a): both sides time their steps from the L2 ack of their lines (watch_l2 / l2_check), as cliBOX and
        FwdNegLink do """
    from tests.funk_sim import FunkSim
    with FunkSim(seed=seed, hoeren=hoeren, fremd='zeitplan', peer='popt') as s:
        assert s.connect()
        ca, cb = s.a.conn, s.b.conn
        a = F.NegA(B_CALL, offer_a(), ('AUTH', SF_PW), s.clock.now)
        a.watch_l2(ca)
        env = env_b(via_digi=False)          # the 'digi' variant is a plain repeater, no via list
        box = {}
        seen = {'a': 0, 'b': 0}

        def send(conn, lines):
            if lines:
                conn.send_data(''.join(x + '\r' for x in lines).encode())

        def lines_of(conn, key):
            data = bytes(conn.rx_data)
            text = data.decode('ascii', 'replace')
            parts = text.split('\r')
            done = parts[:-1]
            new = done[seen[key]:]
            seen[key] = len(done)
            return new

        send(ca, a.greeting(GREETING, s.clock.now))

        def step():
            now = s.clock.now
            for line in lines_of(cb, 'b'):
                if 'b' not in box:
                    box['b'] = F.NegB(A_CALL, env, now)
                    box['b'].watch_l2(cb)
                    send(cb, box['b'].start(line, now))
                else:
                    send(cb, box['b'].feed(line, now))
            for line in lines_of(ca, 'a'):
                send(ca, a.feed(line, now))
            a.l2_check(ca, now)
            send(ca, a.tick(now))
            if 'b' in box:
                box['b'].l2_check(cb, now)
                send(cb, box['b'].tick(now))
            return a.done and 'b' in box and box['b'].done

        t0 = s.clock.now
        done = s.run_until(step, 1800)
        assert done, (a.state, a.reason, box.get('b') and box['b'].state)
        return a, box['b'], s.clock.now - t0


class TestOverRadio(unittest.TestCase):
    """ the negotiation over the radio channel model (tests/funk_sim.py, funk_cb_2212 timetable): the lines of A
        and B in I frames of an AX.25 link through half duplex, collisions and foreign traffic. Every line arrives
        once and in order, the step timeout (120 s, from the L2 ack) is not hit on the timetable channel """

    def test_accept_over_the_air(self):
        for hoeren, seed in (('alle', 1), ('versteckt', 2), ('digi', 3)):
            with self.subTest(hoeren=hoeren, seed=seed):
                a, b, took = radio_run(hoeren, seed)
                self.assertEqual((a.state, b.state), (F.S_DONE, F.S_DONE), (a.reason, b.reason))
                self.assertLess(took, F.TOTAL_S)

if __name__ == '__main__':
    unittest.main()
