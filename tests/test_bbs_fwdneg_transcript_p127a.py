"""PRIO 127 a F6 (R75, spec bbs_netx.md 3.1, bbs_fwdneg.md 3.4): the transcript of the last 10 negotiations for the
window - the lines of both ways, the answer of NEG AUTH / NEG CODE as ***, the challenge as **********, no foreign
text (C-text, prompts), bounded per run; memory only. Invented calls MD<n>xxx, invented secrets."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import re
import unittest

from bbs import bbs_fwdneg as fn
from tests import test_bbs_fwdneg_store_p127a as store_tests
from tests.test_bbs_fwdneg import A, B, PW, Pair, env_b

HEX32 = re.compile(r'[0-9a-f]{32}')
CHALLENGE = re.compile(r'\b\d{10}\b')


class TestMask(unittest.TestCase):
    def test_masked(self):
        cases = {'NEG AUTH 0123456789abcdef0123456789abcdef': 'NEG AUTH ***',
                 'NEG CODE 0123456789abcdef0123456789abcdef': 'NEG CODE ***',
                 'NEG auth 0123': 'NEG AUTH ***', 'NEG AUTH OK': 'NEG AUTH OK', 'NEG CODE': 'NEG CODE',
                 'NEG HELLO 1 0115244939': 'NEG HELLO 1 **********', 'NEG HELLO 0115244939': 'NEG HELLO **********',
                 'NEG ACCEPT': 'NEG ACCEPT', 'FWDNEG 1': 'FWDNEG 1', 'Willkommen bei MD2BBS': '(other line)',
                 'NEG NO auth': 'NEG NO auth', 'NEG NO Kaputt <b>': 'NEG NO other', 'NEG NO': 'NEG NO',
                 'NEG XYZ geheim': '(unknown NEG line)', 'NEG HADDR MD2BBS.#AB': 'NEG HADDR MD2BBS.#AB',
                 'NEG WINDOW 22:00-06:00': 'NEG WINDOW 22:00-06:00',
                 'NEG PN\x07yes': '(broken line)', 'x' * 300: '(broken line)', None: '(broken line)'}
        for line, want in cases.items():
            with self.subTest(line=line):
                self.assertEqual(fn.masked(line), want)


class TestAddresses(unittest.TestCase):
    """ SECURITY>BBS-91: an IP address in a line of the other side is masked (the transcript goes to a remote admin
        past leaks.ADDR_KEY) """
    def test_ip_masked(self):
        for line in ('NEG PATH 192.0.2.17', 'NEG HADDR 198.51.100.7.#AB.DEU', 'NEG DIST 2001:db8::5,EU',
                     'NEG SUMMARY A<B PN=yes DIST=203.0.113.9'):
            with self.subTest(line=line):
                out = fn.masked(line)
                for ip in ('192.0.2.17', '198.51.100.7', '2001:db8::5', '203.0.113.9'):
                    self.assertNotIn(ip, out)
                self.assertTrue(out.startswith(line.split(' ')[0] + ' ' + line.split(' ')[1]))

    def test_no_false_mask(self):
        for line in ('NEG HELLO 1 **********', 'NEG BIN B,B1,B2', 'NEG HADDR MD2BBS.#AB.DEU.EU', 'FWDNEG 1'):
            self.assertEqual(fn.masked(line), line)


class TestTranscript(unittest.TestCase):
    def assert_clean(self, lines, *secrets):
        text = '\n'.join(lines)
        self.assertIsNone(HEX32.search(text), text)
        self.assertIsNone(CHALLENGE.search(text), text)
        for secret in secrets:
            self.assertNotIn(secret, text)

    def test_both_sides_masked(self):
        p = Pair().run()
        for neg in (p.a, p.b):
            with self.subTest(side=type(neg).__name__):
                lines = neg.transcript_lines()
                self.assert_clean(lines, PW)
                self.assertTrue(any(x.endswith('> NEG AUTH ***') or x.endswith('< NEG AUTH ***') for x in lines))
                self.assertTrue(any('NEG HELLO 1 **********' in x for x in lines))
                self.assertTrue(any('NEG END' in x for x in lines))
        self.assertEqual(p.a.transcript_lines()[0], '+0s > FWDNEG 1')
        self.assertEqual(p.b.transcript_lines()[0], '+0s < FWDNEG 1')

    def test_one_time_code_masked(self):
        env = env_b()
        code = env['codes'].issue(A, 0)
        p = Pair(env=env, secret=('CODE', code), now=1).run()
        self.assertEqual(p.a.state, fn.S_DONE)
        self.assert_clean(p.a.transcript_lines() + p.b.transcript_lines(), code, PW)

    def test_foreign_text_not_kept(self):
        a = fn.NegA(B, fn.new_offer(haddr='MD1BBS.#AB.DEU.EU'), ('AUTH', PW), now=0)
        a.greeting('[PoPTBOX-2.1-B$]', 0)
        a.feed('Hallo, hier ist die Box von Erika Musterfrau, Tel. 0123 456789', 1)
        self.assertEqual(a.transcript_lines(), ['+0s > FWDNEG 1', '+1s < (other line)'])

    def test_bounded(self):
        a = fn.NegA(B, fn.new_offer(haddr='MD1BBS.#AB.DEU.EU'), ('AUTH', PW), now=0)
        a.greeting('[PoPTBOX-2.1-B$]', 0)
        a.state = fn.S_SUMMARY                                  # unknown keys are skipped, not an abort
        for i in range(fn.TRANSCRIPT_LINES + 7):
            a._step_lines = 0                                   # past the block limit (40) of one step
            a.feed(f'NEG X{i} {"y" * 150}', 2)
        lines = a.transcript_lines()
        self.assertEqual(len(lines), fn.TRANSCRIPT_LINES + 1)
        self.assertEqual(lines[-1], '(+8 more lines)')

    def test_timeout_line_kept(self):
        a = fn.NegA(B, fn.new_offer(haddr='MD1BBS.#AB.DEU.EU'), ('AUTH', PW), now=0)
        a.greeting('[PoPTBOX-2.1-B$]', 0)
        a.feed('NEG HELLO 1 0115244939', 1)
        a.tick(fn.STEP_S + 5)
        self.assertEqual(a.transcript_lines()[-1], f'+{fn.STEP_S + 5}s > NEG NO timeout')


class TestBox(store_tests.Folder):
    box = store_tests.TestBox.box

    def test_last_ten_in_the_status(self):
        b = self.box(persist=False)
        for i in range(12):
            p = Pair(secret=('AUTH', PW if i % 2 else 'falsch')).run()
            b.fwdneg_begin(p.b, 'B')
            b.fwdneg_end(p.b, 'B')
        kept = b.get_fwdneg_status()['transcripts']
        self.assertEqual(len(kept), b.FWDNEG_TRANSCRIPTS)
        self.assertEqual([t['result'] for t in kept[:2]], ['done', 'NO auth'])     # newest first
        self.assertEqual(set(kept[0]), {'call', 'side', 'result', 'time', 'lines'})
        self.assertNotIn('falsch', json.dumps(kept))
        self.assertNotIn(PW, json.dumps(kept))
        kept[0]['lines'].append('x')                                              # a copy
        self.assertNotIn('x', b.get_fwdneg_status()['transcripts'][0]['lines'])

    def test_never_in_the_file(self):
        b = self.box()
        p = Pair().run()
        b.fwdneg_begin(p.a, 'A')
        b.fwdneg_end(p.a, 'A')
        b._fwdneg_flush()
        with open(f'{self.dir}/bbs_fwdneg.json', encoding='utf-8') as fh:
            self.assertNotIn('NEG', fh.read())

    def test_status_size_worst_case(self):
        """ 10 full transcripts (48 lines of 200 characters), 50 results: far under the wire limit """
        from core.ui_port import wire
        b = self.box(persist=False)
        for i in range(b.FWDNEG_TRANSCRIPTS):
            a = fn.NegA(f'MD{i % 9 + 1}B{i:02d}', {}, ('AUTH', PW), now=0)
            a.greeting('[PoPTBOX-2.1-B$]', 0)
            a.state = fn.S_SUMMARY
            for k in range(fn.TRANSCRIPT_LINES + 3):
                a._step_lines = 0
                a.feed('NEG X ' + 'y' * 190, 1)
            self.assertEqual(len(a.transcript), fn.TRANSCRIPT_LINES)
            a.state, a.reason = fn.S_ABORT, fn.R_PROTO
            b.fwdneg_begin(a, 'A')
            b.fwdneg_end(a, 'A')
        for i in range(60):
            b._fwdneg_shared()['store'].add_result(f'MD1C{i:02d}', 'B', 'NO auth')
        size = len(wire.dumps(b.get_fwdneg_status()).encode('utf-8'))
        self.assertLess(size, 160 * 1024)
        self.assertLess(size, wire.MAX_TEXT_BYTES)


if __name__ == '__main__':
    unittest.main()
