"""
PRIO 96 routing stability, stages A (observe) and B (output check, flood per neighbour):
independent spec tests of DEV-Testwache after doc/protokolle/ROUTING_STABILITAET.md (CORE-118, R68).

Every rule: positive, negative, boundary. Plus "a broken entry never goes out" (principle 4, fail closed for
what we send) and "a loss switches over at once" (principle 2).

Seams used (all real code, no core, no threads):
- receiving: tests/l3_replay.Replay (real RoutingEngine, rx_frame / rx_ui_broadcast, L3RTT via rx_frame);
- sending: the real broadcast builder of netrom_l3 (_BroadcastBuilder.add + flush, the spot "just before it is
  encoded") and inform_peer; frames caught at send_nodes_ui / l3._send_i and decoded again.
The stage A counters, out_refused and the settings have no fixed API in the spec: the adapter A below holds the
names tried. If Core names them otherwise, only A changes. A missing hook skips that test with its name.

skipUnless core/routing/stability.py exists; POPT_FUNK_TW_STAB=1 forces the run (counter-check: on R67 red).
The two loss tests run always (principle 2 holds today and must stay).
Calls made up: MD1NOD own node, MD2NBA/MD3NBB/MD6NBC neighbours, MD4DST.. destinations.
"""
import importlib
import importlib.util
import logging
import os
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_netrom import codec, netrom_l3
from cfg.logger_config import logger as popt_logger
from core.routing.constants import HORIZON
from core.routing.routing_db import Node, RouteEntry
from tests.l3_replay import Replay, rif, rip

BUILT = importlib.util.find_spec('core.routing.stability') is not None
RUN = BUILT or os.environ.get('POPT_FUNK_TW_STAB') == '1'
WHY = 'PRIO 96 stage A/B not built (core/routing/stability.py)'
MAX_LT = 30                        # DEFAULT_PARAMS l3_max_lt


class A:
    """ adapter: the names of the stage A/B hooks (the only place to change when Core names them otherwise) """
    @staticmethod
    def stab(eng):
        for obj in (eng, getattr(eng, 'db', None), getattr(eng, 'l3', None)):
            s = getattr(obj, 'stability', None)
            if s is not None:
                return s
        raise unittest.SkipTest('hook: engine.stability (or db/l3.stability)')

    @classmethod
    def configure(cls, eng, **cfg):
        s = cls.stab(eng)
        for name in ('configure', 'apply', 'set_config', 'set_cfg'):
            fn = getattr(s, name, None)
            if callable(fn):
                fn(dict(cfg))
                return
        raise unittest.SkipTest('hook: stability.configure(cfg)')

    @classmethod
    def count(cls, eng, peer, key) -> int:
        s = cls.stab(eng)
        for name in ('count', 'get_count', 'counter'):
            fn = getattr(s, name, None)
            if callable(fn):
                return int(fn(peer.call, peer.port_id, key) or 0)
        for name in ('counts', 'nbr', 'counters'):
            data = getattr(s, name, None)
            data = data() if callable(data) else data
            if isinstance(data, dict):
                row = data.get((peer.call, peer.port_id)) or data.get(f'{peer.call}|{peer.port_id}') or {}
                return int(row.get(key, 0))
        raise unittest.SkipTest('hook: stability.count(call, port_id, key)')


def engine(*peers):
    peers = peers or (('MD2NBA', 'I'), ('MD3NBB', 'N'), ('MD6NBC', 'I'))
    rp = Replay(node='MD1NOD', peers=list(peers))
    rp.sent = []                                  # (peer call, kind, payload)
    rp.e.send_nodes_ui = lambda peer, data, *a, **k: rp.sent.append((peer.call, 'ui', bytes(data)))
    rp.e.l3._send_i = lambda peer, data, *a, **k: rp.sent.append((peer.call, 'i', bytes(data))) or True
    return rp


def sent_dests(rp, to):
    out = []
    for call, kind, data in rp.sent:
        if call != to:
            continue
        if kind == 'ui':
            out += [e['dest_call'] for e in codec.decode_nodes_entries(data[7:])]
        elif codec.is_rif(data):
            out += [i['rif_data'].get('call') for i in codec.decode_RIF(data)]
    return out


def node(rp, call, alias='DST'):
    n = Node(call=call, alias=alias)
    rp.e.db.nodes[call] = n
    return n


