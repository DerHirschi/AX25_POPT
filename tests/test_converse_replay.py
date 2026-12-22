"""Replay of real converse host link traffic (anonymized, 5 h; DEV-Koordination R40).

Fixture tests/data/converse_replay/host_link_anon_5h.json (1136 lines in 101 sessions, holding the first
3 h as well): one line per host command
{sess, t (s from start), dir rx/tx, cmd, args}; texts are placeholders ([text], [away-text]),
hosts and users anonymized. The other side runs pp-3.13t/3.14t (TNN family, features 'Admpun').

Both directions are replayed, each as incoming traffic of its own engine: 'rx' as seen by the
recording node, 'tx' as seen by its partner. Every session is one host link (open, lines, close)
on the same engine, so the many HOST rebuilds of the recording run here as well. A session the
recording caught in the middle (no HOST line, the link was up before) starts with the partner's
HOST line (PARTNER_HOST), else its lines would be ignored before the handshake.
"""
import json
import logging
import os
import unittest

import cli  # noqa: F401  (import order as in PoPT)
from converse import hostproto as hp
from converse.engine import ConverseEngine
from converse.hostlink import ST_HOST

FIXTURE = os.path.join(os.path.dirname(__file__), 'data', 'converse_replay', 'host_link_anon_5h.json')
P = '/\xff\x80'
PARTNER_HOST = {'cmd': 'HOST', 'args': ['MD001V', 'PP-3.14t', 'Admpun']}   # as in the corpus


class Clock:
    def __init__(self):
        self.t = 1_797_890_000.0        # the time of the recording (USER/AWAY carry epoch seconds)

    def __call__(self):
        return self.t


