"""
PRIO 58e FWDNEG (doc/protokolle/bbs_fwdneg.md, version 1): line parser and both state machines, two fake boxes
talking to each other. DEV-BBS unit tests; the protocol tests of DEV-Testwache (spec 9.2) come on top.
Calls, H addresses, passwords and codes invented (MD<n>xxx).
"""
import random
import unittest

import cli  # noqa: F401  (import order)
from bbs import bbs_fwdneg as fn
from cli.cli_main.login_pw import md5_response

A, B = 'MD1BBS', 'MD2BBS'
PW = 'geheim-md5-test'
T0 = 1_800_000_000.0


def offer_a(**kw):
    base = dict(haddr='MD1BBS.#AB.DEU.EU', path=['MD7NOD'], bin_caps=['B', 'B1', 'B2'], pn=True, bl=True,
                dist=['DEU'], topic=[], window='22:00-06:00')
    base.update(kw)
    return fn.new_offer(**base)


def caps_b(**kw):
    base = dict(haddr='MD2BBS.#AB.DEU.EU', path=[], bin_caps=['B', 'B1', 'B2'], pn=True, bl=True,
                dist=['EU'], topic=['ALLE'], window='')
    base.update(kw)
    return fn.new_offer(**base)


def env_b(**kw):
    env = dict(enabled=True, via_digi=False, blocked=set(), sf_password=lambda call: PW if call == A else '',
               codes=fn.OneTimeCodes(rng=random.Random(1)), rate=fn.RateGuard(), busy=set(), caps=caps_b(),
               rng=random.Random(2))
    env.update(kw)
    return env


class Pair:
    """ two boxes, lines pass in order until both are quiet """

    def __init__(self, env=None, offer=None, secret=('AUTH', PW), now=T0):
        self.env = env or env_b()
        self.a = fn.NegA(B, offer or offer_a(), secret, now=now)
        self.b = fn.NegB(A, self.env, now=now)
        self.wire = []                      # (sender, line)
        self.now = now

    def run(self):
        to_b = self.a.greeting('PoPT 2.127.58 [PoPTBOX-2.127.58-BFMH$]\r', self.now)
        first = True
        while to_b:
            to_a = []
            for line in to_b:
                self.wire.append(('A', line))
                if first:
                    to_a += self.b.start(line, self.now)
                    first = False
                else:
                    to_a += self.b.feed(line, self.now)
            to_b = []
            for line in to_a:
                self.wire.append(('B', line))
                to_b += self.a.feed(line, self.now)
        return self


class TestLines(unittest.TestCase):

    def test_line_rules(self):
        self.assertTrue(fn.line_ok('NEG PN yes'))
        for bad in ('x' * 201, 'NEG PN\x07yes', 'NEG ÄÖ', None, b'NEG'):
            self.assertFalse(fn.line_ok(bad), bad)

    def test_sid(self):
        self.assertTrue(fn.is_popt_sid('Hallo [PoPTBOX-2.127.58-BFMH$] >'))
        for text in ('[FBB-7.0.10-AB1FHMRX$]', '[PoPTBOX-2.1-BFMH]', 'PoPTBOX', ''):
            self.assertFalse(fn.is_popt_sid(text), text)

    def test_offer_round_trip(self):
        off = offer_a()
        block = fn.OfferBlock()
        lines = fn.encode_offer(off)
        self.assertEqual(lines[-1], 'NEG END')
        for line in lines:
            done = block.add(*fn.split_neg(line))
        self.assertTrue(done)
        self.assertEqual(block.offer(), off)

    def test_no_path_with_switch_off(self):
        self.assertFalse(any(x.startswith('NEG PATH') for x in fn.encode_offer(offer_a(), send_path=False)))

    def test_missing_and_empty_values(self):
        block = fn.OfferBlock()
        for line in ('NEG HADDR MD1BBS.#AB.DEU.EU', 'NEG DIST', 'NEG FUTUREKEY 7', 'NEG END'):
            block.add(*fn.split_neg(line))
        off = block.offer()
        self.assertEqual((off['pn'], off['bl'], off['dist'], off['window'], off['path']), (False, False, [], '', []))

    def test_bad_offers(self):
        bad_sets = [
            ['NEG PN yes'],                                 # HADDR missing
            ['NEG HADDR MD1BBS', 'NEG BIN B,B7'],
            ['NEG HADDR MD1BBS', 'NEG PN vielleicht'],
            ['NEG HADDR MD1BBS', 'NEG WINDOW 25:00-01:00'],
            ['NEG HADDR MD1BBS', 'NEG PATH MD7NOD,192.0.2.1'],
            ['NEG HADDR .#AB.DEU.EU'],
            ['NEG HADDR MD1BBS', 'NEG HADDR MD3BBS'],
        ]
        for lines in bad_sets:
            block = fn.OfferBlock()
            with self.subTest(lines=lines):
                with self.assertRaises(fn.NegError) as cm:
                    for line in lines + ['NEG END']:
                        block.add(*fn.split_neg(line))
                    block.offer()
                self.assertEqual(cm.exception.reason, fn.R_PROTO)

    def test_block_limit(self):
        block = fn.OfferBlock()
        with self.assertRaises(fn.NegError):
            for i in range(fn.BLOCK_MAX + 1):
                block.add(f'X{i}', '')