def build(rp, to, items):
    """ the real builder: items = (node, via peer, quality(time), lt) ; returns the frames sent to `to` """
    b = netrom_l3._BroadcastBuilder(rp.e.l3, rp.peer(to))
    for n, via, q, lt in items:
        b.add(n, via, q, 0, lt)
    b.flush()


def warnings_for(cm, to):
    return [r for r in cm.records if r.levelno == logging.WARNING and to in r.getMessage()]


def errors(cm):
    return [r for r in cm.records if r.levelno >= logging.ERROR]


class _Logs:
    def capture(self):
        return self.assertLogs(popt_logger, level='DEBUG')

    def start(self):
        popt_logger.debug('start')


# ===================================================================== stage B, §4.1 output check
@unittest.skipUnless(RUN, WHY)
class OutputCheck(unittest.TestCase, _Logs):
    """ one bad entry among good ones: only it is missing, out_refused 1, exactly one ERROR line per hour """

    def setUp(self):
        self.rp = engine()
        self.via = self.rp.peer('MD2NBA')
        self.good = [node(self.rp, 'MD4DST', 'GOODA'), node(self.rp, 'MD5DST', 'GOODB')]

    def check(self, to, bad_node, q=300, lt=3, rounds=3, patch=None):
        with self.capture() as cm:
            self.start()
            for _ in range(rounds):
                self.rp.sent.clear()
                items = [(self.good[0], self.via, 300, 3), (bad_node, self.via, q, lt), (self.good[1], self.via, 300, 3)]
                if patch is not None:
                    with patch:
                        build(self.rp, to, items)
                else:
                    build(self.rp, to, items)
                dests = sent_dests(self.rp, to)
                # exactly the good ones: the encoder must not send a cut or masked call (MD8DSTX, -16 -> MD8DST)
                self.assertEqual(sorted(dests), ['MD4DST', 'MD5DST'], 'the bad entry (or a mangled copy) went out')
        # 4.1 (CORE-56 b): foreign data -> one WARNING per (receiving neighbour, rule) and hour, never ERROR
        self.assertEqual(errors(cm), [], [r.getMessage() for r in errors(cm)])
        self.assertEqual(len(warnings_for(cm, to)), 1, [r.getMessage() for r in warnings_for(cm, to)])
        self.assertEqual(A.count(self.rp.e, self.rp.peer(to), 'out_refused'), rounds,
                         'out_refused counts every refused entry')

    # --- INP
    def test_inp_tt_boundary_60000_goes_60001_refused(self):
        self.rp.sent.clear()
        build(self.rp, 'MD6NBC', [(node(self.rp, 'MD7DST'), self.via, HORIZON, 3)])
        self.assertIn('MD7DST', sent_dests(self.rp, 'MD6NBC'), 'TT 60000 (unreachable report) is valid')
        self.check('MD6NBC', node(self.rp, 'MD8DST'), q=HORIZON + 1)

    def test_inp_hops_boundary(self):
        self.rp.sent.clear()
        build(self.rp, 'MD6NBC', [(node(self.rp, 'MD7DST'), self.via, 300, MAX_LT)])
        self.assertIn('MD7DST', sent_dests(self.rp, 'MD6NBC'), f'hops = l3_max_lt {MAX_LT} is valid')
        self.check('MD6NBC', node(self.rp, 'MD8DST'), lt=MAX_LT + 1)

    # --- NODES
    def test_nodes_quality_boundary_255_goes_256_refused(self):
        real = netrom_l3.rtt2qual

        def fake(value, marker):
            return mock.patch.object(netrom_l3, 'rtt2qual', lambda q: marker if q == value else real(q))
        self.rp.sent.clear()
        with fake(777, 255):
            build(self.rp, 'MD3NBB', [(node(self.rp, 'MD7DST'), self.via, 777, 3)])
        self.assertIn('MD7DST', sent_dests(self.rp, 'MD3NBB'), 'quality 255 is valid')
        self.check('MD3NBB', node(self.rp, 'MD8DST'), q=778, patch=fake(778, 256))

    # --- all protocols
    def test_destination_call_seven_characters(self):
        for to in ('MD6NBC', 'MD3NBB'):
            with self.subTest(to=to):
                self.setUp()
                self.check(to, node(self.rp, 'MD8DSTX'))

    def test_destination_six_characters_and_ssid_15_go(self):
        self.rp.sent.clear()
        build(self.rp, 'MD6NBC', [(node(self.rp, 'MD8DST-15'), self.via, 300, 3)])
        self.assertIn('MD8DST-15', sent_dests(self.rp, 'MD6NBC'))

    def test_destination_ssid_16(self):
        self.check('MD6NBC', node(self.rp, 'MD8DST-16'))

    def test_alias_with_colon(self):
        self.check('MD6NBC', node(self.rp, 'MD8DST', 'AB:CD'))

    def test_alias_six_characters_goes(self):
        self.rp.sent.clear()
        build(self.rp, 'MD6NBC', [(node(self.rp, 'MD7DST', 'ABCDEF'), self.via, 300, 3)])
        self.assertIn('MD7DST', sent_dests(self.rp, 'MD6NBC'))

    def test_destination_is_the_receiving_neighbour(self):
        self.check('MD6NBC', node(self.rp, 'MD6NBC'))

    def test_warning_line_once_per_hour_again_next_hour(self):
        bad = node(self.rp, 'MD8DST-16')
        t0 = (int(time.time()) // 3600 + 1) * 3600 + 5
        for hour in (0, 1):
            with mock.patch('time.time', lambda h=hour: t0 + h * 3600), self.capture() as cm:
                self.start()
                for _ in range(3):
                    build(self.rp, 'MD6NBC', [(bad, self.via, 300, 3)])
            self.assertEqual(errors(cm), [], f'hour {hour}: no ERROR for foreign data')
            w = warnings_for(cm, 'MD6NBC')
            self.assertEqual(len(w), 1, f'hour {hour}: one WARNING line {[r.getMessage() for r in w]}')
            if hour == 1:
                self.assertIn('2 more', w[0].getMessage(), 'the next line carries the count of the hour before')

    def test_10000_refusals_three_neighbours_few_lines_no_error(self):
        """ 4.1: 10000 refused entries of foreign data from 3 neighbours: at most 18 lines in the hour, no ERROR """
        bads = [node(self.rp, 'MD8DSTX'), node(self.rp, 'MD8DST-16'), node(self.rp, 'MD9DST', 'AB:CD')]
        to_n = {to: node(self.rp, to) for to in ('MD6NBC', 'MD3NBB')}
        t0 = (int(time.time()) // 3600 + 1) * 3600 + 5
        n = 0
        with mock.patch('time.time', lambda: t0), self.capture() as cm:
            self.start()
            while n < 10000:
                for to in ('MD6NBC', 'MD3NBB', 'MD2NBA'):
                    via = self.rp.peer('MD6NBC' if to == 'MD2NBA' else 'MD2NBA')
                    items = [(b, via, 300, 3) for b in bads] + ([(to_n[to], via, 300, 3)] if to in to_n else [])
                    build(self.rp, to, items)
                    n += len(items)
            # still inside the hour (the counters are per clock hour)
            total = sum(A.count(self.rp.e, self.rp.peer(c), 'out_refused') for c in ('MD6NBC', 'MD3NBB', 'MD2NBA'))
        self.assertEqual(errors(cm), [])
        lines = [r for r in cm.records if r.levelno >= logging.WARNING]
        self.assertLessEqual(len(lines), 18, [r.getMessage() for r in lines[:25]])
        self.assertGreaterEqual(total, 10000, 'every refusal is counted')

    def test_frame_left_empty_is_not_sent(self):
        for to in ('MD6NBC', 'MD3NBB'):
            with self.subTest(to=to):
                self.rp.sent.clear()
                build(self.rp, to, [(node(self.rp, 'MD8DST-16'), self.via, 300, 3)])
                self.assertEqual([s for s in self.rp.sent if s[0] == to], [], 'no frame with only a header')

    def test_broken_entry_never_goes_out_check_fails_closed(self):
        """ principle 4: an entry the check cannot judge (here: alias not a str) is dropped, the rest goes """
        weird = node(self.rp, 'MD8DST')
        weird.alias = 12345
        for to in ('MD6NBC', 'MD3NBB'):
            with self.subTest(to=to):
                self.rp.sent.clear()
                try:
                    build(self.rp, to, [(self.good[0], self.via, 300, 3), (weird, self.via, 300, 3)])
                except Exception as ex:          # noqa: BLE001
                    self.fail(f'{type(ex).__name__} out of the broadcast: {ex}')
                self.assertEqual(sent_dests(self.rp, to), ['MD4DST'])

    def test_broken_check_fails_closed(self):
        """ principle 4: an exception INSIDE the check drops the entry, never sends it unchecked """
        s = importlib.import_module('core.routing.stability')
        names = [n for n in dir(s) if 'check' in n.lower() or 'out_ok' in n.lower()]
        if not names:
            self.skipTest('hook: a check function in core.routing.stability')
        boom = mock.Mock(side_effect=RuntimeError('check broken'))
        patches = [mock.patch.object(s, n, boom) for n in names if callable(getattr(s, n))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.rp.sent.clear()
        try:
            build(self.rp, 'MD6NBC', [(self.good[0], self.via, 300, 3)])
        except Exception as ex:                  # noqa: BLE001
            self.fail(f'{type(ex).__name__} out of the broadcast')
        self.assertNotIn('MD4DST', sent_dests(self.rp, 'MD6NBC'), 'sent unchecked although the check broke')

    def test_check_failed_is_one_error_per_hour(self):
        s = importlib.import_module('core.routing.stability')
        names = [n for n in dir(s) if 'check' in n.lower() or 'out_ok' in n.lower()]
        if not names:
            self.skipTest('hook: a check function in core.routing.stability')
        for n in names:
            if callable(getattr(s, n)):
                p = mock.patch.object(s, n, mock.Mock(side_effect=RuntimeError('check broken')))
                p.start()
                self.addCleanup(p.stop)
        with self.capture() as cm:
            self.start()
            for _ in range(5):
                build(self.rp, 'MD6NBC', [(self.good[0], self.via, 300, 3)])
        self.assertEqual(len(errors(cm)), 1, 'check failed: one ERROR per (neighbour, exception type) and hour')

    def test_inform_peer_end_to_end_bad_alias_from_table(self):
        """ the same rule over the full path: inform_peer with a table that holds a bad alias """
        rp = self.rp
        for n in self.good:
            self.via.routes[n.call] = RouteEntry(quality=300, lt=3)
        bad = node(rp, 'MD8DST', 'AB:CD')
        self.via.routes[bad.call] = RouteEntry(quality=300, lt=3)
        rp.sent.clear()
        rp.e.l3.inform_peer(rp.peer('MD3NBB'), netrom_l3.ALL)
        dests = sent_dests(rp, 'MD3NBB')
        self.assertIn('MD4DST', dests)
        self.assertNotIn('MD8DST', dests)


# ===================================================================== stage B, §4.2 flood per neighbour (P8)
def calls(n, letter):
    # MD<d><letter><nn>: 6 characters, unique
    return [f'MD{d}{letter}{i:02d}' for d in range(4, 10) for i in range(100)][:n]


@unittest.skipUnless(RUN, WHY)
class Flood(unittest.TestCase, _Logs):
    LIMIT = 200                                   # default new_dest_max

    def setUp(self):
        self.rp = engine()
        self.t0 = (int(time.time()) // 3600 + 1) * 3600 + 10
        p = mock.patch('time.time', lambda: self.t0)
        p.start()
        self.addCleanup(p.stop)

    def feed(self, peer, dests, tt=300, hops=2):
        for i in range(0, len(dests), 10):
            self.rp.feed(peer, rif(*[rip(d, hops, tt) for d in dests[i:i + 10]]), 'i')

    def ways(self, peer):
        return {c for c, e in self.rp.peer(peer).routes.items() if e.quality and c != peer}

    def test_limit_boundary_and_beyond(self):
        dests = calls(self.LIMIT + 5, 'A')
        with self.capture() as cm:
            self.start()
            self.feed('MD2NBA', dests)
        got = self.ways('MD2NBA')
        self.assertTrue(set(dests[:self.LIMIT]) <= got, 'the first new_dest_max new destinations are taken')
        self.assertFalse(set(dests[self.LIMIT:]) & got, 'new destinations beyond the limit are dropped')
        warn = [r for r in cm.records if r.levelno == logging.WARNING and 'MD2NBA' in r.getMessage()]
        self.assertEqual(len(warn), 1, 'one WARNING per neighbour and hour')
        self.assertEqual(A.count(self.rp.e, self.rp.peer('MD2NBA'), 'flood'), 5)

    def test_updates_and_losses_pass_beyond_the_limit(self):
        dests = calls(self.LIMIT + 1, 'B')
        self.feed('MD2NBA', dests)
        known = dests[0]
        self.feed('MD2NBA', [known], tt=900)
        self.assertEqual(self.rp.peer('MD2NBA').routes[known].quality, 900, 'an update of an existing way passes')
        self.feed('MD2NBA', [dests[1]], tt=HORIZON)
        e = self.rp.peer('MD2NBA').routes.get(dests[1])
        self.assertTrue(e is None or not e.quality or e.quality >= HORIZON, 'an unreachable report acts at once')

    def test_other_neighbour_not_affected(self):
        self.feed('MD2NBA', calls(self.LIMIT + 3, 'C'))
        more = calls(20, 'D')
        self.feed('MD6NBC', more)
        self.assertTrue(set(more) <= self.ways('MD6NBC'))

    def test_next_clock_hour_takes_new_again(self):
        self.feed('MD2NBA', calls(self.LIMIT, 'E'))
        late = calls(3, 'F')
        self.feed('MD2NBA', late[:1])
        self.assertNotIn(late[0], self.ways('MD2NBA'))
        self.t0 += 3600
        self.feed('MD2NBA', late[1:])
        self.assertTrue(set(late[1:]) <= self.ways('MD2NBA'), 'the next clock hour takes new destinations')

    def test_configured_limit_10(self):
        A.configure(self.rp.e, mode='observe', new_dest_max=10)
        dests = calls(11, 'G')
        self.feed('MD2NBA', dests)
        self.assertIn(dests[9], self.ways('MD2NBA'))
        self.assertNotIn(dests[10], self.ways('MD2NBA'))

    def test_mode_off_neither_a_nor_b(self):
        A.configure(self.rp.e, mode='off')
        dests = calls(self.LIMIT + 5, 'H')
        self.feed('MD2NBA', dests)
        self.assertTrue(set(dests) <= self.ways('MD2NBA'), 'off: no flood limit')
        self.feed('MD2NBA', ['MD9ZZZ'], tt=1, hops=3)
        self.assertEqual(A.count(self.rp.e, self.rp.peer('MD2NBA'), 'p3'), 0, 'off: no count')


# ===================================================================== stage A counters
def l3rtt(origin, tic, srtt, rtt, maxtime=0):
    """ an L3RTT frame as an L3 payload (the codec builds it with :10d, negative numbers included) """
    return codec.encode_l3rtt(origin, tic, srtt, rtt, 7, 'NBA', maxtime=maxtime)


@unittest.skipUnless(RUN, WHY)
class StageA(unittest.TestCase):
    def setUp(self):
        self.rp = engine()
        self.nba = self.rp.peer('MD2NBA')

    def n(self, key):
        return A.count(self.rp.e, self.nba, key)

    # P1
    def test_p1_boundaries(self):
        cases = ((2147483647, 0), (2147483648, 1), (-1, 1), (0, 0),
                 (4294966999, 1), (4294967000, 1), (4294967295, 1))
        # 4294966999 is outside 0..2^31-1 too: counts; the spec's band only adds nothing new there
        for value, want in cases:
            with self.subTest(value=value):
                before = self.n('tnn64')
                self.rp.e.l3.rx_frame(self.nba, l3rtt('MD2NBA', value, 10, 10))
                self.assertEqual(self.n('tnn64') - before, want)

    def test_p1_one_count_per_frame(self):
        self.rp.e.l3.rx_frame(self.nba, l3rtt('MD2NBA', -1, -1, 4294967295, maxtime=-5))
        self.assertEqual(self.n('tnn64'), 1)

    def test_p1_maxtime_counted(self):
        self.rp.e.l3.rx_frame(self.nba, l3rtt('MD2NBA', 5, 10, 10, maxtime=4294967000))
        self.assertEqual(self.n('tnn64'), 1)

    # P3 / P4
    def feed(self, *rips):
        self.rp.feed('MD2NBA', rif(*rips), 'i')

    def test_p3(self):
        self.feed(rip('MD4DST', 1, 1))
        self.assertEqual(self.n('p3'), 1, 'TT 1 for a destination that is not the neighbour')
        self.feed(rip('MD5DST', 3, 1))
        self.assertEqual(self.n('p3'), 2, 'TT 1 with hops >= 2')
        self.assertEqual(self.n('p4'), 0, 'P3 has priority over P4')
        self.feed(rip('MD2NBA', 1, 1))
        self.assertEqual(self.n('p3'), 2, 'the neighbour itself with TT 1 and hops 1 is fine')
        self.feed(rip('MD6DST', 1, 2))
        self.assertEqual(self.n('p3'), 2, 'TT 2 is not P3')

    def test_p4_boundaries(self):
        self.feed(rip('MD4DST', 9, 17))
        self.assertEqual(self.n('p4'), 1, 'hops 9, TT 17 < 9*2')
        self.feed(rip('MD5DST', 9, 18))
        self.assertEqual(self.n('p4'), 1, 'hops 9, TT 18 = 9*2 is not P4')
        self.feed(rip('MD6DST', 10, 5), rip('MD7DST', 11, 5))
        self.assertEqual(self.n('p4'), 1, 'hops 10 and 11 (unknown) never count')
        self.feed(rip('MD8DST', 2, 3))
        self.assertEqual(self.n('p4'), 2, 'hops 2, TT 3 < 4')
        self.feed(rip('MD9DST', 2, 4))
        self.assertEqual(self.n('p4'), 2, 'hops 2, TT 4 is not P4')

    def test_unreachable_reports_count_in_neither(self):
        self.feed(rip('MD4DST', 3, HORIZON), rip('MD5DST', MAX_LT + 1, 1))
        self.assertEqual((self.n('p3'), self.n('p4')), (0, 0))

    # P5
    def test_p5_boundary(self):
        self.feed(rip('MD4DST', 2, 800))
        self.assertEqual(self.n('p5'), 0, 'the first report never counts')
        self.feed(rip('MD4DST', 2, 100))
        self.assertEqual(self.n('p5'), 0, '100*8 = 800 is not < 800')
        self.feed(rip('MD4DST', 2, 800))
        self.feed(rip('MD4DST', 2, 99))
        self.assertEqual(self.n('p5'), 1, '99*8 < 800')

    def test_p5_not_after_unreachable(self):
        self.feed(rip('MD4DST', 2, 800))
        self.feed(rip('MD4DST', 2, HORIZON))
        self.feed(rip('MD4DST', 2, 50))
        self.assertEqual(self.n('p5'), 0)

    def test_counting_never_acts(self):
        """ principle 3: the same input with and without stage A gives the same table and frames """
        def run(mode):
            rp = engine()
            if mode:
                A.configure(rp.e, mode=mode)
            for r in (rip('MD4DST', 1, 1), rip('MD5DST', 9, 17), rip('MD6DST', 2, 800), rip('MD6DST', 2, 50),
                      rip('MD7DST', 3, 400)):
                rp.feed('MD2NBA', rif(r), 'i')
            rp.e.l3.rx_frame(rp.peer('MD2NBA'), l3rtt('MD2NBA', -1, 10, 10))
            rp.sent.clear()
            rp.e.l3.inform_peer(rp.peer('MD3NBB'), netrom_l3.ALL)
            rp.e.l3.inform_peer(rp.peer('MD6NBC'), netrom_l3.CHANGES)
            return rp.table(), sorted(rp.sent)
        self.assertEqual(run('observe'), run('off'))


# ===================================================================== principle 2: a loss acts at once
class LossSwitchesAtOnce(unittest.TestCase):
    """ runs always: holds today and must hold with stage A/B (and later C/D) """

    def setUp(self):
        self.rp = engine()
        self.rp.feed('MD2NBA', rif(rip('MD4DST', 2, 300)), 'i')
        self.rp.feed('MD6NBC', rif(rip('MD4DST', 2, 600)), 'i')
        self.assertEqual(self.rp.e.db.find_best('MD4DST')[1].call, 'MD2NBA')

    def test_unreachable_report_switches_at_once(self):
        self.rp.feed('MD2NBA', rif(rip('MD4DST', 2, HORIZON)), 'i')
        q, best = self.rp.e.db.find_best('MD4DST')
        self.assertEqual(best.call if best else None, 'MD6NBC')

    def test_unreachable_report_switches_at_once_after_flood_limit(self):
        dests = calls(Flood.LIMIT + 5, 'J')
        for i in range(0, len(dests), 10):
            self.rp.feed('MD2NBA', rif(*[rip(d, 2, 300) for d in dests[i:i + 10]]), 'i')
        self.rp.feed('MD2NBA', rif(rip('MD4DST', 2, HORIZON)), 'i')
        q, best = self.rp.e.db.find_best('MD4DST')
        self.assertEqual(best.call if best else None, 'MD6NBC')


if __name__ == '__main__':
    unittest.main()
