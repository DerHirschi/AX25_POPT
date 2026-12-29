"""
PRIO 178 (KOORDINATION>TESTWACHE-144): the converse host links of the replay corpus (NET/ROM L4, converse.jsonl,
svc converse_l4) through PoPT's real converse engine.

Each L4 circuit direction (origin, dest, ci, cid) is one host link of one engine per direction of the recording
('in' as the station heard it, 'out' as its partner heard it): opened at its first line, closed after its last one,
all circuits interleaved by the time of the recording (fake clock). Host lines go back to the wire with
tests/replay/converse_l4.wire (names, numbers and flags exact, texts made up of the form). Checked:
- no exception and no ERROR in the log;
- tables consistent and bounded: remote users / destinations / channels never beyond what the lines named, every
  remote user on a link that is open; after the last close no link and no remote user is left;
- every PING on a link in host state gets one PONG at once;
- run time (lines per second, printed; a budget only against a hang).

The corpus is not in the repo: POPT_FUNK_REPLAY_DIR, or on ws / ws2 POPT_FUNK_REPLAY_CI=1 (~/popt-ci/replay;
SUITE_PI=ws POPT_FUNK_REPLAY_CI=1 suite.sh test_converse_replay_corpus_p178), else the corpus classes skip. TestSynthetic runs everywhere with made-up lines (MD<n>xxx) of the same format.
"""
import logging
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cli  # noqa: F401,E402  (import order as in PoPT)
from converse.engine import ConverseEngine  # noqa: E402
from converse.hostlink import ST_HOST  # noqa: E402
from replay import corpus  # noqa: E402
from replay.converse_l4 import PREFIX, circuit, filler, wire  # noqa: E402

START = 1_797_890_000.0          # USER / AWAY carry epoch seconds near the recording
BUDGET_LPS = 300                 # lines per second at least (only against a hang; ws does some thousands)


class Clock:
    def __init__(self):
        self.t = START

    def __call__(self):
        return self.t