class TestSequence(unittest.TestCase):

    def test_accept(self):
        p = Pair().run()
        self.assertEqual((p.a.state, p.b.state), (fn.S_DONE, fn.S_DONE))
        self.assertTrue(p.a.disconnect)
        sent = [line for _who, line in p.wire]
        self.assertEqual(sent[0], 'FWDNEG 1')
        self.assertIn('NEG ACCEPT', sent)
        b_sum = sent.index('NEG SUMMARY A<B PN=yes BL=yes DIST= TOPIC= WINDOW=22:00-06:00')
        a_sum = len(sent) - 3
        self.assertLess(b_sum, a_sum)                       # B first
        self.assertEqual(p.b.draft['haddr'], 'MD1BBS.#AB.DEU.EU')
        self.assertEqual(p.b.draft['path'], ['MD7NOD'])
        self.assertEqual(p.a.draft['dist_out'], ['DEU'])
        self.assertEqual(p.b.draft['dist_out'], [])
        self.assertEqual(p.env['busy'], set())

    def test_counter(self):
        env = env_b(caps=caps_b(bin_caps=['B1'], bl=False))
        p = Pair(env=env).run()
        sent = [line for _who, line in p.wire]
        self.assertIn('NEG COUNTER', sent)
        self.assertEqual((p.a.state, p.b.state), (fn.S_DONE, fn.S_DONE))
        self.assertEqual(p.a.draft['haddr'], 'MD2BBS.#AB.DEU.EU')
        self.assertEqual((p.a.draft['bin'], p.a.draft['bl'], p.b.draft['bl']), (['B1'], False, False))
        self.assertEqual(p.a.draft['dist_out'], [])

    def test_code_access(self):
        env = env_b(sf_password=lambda call: '')
        code = env['codes'].issue(A, now=T0)
        p = Pair(env=env, secret=('CODE', code)).run()
        self.assertEqual(p.b.state, fn.S_DONE)
        self.assertNotIn(code, ' '.join(line for _w, line in p.wire))
        self.assertNotIn(code, ' '.join(p.a.log_lines + p.b.log_lines))

    def test_password_never_on_the_wire(self):
        p = Pair().run()
        self.assertNotIn(PW, ' '.join(line for _w, line in p.wire))
        hello = [line for who, line in p.wire if line.startswith('NEG HELLO')][0]
        answer = [line for who, line in p.wire if line.startswith('NEG AUTH ') and who == 'A'][0]
        self.assertEqual(answer, f'NEG AUTH {md5_response(hello.split()[3], PW)}')
        self.assertNotIn(answer.split()[2], ' '.join(p.a.log_lines + p.b.log_lines))


