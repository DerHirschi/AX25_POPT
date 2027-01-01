"""
TESTWACHE-225 (user 31.12., "lass auch C-Texte oder random Daten durch den Test laufen, damit ausgeschlossen ist, dass
er was Falsches erkennt"): false hits of the onward connect detection (ax25/ax25_l3/fwd_connect.py, onward_rx).
Where no genuine onward connect happens, fwd_state / onward_rx takes no hop, gives none back, learns nothing:
the call, alias, hop stack, user DB / CLI re-init, route check and (in a read window) the learnt prompts stay as they
were. User rules: a bare 'Connected' only with an open C; a reconnect only at a line start, never quoted nor in a read
window; a route only after the prompt confirms it; prompts are learnt.
Inputs, states and oracle: tests/fwd_false_hits_gen.py. A case the oracle finds genuine (random data formed a real
answer by chance) is excluded and counted.

Standard form: the templates cut at every position (states in turn), J83 bait mails cut at every position (read
window), FUZZ_N random cases (POPT_FUNK_FWD_FUZZ_N, default 20000) from the seed POPT_FUNK_FWD_FUZZ_SEED (default
fixed). Long form: POPT_FUNK_TEST_CORPUS (a folder in the copy root with the anonymised captures) adds their payloads
in every state; a larger POPT_FUNK_FWD_FUZZ_N for night runs.
A hit prints its state, seed (replay: case_of(seed)), input (repr) and the change. Known findings are tolerated only
by their exact picture; since GCV-100..112 are on the base (TESTWACHE-230) there is none left: every hit is red.
A hit (coordination 31.12.) is a hop taken, given back or learnt, or a route change. An expectation that ends
(fwd.expect, fwd.typed_word of GCV-110 go to None / empty) is none; one newly set or changed is. A candidate (GCV-103 read_back,
GCV-107/110 answer_cand: waits for the prompt, no hop) is allowed and counted.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import collections
import os
import random
import re
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # the helpers next to this file (as -s tests)
import fwd_connect_matrix as M  # noqa: E402
import fwd_false_hits_gen as G  # noqa: E402
from ax25.ax25_l3 import ax25Connection, fwd_connect
from ax25.ax25_l3.fwd_connect import prompt_shape

SEED = os.environ.get('POPT_FUNK_FWD_FUZZ_SEED', '') or '20261231'
FUZZ_N = int(os.environ.get('POPT_FUNK_FWD_FUZZ_N', '') or 20000)
CORPUS = os.environ.get('POPT_FUNK_TEST_CORPUS', '')
SHOW = 25
_WEAK = [False]
_BASE = frozenset(('hops', 'route', 'route_result', 'prompts', 'rx_buf', 'rx_broken', 'rx_mon_carry', 'tx_tail',
                   'tx_broken', 'typed_until', 'read_until', 'side_stop'))
_VOLATILE = ('until', 'buf', 'tail', 'broken', 'carry')
_EXPECT = ('fwd.expect', 'fwd.typed_word')              # may end (-> None / empty), never be set or changed
_CANDIDATE = ('fwd.read_back', 'fwd.answer_cand')       # allowed while no hop follows (TESTWACHE-227)
_EMPTY = frozenset(('None', "''", '{}', '[]', '()', 'False', '0.0'))
_LAST = {}

# J83 bait mails (read window): status lines of the link's calls in the mail text, cut at every position
BAIT = (b'Hello all,\rsee https://example.org/x\r*** reconnected to NOA:MD2NOA\rbye\r',
        b'Hello all,\rwhat do you think?\r*** reconnected to NOA:MD2NOA\r',
        b'From: MD5XYZ\rSubject: test\rDisconnected fm MD4USR\r',
        b'Msg #12 MD4USR> \rLink to MD4USR lost\r*** MD4USR disconnected\r',
        b'Re: node [MD7AB]\r\nReturned to Node NOA:MD2NOA\r\nNOA:MD2NOA} Reconnected to MD2NOA\r\n',
        b'Cost $\rItem #\rtotal}\r*** reconnected to MD2NOA\n')


def _hop_is_node(conn):
    return _WEAK[0]


def setup(state: str, rng, line_start=None) -> M.Link:
    """ the link in its state; before our line the hop's prompt is a line in work or (half of the cases) a line
        start """
    _WEAK[0] = state == 'schwach'
    link = M.Link()
    if state == 'frisch':
        return link
    link.hop(M.TARGET)
    link.rx(G.HOP_PROMPT.format(n=12).encode())
    assert link.fwd.route_result == 'confirmed', link.fwd.route_result
    if state.startswith('gelernt'):
        link.rx(b'\r' + G.HOP_PROMPT.format(n=13).encode())
        assert link.fwd.prompts.learnt, link.fwd.prompts.seen
    if rng.random() < 0.5 if line_start is None else line_start:
        link.rx(b'\r')
    if state == 'c_offen':
        link.send(f'C {G.C_TARGET}')
    elif state == 'schwach':
        link.send(rng.choice(G.WEAK_WORDS))
    elif state == 'c_alias':
        link.send(rng.choice(G.ALIAS_CMDS))     # GCV-107: an alias without known call
    elif state in G.READ_STATES:
        link.send(rng.choice(('R 12', 'RN', 'r 3', 'LM', 'READ 7', 'L')))
    return link


def snap(link: M.Link, read: bool) -> dict:
    c, f = link.conn, link.fwd
    d = dict(call=c.to_call_str, alias=c._to_call_alias, by_alias=getattr(c, 'call_by_alias', None),
             by_reconnect=getattr(c, 'call_by_reconnect', None), stack=list(f.hops),
             udb=c._set_user_db_ent.call_count, cli=c._reinit_cli.call_count, route=f.route is not None,
             route_result=f.route_result, taken=link.taken)
    for k, v in vars(f).items():            # GCV-110 'word -> call' and other learnt state: nothing new
        if k not in _BASE and not any(s in k for s in _VOLATILE):
            d['fwd.' + k] = repr(v)
    for k, v in vars(f.prompts).items():
        if k not in ('seen', 'learnt'):
            d['prompts.' + k] = repr(v)
    if read:
        d['learnt'] = repr(sorted(f.prompts.learnt.items()))
    return d


def run(state: str, items: list, setup_seed: str, no_prompt=False, line_start=None):
    """ (change or None, read window closes [tail], line in work before the input) """
    link = setup(state, random.Random(setup_seed), line_start)
    prefix = bytes(link.fwd.rx_buf)
    read = state in G.READ_STATES
    before = snap(link, read)
    closes = []
    patch = mock.patch.object(fwd_connect, 'prompt_shape', lambda tail: None) if no_prompt else mock.patch.object(
        fwd_connect, 'prompt_shape', prompt_shape)
    with patch:
        for it in items:
            if isinstance(it, tuple):
                link.send(it[1])
                continue
            was = link.fwd.reading(time.time())
            link.rx(bytes(it))
            if was and not link.fwd.reading(time.time()):
                closes.append(prompt_shape(link.fwd.rx_buf) or '')
    after = snap(link, read)
    change = {k: (before.get(k), after.get(k)) for k in set(before) | set(after) if before.get(k) != after.get(k)}
    _LAST.clear()
    for k in _EXPECT:
        if k in change and change[k][1] in _EMPTY:
            _LAST['ended'] = change.pop(k)
    for k in _CANDIDATE:
        if k in change:
            _LAST['candidate'] = change.pop(k)
    return change or None, closes, prefix


def case_of(seed: str):
    """ replay of one random case: (state, kind, items, setup seed) """
    rng = random.Random(seed)
    i = int(seed.rsplit('/', 1)[1])
    state = G.STATES[i % len(G.STATES)]
    kind = rng.choice(('bytes', 'text', 'text', 'mail'))
    return state, kind, G.items_of(rng, kind, state), seed + '/setup'


class _Fuzz(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ax25Connection, 'LOG_BOOK'), M.own_calls(),
                  mock.patch.object(ax25Connection, 'hop_is_node', _hop_is_node)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: _WEAK.__setitem__(0, False))
        self.n = 0
        self.excluded = collections.Counter()
        self.hits, self.info = [], collections.Counter()
        self.t0 = time.time()

    def check(self, state: str, items: list, setup_seed: str, seed: str, name: str):
        self.n += 1
        change, closes, prefix = run(state, items, setup_seed)
        for k in _LAST:
            self.info[k] += 1
        why = G.genuine(items, state, prefix)
        if why is not None:
            self.excluded[why.split(' ')[0]] += 1
            return
        if change is None:
            return
        self.hits.append(f'{state} seed={seed} ({name}) change={change} closes={closes[:2]!r} '
                         f'input={items!r}'[:900])

    def verdict(self, label: str):
        secs = time.time() - self.t0
        ex = sum(self.excluded.values())
        sys.stderr.write(f'\n[fwd-false-hits] {label}: cases={self.n} excluded={ex} {dict(self.excluded)} '
                         f'new={len(self.hits)} known=0 ended/candidate={dict(self.info)} {secs:.1f}s '
                         f'seed={SEED}\n')
        if self.hits:
            self.fail(f'{len(self.hits)} false hits (new), first {SHOW}:\n' + '\n'.join(self.hits[:SHOW]))
        self.assertLess(ex, max(1, self.n) * 0.5, f'oracle excludes too much: {dict(self.excluded)}')


class TestTemplates(_Fuzz):
    """ C-texts, prompts, side stops, CLI/box texts of the string table and greetings of the tests """

    def test_templates_every_cut(self):
        tpls = G.templates()
        self.assertGreater(len(tpls), 100)
        for ti, (name, data) in enumerate(tpls):
            rng = random.Random(f'{SEED}/tpl/{ti}')
            data = re.sub(rb'\r\n|\n|\r', lambda m: G.eol(rng).encode(), data)
            every = name.startswith('test:') or not name.startswith(('tab:cli_', 'tab:box_'))
            cuts = range(1, len(data)) if every else sorted(rng.sample(range(1, len(data)), min(4, len(data) - 1)))
            for k in cuts:
                state = G.STATES[(ti + k) % len(G.STATES)]
                seed = f'{SEED}/tpl/{ti}/{k}'
                self.check(state, [data[:k], data[k:]], seed, seed, name)
            for state in G.STATES:          # whole, and in random paclen frames, in every state
                seed = f'{SEED}/tpl/{ti}/{state}'
                self.check(state, [data], seed, seed, name)
                self.check(state, G.cut(rng, data), seed, seed, name)
        self.verdict('templates')

    def test_bait_mails_every_cut(self):
        """ J83 baits in a read window: nothing takes the link back (GCV-100/101/103 on the base) """
        for bi, data in enumerate(BAIT):
            for state in sorted(G.READ_STATES):
                for k in range(0, len(data)):
                    seed = f'{SEED}/bait/{bi}/{state}/{k}'
                    self.check(state, [data[:k], data[k:]] if k else [data], seed, seed, f'bait {bi}')
        self.verdict('bait mails')


class TestLiveForms(_Fuzz):
    """ TESTWACHE-226: the live answer lines (tests/test_fwd_live_answer_forms) as bait - as they are, naming a
        call of the link quoted, mid line, at a line start (answer forms) and in a read window, whole and cut """

    def test_live_lines_as_bait(self):
        rows = G.live_lines()
        if not rows:
            self.skipTest('no tests/fixtures/fwd_live_answer_forms_anon.json on this base')
        for li, (line, kind) in enumerate(rows):
            rng = random.Random(f'{SEED}/live/{li}')
            variants = [('orig', line)]
            if G._LAST_CALL.search(line):
                for call in (G.START, G.TARGET, G.HOP2):
                    bait = G.with_call(line, call)
                    variants += [('quote', G.quoted(bait, rng)), ('mid', G.midline(bait, rng)),
                                 ('start', bait)]
            for vi, (how, text) in enumerate(variants):
                data = (text + G.eol(rng)).encode('ascii', 'replace')
                for state in G.STATES:
                    if how == 'start' and kind in ('back', 'end') and state not in G.READ_STATES:
                        continue            # genuine there: a back / end line of the link's own calls
                    seed = f'{SEED}/live/{li}/{vi}/{state}'
                    k = rng.randint(1, len(data) - 1)
                    self.check(state, [data], seed, seed, f'live {kind} {how}')
                    self.check(state, [data[:k], data[k:]], seed, seed, f'live {kind} {how} cut {k}')
        self.verdict(f'live forms ({len(rows)} lines)')


class TestRandom(_Fuzz):
    def test_random(self):
        for i in range(FUZZ_N):
            seed = f'{SEED}/rnd/{i}'
            state, kind, items, setup_seed = case_of(seed)
            self.check(state, items, setup_seed, seed, kind)
        self.verdict(f'random ({FUZZ_N})')


class TestCorpus(_Fuzz):
    @unittest.skipUnless(CORPUS and os.path.isdir(CORPUS), 'long form: POPT_FUNK_TEST_CORPUS (folder in the copy '
                                                           'root with the anonymised captures)')
    def test_live_payloads(self):
        streams = G.corpus_streams(CORPUS)
        self.assertTrue(streams, CORPUS)
        for si, (name, frames) in enumerate(streams):
            for state in G.STATES:
                seed = f'{SEED}/corpus/{si}/{state}'
                self.check(state, frames, seed, seed, name)
        self.verdict(f'corpus ({len(streams)} streams)')


class TestCounterChecks(_Fuzz):
    """ the harness sees a genuine change in every state, and the oracle calls it genuine """

    def _genuine(self, state, data, items=None):
        items = items or [data]
        change, _closes, prefix = run(state, items, f'{SEED}/gegen/{state}', line_start=True)
        self.assertIsNotNone(change, (state, data))
        self.assertIsNotNone(G.genuine(items, state, prefix), (state, data))

    def test_genuine_changes(self):
        self._genuine('hop', b'*** reconnected to MD2NOA\r')
        self._genuine('gelernt', b'Disconnected fm MD4USR\r')
        self._genuine('c_offen', b'*** connected to MD3TGT\r')
        self._genuine('c_offen', b'Connected to MD3TGT\r')
        self._genuine('schwach', b'*** connected to MD7ABC\r')
        self._genuine('c_alias', b'*** connected to MD7ABC\r(1) MD7ABC BBS> ')

    def test_read_window_ends_with_our_line(self):
        """ our next other line ends the read window (7b): then a back line counts """
        change, _c, _p = run('lesen', [b'\rmail text\r', ('tx', 'X'), b'*** reconnected to MD2NOA\r'],
                             f'{SEED}/gegen/lesen')
        self.assertIsNotNone(change)

    def test_j83_bait_takes_nothing(self):
        """ GCV-100 fixed: a frame end 'Subject:' in the mail keeps the read window, the quoted end line no hop """
        items = [b'\rFrom: MD5XYZ\rSubject:', b' test\rDisconnected fm MD4USR\r']
        change, _closes, _p = run('lesen', items, f'{SEED}/gegen/j83')
        self.assertIsNone(change)

    def test_oracle_quotes_and_midline(self):
        for line in (b'> *** reconnected to MD2NOA\r', b'Re: *** reconnected to MD2NOA\r',
                     b'Connected to MD3TGT\r', b'*** connected to MD4USR\r'):
            self.assertIsNone(G.genuine([line], 'hop'), line)


if __name__ == '__main__':
    unittest.main()