class ErrorCounter(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []

    def emit(self, record):
        self.records.append(record)


def corpus() -> list:
    with open(FIXTURE, encoding='utf-8') as f:
        return json.load(f)


def sessions(lines: list, direction: str) -> dict:
    result = {}
    for line in lines:
        if line['dir'] == direction:
            result.setdefault(line['sess'], []).append(line)
    return result


def wire(line: dict) -> bytes:
    """ The host line as it was on the wire: args joined by one blank ('' = an empty argument) """
    text = P + line['cmd'] + (' ' + ' '.join(line['args']) if line['args'] else '')
    return text.encode('latin-1')


class Replay:
    """ One engine, every session of one direction as one host link after the other """

    def __init__(self, direction: str):
        self.clock = Clock()
        self.engine = ConverseEngine('md9rpl', clock=self.clock)
        self.out = {}
        self.closed = {}
        self.dest_names = set()
        self.alive_at_end = []
        self.host_seen = {}
        self.errors = ErrorCounter()
        log = logging.getLogger('PoPT')
        log.addHandler(self.errors)
        try:
            self._run(sessions(corpus(), direction))
        finally:
            log.removeHandler(self.errors)

    def _run(self, by_session: dict):
        e = self.engine
        start = self.clock.t
        for sess, lines in sorted(by_session.items()):
            link_id = f's{sess}'
            self.out[sess] = []
            self.closed[sess] = []
            self.clock.t = max(self.clock.t, start + lines[0]['t'])
            if lines[0]['cmd'] != 'HOST':
                lines = [dict(PARTNER_HOST, t=lines[0]['t'], dir='', sess=sess)] + lines
            e.link_open(link_id, self.out[sess].append, closer=lambda *a, _s=sess: self.closed[_s].append(a),
                        peer='')
            for line in lines:
                self.clock.t = max(self.clock.t, start + line['t'])
                e.tick()
                e.link_input(link_id, wire(line))
                self.dest_names |= set(e._dests)
            link = e._links.get(link_id)
            if link is not None:
                self.host_seen[sess] = (link.state == ST_HOST, link.host)
                self.alive_at_end.append(sess)
            e.link_close(link_id, 'end of session')


class TestReplay(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.lines = corpus()
        cls.rx = Replay('rx')
        cls.tx = Replay('tx')

    def test_fixture_is_the_described_corpus(self):
        self.assertEqual(len(self.lines), 1136)
        self.assertEqual(len({line['sess'] for line in self.lines}), 101)

    def test_no_errors_and_no_link_dropped(self):
        for replay in (self.rx, self.tx):
            self.assertEqual([r.getMessage() for r in replay.errors.records], [])
            self.assertEqual({s: c for s, c in replay.closed.items() if c}, {})   # loop, timeout, queue: none
            self.assertEqual(sorted(replay.alive_at_end), sorted(replay.out))

    def test_host_rebuilds_leave_no_state(self):
        """ many HOST rebuilds (168 HOST lines in 74 sessions): each new link takes the host, and a
        closed link leaves no link or remote user behind; its destination stays known as unreachable
        (rtt 0, TNN update_destinations) """
        for replay in (self.rx, self.tx):
            e = replay.engine
            took = [host for ok, host in replay.host_seen.values() if ok]
            self.assertGreater(len(took), 30)
            self.assertEqual(set(took), {'md001v'})
            self.assertEqual((e._links, e._remote), ({}, {}))
            self.assertEqual({name: d.rtt for name, d in e._dests.items()}, {'md001v': 0, 'convhost2': 0})

    def test_host_line_twice_in_one_session(self):
        """ the partner sends HOST twice right after another: the second one changes nothing """
        twice = [s for s, lines in sessions(self.lines, 'rx').items()
                 if sum(1 for line in lines if line['cmd'] == 'HOST') > 1]
        self.assertTrue(twice)
        for sess in twice:
            self.assertEqual(self.rx.host_seen[sess], (True, 'md001v'))
            hosts_out = [x for x in self.rx.out[sess] if x.startswith(b'/\xff\x80HOST')]
            self.assertEqual(len(hosts_out), 1)         # our answer once, not once per HOST

    def test_dest_with_empty_name_makes_no_destination(self):
        """ 'DEST  28 pp-3.13t': empty name (two blanks); no phantom destination '28' """
        empty = [line for line in self.lines if line['cmd'] == 'DEST' and line['args'][0] == '']
        self.assertTrue(empty)
        self.assertTrue(all(wire(line).startswith(b'/\xff\x80DEST  ') for line in empty))
        for replay in (self.rx, self.tx):
            # the partner itself and a real destination behind it; no '28', '3', '6', '32', '127'
            self.assertEqual(replay.dest_names, {'md001v', 'convhost2'})
            self.assertTrue(all(hp.host_ok(name) for name in replay.dest_names))
            self.assertGreaterEqual(replay.engine.stats['dropped'], 1)

    def test_user_leave_with_channel_minus_one(self):
        """ 'USER md01n A0001Y <time> 0 -1 [text]' (logout on link failure): a user nobody knows here
        leaves - nothing is created, nothing breaks """
        leaves = [line for line in self.lines if line['cmd'] == 'USER' and line['args'][4] == '-1']
        self.assertTrue(leaves)
        for replay in (self.rx, self.tx):
            self.assertEqual(replay.engine._remote, {})

    def test_pong_values(self):
        """ PONG 1 (mostly), up to 223, and 0: our round trip values stay within TNN's bounds """
        values = sorted({line['args'][0] for line in self.lines if line['cmd'] == 'PONG'})
        self.assertEqual(values, ['0', '1', '10', '13', '223', '3', '4', '65', '9'])
        clock = Clock()
        e = ConverseEngine('md9rpl', clock=clock)
        out = []
        e.link_open('L', out.append, peer='')
        e.link_input('L', (P + 'HOST md001v PP-3.14t Admpun').encode('latin-1'))
        link = e._links['L']
        for value in values:
            link.test_wait = clock.t - 3
            e.link_input('L', (P + 'PONG ' + value).encode('latin-1'))
            self.assertEqual(link.txtime, 3)
            self.assertEqual(link.rxtime, int(value) or 3)       # 0: our own time instead
            self.assertGreaterEqual(link.test_next, link.test_wait + 120)

    def test_ping_is_answered(self):
        """ every PING of the partner gets one PONG (the corpus has PING 444, PONG 414) """
        checked = 0
        for replay, direction in ((self.rx, 'rx'), (self.tx, 'tx')):
            for sess, lines in sessions(self.lines, direction).items():
                pings = sum(1 for line in lines if line['cmd'] == 'PING')
                pongs = sum(1 for chunk in replay.out[sess] if chunk.startswith(b'/\xff\x80PONG'))
                self.assertEqual(pongs, pings, (direction, sess))
                checked += pings
        self.assertEqual(checked, 444)

    def test_user_rejoin_from_minus_one(self):
        """ 'USER md01n A0001Y <t> -1 0 ' (empty text): the user who left comes back to channel 0
        and leaves again later; each time a remote user with channel 0, then gone """
        joins = [line for line in self.lines if line['cmd'] == 'USER' and line['args'][3:5] == ['-1', '0']]
        self.assertTrue(joins)
        clock = Clock()
        e = ConverseEngine('md9rpl', clock=clock)
        e.link_open('L', [].append, peer='')
        e.link_input('L', wire(dict(PARTNER_HOST)))
        e.link_input('L', wire(joins[0]))
        self.assertEqual([(ru.name, ru.host, sorted(ru.channels)) for ru in e._remote.values()],
                         [('md01n', 'a0001y', [0])])
        leave = next(line for line in self.lines if line['cmd'] == 'USER' and line['args'][3:5] == ['0', '-1'])
        e.link_input('L', wire(leave))
        self.assertEqual(e._remote, {})

    def test_nick_is_passed_on_unchanged(self):
        """ 'NICK md01n convhost3  ' (pp-3.x, empty fields; no TNN host command): passed on to the other
        links unchanged like every unknown host command, nothing stored, no error """
        nicks = [line for line in self.lines if line['cmd'] == 'NICK']
        self.assertTrue(nicks)
        self.assertTrue(all(line['args'][2:] == ['', ''] for line in nicks))
        clock = Clock()
        e = ConverseEngine('md9rpl', clock=clock)
        out_b = []
        e.link_open('B', out_b.append, peer='')
        e.link_input('B', (P + 'HOST md3oth PoPT-x pun').encode('latin-1'))
        e.link_open('A', [].append, peer='')
        e.link_input('A', wire(dict(PARTNER_HOST)))
        out_b.clear()
        errors = ErrorCounter()
        logging.getLogger('PoPT').addHandler(errors)
        try:
            e.link_input('A', wire(nicks[0]))
        finally:
            logging.getLogger('PoPT').removeHandler(errors)
        self.assertEqual(errors.records, [])
        self.assertEqual(b''.join(out_b), wire(nicks[0]) + b'\r')
        self.assertEqual((e._remote, set(e._links)), ({}, {'A', 'B'}))

    def test_wire_form(self):
        self.assertEqual(hp.split_command(wire({'cmd': 'DEST', 'args': ['', '28', 'pp-3.13t']}).decode('latin-1')),
                         ('dest', ' 28 pp-3.13t'))


if __name__ == '__main__':
    unittest.main()