class TestRefuse(unittest.TestCase):

    def refused(self, env, secret=('AUTH', PW)):
        p = Pair(env=env, secret=secret).run()
        self.assertEqual((p.a.state, p.b.state), (fn.S_ABORT, fn.S_ABORT))
        self.assertIsNone(p.a.draft)
        self.assertIsNone(p.b.draft)
        return p, [line for who, line in p.wire if who == 'B'][-1]

    def test_off_by_default(self):
        env = env_b()
        del env['enabled']
        self.assertEqual(self.refused(env)[1], 'NEG NO off')

    def test_digi(self):
        self.assertEqual(self.refused(env_b(via_digi=True))[1], 'NEG NO digi')

    def test_sysop_block(self):
        self.assertEqual(self.refused(env_b(blocked={A}))[1], 'NEG NO sysop')

    def test_wrong_password_and_quiet(self):
        env = env_b()
        p, last = self.refused(env, secret=('AUTH', 'falsch'))
        self.assertEqual(last, 'NEG NO auth')
        self.assertEqual(p.a.reason, fn.R_AUTH)
        self.assertEqual(self.refused(env)[1], 'NEG NO rate')    # 1 h quiet
        self.assertEqual(env['busy'], set())

    def test_unknown_call_has_no_password(self):
        env = env_b(sf_password=lambda call: '')
        self.assertEqual(self.refused(env)[1], 'NEG NO auth')

    def test_codes(self):
        env = env_b(sf_password=lambda call: '')
        old = env['codes'].issue(A, now=T0 - fn.CODE_TTL_S - 1)
        self.assertEqual(self.refused(env, secret=('CODE', old))[1], 'NEG NO auth')
        env = env_b(sf_password=lambda call: '')
        other = env['codes'].issue('MD3BBS', now=T0)
        self.assertEqual(self.refused(env, secret=('CODE', other))[1], 'NEG NO auth')
        env = env_b(sf_password=lambda call: '')
        code = env['codes'].issue(A, now=T0)
        Pair(env=env, secret=('CODE', code)).run()
        self.assertEqual(self.refused(env, secret=('CODE', code))[1], 'NEG NO auth')    # used once

    def test_rate_per_day(self):
        env = env_b()
        for _ in range(fn.RATE_PER_DAY):
            self.assertEqual(Pair(env=env).run().b.state, fn.S_DONE)
        self.assertEqual(self.refused(env)[1], 'NEG NO rate')

    def test_busy(self):
        env = env_b(busy={A})
        self.assertEqual(self.refused(env)[1], 'NEG NO busy')
        self.assertEqual(env['busy'], {A})                       # the running one keeps it

    def test_version(self):
        b = fn.NegB(A, env_b(), now=T0)
        self.assertEqual(b.start('FWDNEG 0', T0), ['NEG NO version'])
        b = fn.NegB(A, env_b(), now=T0)
        self.assertTrue(b.start('FWDNEG 7', T0)[0].startswith('NEG HELLO 1 '))