class LogCounter(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []

    def emit(self, record):
        if len(self.records) < 50:
            self.records.append(f'{record.levelname} {record.name}: {record.getMessage()[:200]}')


class Sink:
    """ what the engine sends on one link: only counts (2000 links in 72 h) """
    __slots__ = ('pongs', 'lines', 'bytes')

    def __init__(self):
        self.pongs = self.lines = self.bytes = 0

    def __call__(self, data):
        data = data if isinstance(data, (bytes, bytearray)) else str(data).encode('latin-1', 'replace')
        self.lines += 1
        self.bytes += len(data)
        self.pongs += data.count(PREFIX + b'PONG')


class Replay:
    """ one engine, the circuits of one direction as its host links, interleaved by time """

    def __init__(self, records, direction: str):
        """ records: a list, or a callable giving a fresh iterator (the corpus: read twice line by line, never
        loaded whole - KOORDINATION>TESTWACHE-147) """
        self.clock = Clock()
        self.engine = ConverseEngine('md9rpl', clock=self.clock)
        self.log = LogCounter()
        self.raised = []
        self.lines = self.host_lines = self.pings = self.unanswered = 0
        self.max = {'links': 0, 'remote': 0, 'dests': 0, 'channels': 0}
        self.named = {'users': set(), 'hosts': set(), 'channels': set()}
        self.orphans = 0
        self.closed_by_engine = 0
        self.circuits = self.mid = self.took_host = self.pings_all = 0
        self.seconds = 0.0
        def recs():
            source = records() if callable(records) else records
            return (r for r in source if r.get('dir') == direction)
        last, first_host = {}, {}
        for k, r in enumerate(recs()):
            last[circuit(r)] = k
            cmd = (r.get('frame') or {}).get('cmd', '')
            if cmd.startswith('host_'):
                first_host.setdefault(circuit(r), cmd)
        self.first_host = first_host
        logger = logging.getLogger('PoPT')
        logger.addHandler(self.log)
        t0 = time.monotonic()
        try:
            self._run(recs(), last)
        finally:
            self.seconds = time.monotonic() - t0
            logger.removeHandler(self.log)

    def _note(self, frame):
        args = frame.get('args') or []
        cmd = frame.get('cmd')
        for a in args:
            if isinstance(a, str):
                self.named['users'].add(a.lower())
                self.named['hosts'].add(a.lower())
            elif isinstance(a, list) and len(a) == 2 and not isinstance(a[1], int):
                self.named['users'].add(str(a[0]).lower())
                self.named['hosts'].add(str(a[1]).lower())
        if cmd in ('host_user', 'host_topi', 'host_cmsg', 'host_oper', 'host_invi', 'host_mode', 'host_away'):
            self.named['channels'].update(a for a in args if isinstance(a, int) and 0 <= a <= 32767)

    def _run(self, recs, last):
        e = self.engine
        open_ = {}
        for k, r in enumerate(recs):
            key = circuit(r)
            self.clock.t = max(self.clock.t, START + float(r.get('t', 0.0)))
            if k % 200 == 0:
                self._call(e.tick)
            link_id = open_.get(key)
            if link_id is None:
                link_id = open_[key] = f'c{k}'
                sink = Sink()
                self._call(e.link_open, link_id, sink, closer=lambda *_a: self._engine_closed(), peer='')
                open_[key + ('sink',)] = sink
                self.circuits += 1
                if self.first_host.get(key, 'host_host') != 'host_host':
                    # caught in the middle (the link was up before the recording / before a gap): the partner's
                    # HOST first, else the engine ignores its lines before the handshake (test_converse_replay)
                    self.mid += 1
                    self._call(e.link_input, link_id, PREFIX + f'HOST {key[0].lower()} PP-3.14t Admpun'.encode())
            frame = r.get('frame') or {}
            line = wire(frame)
            if line is not None:
                self.lines += 1
                self.host_lines += 1
                self._note(frame)
                link = e._links.get(link_id)
                self.pings_all += frame.get('cmd') == 'host_ping'
                ping = frame.get('cmd') == 'host_ping' and link is not None and link.state == ST_HOST
                sink = open_[key + ('sink',)]
                before = sink.pongs
                self._call(e.link_input, link_id, line)
                if ping:
                    self.pings += 1
                    if sink.pongs != before + 1:
                        self.unanswered += 1
            elif 'text' in frame:
                self.lines += 1
                self._call(e.link_input, link_id, filler(frame['text']).encode('latin-1', 'replace')[:250])
            self._bounds(open_)
            if last[key] == k:
                link = e._links.get(link_id)
                self.took_host += link is not None and link.state == ST_HOST
                self._call(e.link_close, link_id, 'end of circuit')
                open_.pop(key, None)
                open_.pop(key + ('sink',), None)
        self._call(e.tick)

    def _engine_closed(self):
        self.closed_by_engine += 1

    def _bounds(self, open_):
        e = self.engine
        self.max['links'] = max(self.max['links'], len(e._links))
        self.max['remote'] = max(self.max['remote'], len(e._remote))
        self.max['dests'] = max(self.max['dests'], len(e._dests))
        self.max['channels'] = max(self.max['channels'], len(e._channels))
        live = set(e._links)
        self.orphans += sum(1 for key in e._remote if key[0] not in live)

    def _call(self, fnc, *args, **kw):
        try:
            return fnc(*args, **kw)
        except Exception as ex:     # noqa: BLE001 - counted, the replay goes on
            if len(self.raised) < 20:
                self.raised.append(f'{fnc.__name__}: {type(ex).__name__}: {ex}'[:200])
            return None

    def report(self, label) -> str:
        lps = self.lines / max(self.seconds, 1e-6)
        return (f'{label}: {self.lines} lines ({self.host_lines} host) in {self.seconds:.1f} s = {lps:.0f}/s, '
                f'circuits {self.circuits} (mid {self.mid}, host at the end {self.took_host}), '
                f'pings {self.pings_all} (in host state {self.pings}) unanswered {self.unanswered}, max {self.max}, named users '
                f'{len(self.named["users"])} channels {len(self.named["channels"])}, engine closed '
                f'{self.closed_by_engine}, stats {self.engine.stats}')


class Checks:
    """ the same checks for the corpus and the synthetic lines """
    replays = {}

    def test_no_exception_no_error(self):
        for label, rp in self.replays.items():
            self.assertEqual([], rp.raised, label)
            self.assertEqual([], rp.log.records, label)

    def test_tables_consistent_and_bounded(self):
        for label, rp in self.replays.items():
            e = rp.engine
            self.assertEqual(({}, {}), (e._links, e._remote), f'{label}: links / remote users left after the close')
            self.assertEqual(0, rp.orphans, f'{label}: a remote user on a link that is gone')
            self.assertLessEqual(rp.max['remote'], len(rp.named['users']) * max(rp.max['links'], 1), label)
            self.assertLessEqual(rp.max['dests'], len(rp.named['hosts']) + 1, label)
            self.assertLessEqual(rp.max['channels'], len(rp.named['channels']) + 1, label)
            self.assertTrue(all(d.rtt == 0 for d in e._dests.values()),
                            f'{label}: a destination behind a closed link still reachable')

    def test_ping_answered(self):
        for label, rp in self.replays.items():
            self.assertEqual(0, rp.unanswered, f'{label}: PING without PONG ({rp.pings} pings)')

    def test_run_time(self):
        for label, rp in self.replays.items():
            print(rp.report(label), file=sys.stderr)
            if rp.lines > 2000:
                self.assertGreater(rp.lines / max(rp.seconds, 1e-6), BUDGET_LPS, rp.report(label))


def _synthetic() -> list:
    """ made-up lines in the corpus format: two converse nodes MD2NOD / MD3NOD, one circuit each way """
    out = []
    t = [0.0]

    def add(direction, origin, dest, cid, frame):
        t[0] += 1.5
        out.append({'t': t[0], 'dir': direction, 'svc': 'converse_l4', 'peer': 'peer0',
                    'frame': dict({'l4': [3, cid], 'origin': origin, 'dest': dest}, **frame)})
    text = {'len': 11, 'cls': {'lower': 10, 'space': 1}}
    for direction, origin, dest, cid in (('in', 'MD2NOD', 'MD3NOD', 7), ('out', 'MD3NOD', 'MD2NOD', 8)):
        a = add
        a(direction, origin, dest, cid, {'text': {'len': 20, 'cls': {'lower': 18, 'punct': 2}}})
        a(direction, origin, dest, cid, {'cmd': 'host_host', 'args': [origin, {'len': 8, 'cls': {'upper': 3,
                                                                     'lower': 4, 'digit': 1}}, list('Admpun')]})
        a(direction, origin, dest, cid, {'cmd': 'host_dest', 'args': ['MD4NOD', 12, {'len': 8, 'cls': {'lower': 8}}]})
        a(direction, origin, dest, cid, {'cmd': 'host_user', 'args': ['MD2AAA', origin, 1797890100, -1, 7, text]})
        a(direction, origin, dest, cid, {'cmd': 'host_topi', 'args': ['MD2AAA', origin, 1797890101, 7, text]})
        a(direction, origin, dest, cid, {'cmd': 'host_cmsg', 'args': ['MD2AAA', 7, text]})
        a(direction, origin, dest, cid, {'cmd': 'host_mode', 'args': [7, list('+t')]})
        a(direction, origin, dest, cid, {'cmd': 'host_ping', 'args': []})
        a(direction, origin, dest, cid, {'cmd': 'host_pong', 'args': [3]})
        a(direction, origin, dest, cid, {'gap_frames': 2})
        a(direction, origin, dest, cid, {'cmd': 'host_?', 'args': [{'len': 14, 'cls': {'lower': 8, 'digit': 2,
                                                                                         'space': 3, 'upper': 1}}]})
        a(direction, origin, dest, cid, {'cmd': 'host_away', 'args': ['MD2AAA', origin, 1797890102, text]})
        a(direction, origin, dest, cid, {'cmd': 'host_ping', 'args': []})
        a(direction, origin, dest, cid, {'cmd': 'host_user', 'args': ['MD2AAA', origin, 1797890103, 7, -1, text]})
    out.sort(key=lambda r: r['t'])
    return out


class TestSynthetic(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        recs = _synthetic()
        cls.replays = {f'synthetic {d}': Replay(recs, d) for d in ('in', 'out')}

    def test_wire_rebuilds_the_host_lines(self):
        recs = _synthetic()
        lines = [wire(r['frame']) for r in recs if r['dir'] == 'in']
        self.assertIn(PREFIX + b'HOST md2nod ', lines[1])
        self.assertTrue(lines[1].endswith(b' Admpun'))
        self.assertTrue(lines[3].startswith(PREFIX + b'USER md2aaa md2nod 1797890100 -1 7 '))
        self.assertEqual(PREFIX + b'MODE 7 +t', lines[6])
        self.assertEqual(PREFIX + b'PING', lines[7])
        self.assertEqual(PREFIX + b'PONG 3', lines[8])
        self.assertIsNone(lines[0])                     # text, no host line
        self.assertIsNone(lines[9])                     # gap
        self.assertTrue(lines[10].startswith(PREFIX + b'ZQ'))
        self.assertEqual(11, len(filler({'len': 11, 'cls': {'lower': 10, 'space': 1}})))

    def test_the_synthetic_lines_reach_the_engine(self):
        rp = self.replays['synthetic in']
        self.assertEqual(2, rp.pings)
        self.assertGreaterEqual(rp.max['remote'], 1)
        self.assertGreaterEqual(rp.engine.stats.get('msgs', 0) + rp.max['channels'], 1)


CI_DIR = '~/popt-ci/replay'      # ws / ws2 (KOORDINATION>TESTWACHE-146)


def _corpus(name):
    """ POPT_FUNK_REPLAY_DIR (corpus.py), or POPT_FUNK_REPLAY_CI=1: CI_DIR - pi_suite passes only values of
    [A-Za-z0-9_.-] to the test computers, a path with '~' or '/' does not arrive there """
    folder = corpus.corpus_dir(name)
    if folder is None and os.environ.get('POPT_FUNK_REPLAY_CI'):
        path = os.path.join(os.path.expanduser(CI_DIR), name)
        folder = path if os.path.isdir(path) else None
    path = os.path.join(folder, 'converse.jsonl') if folder else ''
    return path if path and os.path.exists(path) else None


C72, C24 = _corpus('cb_net_72h'), _corpus('cb_net_tcp24h')


@unittest.skipUnless(C72, 'replay corpus cb_net_72h/converse.jsonl not here (POPT_FUNK_REPLAY_DIR / _CI=1 on ws, ws2)')
class TestCorpus72h(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = lambda: iter(corpus.iter_lines(C72, svc='converse_l4'))    # noqa: E731
        cls.replays = {f'72h {d}': Replay(lines, d) for d in ('in', 'out')}

    def test_corpus_is_converse(self):
        for rp in self.replays.values():
            self.assertGreater(rp.host_lines, 1000)
            self.assertGreater(rp.pings, 100)


@unittest.skipUnless(C24, 'replay corpus cb_net_tcp24h/converse.jsonl not here (POPT_FUNK_REPLAY_DIR / _CI=1 on ws, ws2)')
class TestCorpus24h(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = lambda: iter(corpus.iter_lines(C24, svc='converse_l4'))    # noqa: E731
        cls.replays = {f'24h {d}': Replay(lines, d) for d in ('in', 'out')}


if __name__ == '__main__':
    unittest.main()