class TestInput(unittest.TestCase):

    def b_after_auth(self):
        b = fn.NegB(A, env_b(), now=T0)
        hello = b.start('FWDNEG 1', T0)[0]
        self.assertEqual(b.feed(f'NEG AUTH {md5_response(hello.split()[3], PW)}', T0), ['NEG AUTH OK'])
        return b

    def test_long_line_and_control(self):
        for line in ('NEG HADDR ' + 'X' * 200, 'NEG HADDR MD1BBS\x1b'):
            b = self.b_after_auth()
            self.assertEqual(b.feed(line, T0), ['NEG NO proto'])
            self.assertTrue(b.disconnect)

    def test_unknown_keys_ignored(self):
        b = self.b_after_auth()
        self.assertEqual(b.feed('NEG FUTURE 1', T0), [])
        self.assertEqual(b.state, fn.S_OFFER)

    def test_too_many_lines(self):
        b = self.b_after_auth()
        out = []
        for i in range(fn.BLOCK_MAX + 1):
            out += b.feed(f'NEG X{i} 1', T0)
        self.assertEqual(out, ['NEG NO proto'])

    def test_missing_end_times_out(self):
        """ spec 4/5.3 (S7): NEG END within 120 s from the block start (AUTH OK at T0), not from the last line """
        b = self.b_after_auth()
        b.feed('NEG HADDR MD1BBS.#AB.DEU.EU', T0 + 10)
        b.feed('NEG PN 1', T0 + 100)
        self.assertEqual(b.tick(T0 + fn.STEP_S - 1), [])
        self.assertEqual(b.tick(T0 + fn.STEP_S + 1), ['NEG NO timeout'])
        self.assertIsNone(b.draft)

    def test_block_limit_in_every_block(self):
        """ spec 2.2 (S7b): 40 lines per block also in the summary block, unknown keywords count """
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=T0)
        a.greeting('[PoPTBOX-2.120.1-BFMH$]', T0)
        a.state = fn.S_SUMMARY
        out = []
        for i in range(fn.BLOCK_MAX + 1):
            out += a.feed(f'NEG X{i} 1', T0)
        self.assertEqual(out, ['NEG NO proto'])

    def test_whole_negotiation_limit(self):
        b = self.b_after_auth()
        now = T0
        for _ in range(6):
            now += fn.STEP_S - 1
            b.feed('NEG FUTURE 1', now)
        self.assertEqual(b.tick(now + 1), ['NEG NO timeout'])

    def test_a_wrong_summary(self):
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=T0)
        a.greeting('[PoPTBOX-2.127.58-BFMH$]', T0)
        a.feed('NEG HELLO 1 1234567890', T0)
        a.feed('NEG AUTH OK', T0)
        a.feed('NEG ACCEPT', T0)
        a.feed('NEG SUMMARY A<B PN=no BL=yes DIST= TOPIC= WINDOW=', T0)
        a.feed('NEG SUMMARY B<A PN=yes BL=yes DIST= TOPIC= WINDOW=', T0)
        self.assertEqual(a.feed('NEG END', T0), ['NEG NO proto'])
        self.assertIsNone(a.draft)


class TestForeign(unittest.TestCase):

    def test_no_sid_nothing_sent(self):
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=T0)
        self.assertEqual(a.greeting('[FBB-7.0.10-AB1FHMRX$]\r>', T0), [])
        self.assertEqual(a.no_sid(), [])
        self.assertTrue(a.disconnect)
        self.assertEqual(a.reason, fn.R_FOREIGN)

    def test_unknown_command_answer(self):
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=T0)
        self.assertEqual(a.greeting('[PoPTBOX-2.120.1-BFMH$]', T0), ['FWDNEG 1'])
        self.assertEqual(a.feed('*** Unknown command', T0), [])
        self.assertFalse(a.disconnect)                          # N3: skipped until the first NEG line
        self.assertEqual(a.tick(T0 + fn.STEP_S - 1), [])
        self.assertEqual(a.feed('MD2BBS>', T0 + fn.STEP_S - 1), [])    # skipped lines do not restart the step
        self.assertEqual(a.tick(T0 + fn.STEP_S + 1), [])        # one step without NEG HELLO: without a word
        self.assertTrue(a.disconnect)
        self.assertEqual(a.reason, fn.R_FOREIGN)
        self.assertIsNone(a.draft)

    def test_hello_noise_bounded(self):
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=T0)
        a.greeting('[PoPTBOX-2.120.1-BFMH$]', T0)
        for n in range(fn.BLOCK_MAX):
            self.assertEqual(a.feed(f'text {n}' if n % 2 else 'Gr\xfc\xdfe', T0), [])
        self.assertFalse(a.disconnect)
        self.assertEqual(a.feed('one more', T0), [])
        self.assertEqual((a.disconnect, a.reason), (True, fn.R_FOREIGN))

    def test_rate_quiet_bounded(self):
        """ N4: ended silences are forgotten once there are many """
        rg = fn.RateGuard()
        for n in range(1001):
            rg.auth_failed(f'MD{n % 10}X{n:03d}', T0)
        rg.auth_failed('MD1NEW', T0 + fn.AUTH_QUIET_S + 1)
        self.assertEqual(list(rg._quiet), ['MD1NEW'])
        self.assertFalse(rg.allow('MD1NEW', T0 + fn.AUTH_QUIET_S + 2))


if __name__ == '__main__':
    unittest.main()
