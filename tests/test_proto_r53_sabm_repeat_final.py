"""
DEV-Testwache R53, final check of doc/protokolle/AX25_PEER_RESET.md 2a as of 67864bc55 (written from the spec):
a SABM(E) less than 3 s after the last one gets UA only; where the numberings differ the next frame of the peer
decides. R53-REP-3: N(R) 0 inside a window over 0 (open 6, 7, 0) is a reset ("in doubt the reset": "a copy taken as
a reset costs a duplicate"). R53-REP-4: no time limit of the undecided state, only a frame decides.

1. TestCopyThenLegalNr0: the reverse side of REP-3 - a COPY (the peer did NOT reset) and then its legal
   acknowledgement RR/RNR/REJ N(R) 0 of 6, 7 (window over 0). Now taken as a reset: what does that cost against a
   Linux/TNN-like scripted peer and against a second PoPT station? Both streams complete (duplicates allowed),
   no loss, no stall, no DISC/FRMR. Also: how often a copy at a random time < 3 s hits that case.
2. TestNoTimeLimit: the undecided state for 10 minutes, then the peer's normal traffic (copy: old numbers;
   reset: from 0). TestPendingCleared: the note must not act into a new link (own reset, new SABM, DISC and a new
   connect, the 60 s chain).
3. TestSpecialCases: modulo 128 (126, 127, 0) copy and reset with the stream; crossing I frames with a SABM copy
   via digi 0.6-2.9 s at modulo 128; busy (we RNR, the peer RNR) and DAMA slave while undecided, copy and real
   reset, with the stream.

Calls MD<n>xxx only. Helpers of tests/test_proto_r53_sabm_repeat*.py reused.
"""
import logging
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection
from test_ax25_l2_two_station_sim import Sim
from tests import test_proto_r53_sabm_repeat_decide as dec
from tests.log_assert import assert_no_logs
from tests.test_proto_r53_peer_reset_burst import flags, i_frames, mk, sabm
from tests.test_proto_r53_sabm_repeat import stream_report, tokens

TICK = dec.TICK
REPEAT_S = 3.0          # spec 2a; deliberately not imported from the code
CH = 16                 # octets per chunk = paclen of our side
WINDOW = 7              # k: a copy taken as a reset sends the acknowledged part of the window again (measured: up
                        # to 7 frames, spec 2a says "costs a duplicate")


def setUpModule():
    logging.disable(logging.WARNING)    # ERROR and above stay visible for assert_no_logs


def tearDownModule():
    logging.disable(logging.NOTSET)


def note(*a):
    print('[r53-final]', *a, file=sys.stderr)


def chunk(i):
    return (b'F%04d-' % i).ljust(CH, b'.')


def chunk_report(rx, want):
    """ rx cut in CH pieces against the list want: missing, duplicates, in order (first occurrences) """
    pieces = [bytes(rx[i:i + CH]) for i in range(0, len(rx), CH)]
    seen, order = set(), []
    for p in pieces:
        if p not in seen:
            seen.add(p)
            order.append(p)
    missing = len(set(want) - seen)
    return dict(missing=missing, dups=len(pieces) - len(seen), foreign=len(seen - set(want)),
                in_order=order == [w for w in want if w in seen], got=len(pieces), want=len(want))


def wraps_nr0(c, nr):
    """ N(R) 0 inside V(A)..V(S) with V(A) not 0: the window runs over 0 (REP-3 case) """
    if nr != 0 or not c.tx_buf_unACK:
        return False
    va = next(iter(c.tx_buf_unACK))
    return va != 0 and (0 - va) % c.modulo <= (c.vs - va) % c.modulo


def track_resets(c, clock_now):
    calls = []
    orig = c.link_reset_by_peer

    def wrapped(*a, **k):
        calls.append((clock_now(), k.get('ua', True)))
        return orig(*a, **k)
    c.link_reset_by_peer = wrapped
    return calls


class FPeer(dec.ScriptPeer):
    """ ScriptPeer that keeps what it sent ((flag, nr) per frame object, modulo 128 too) and can be busy: in
        busy (t_from, t_to) no new I frames, its S frames are RNR, RNR when it goes busy and RR when it is ready """

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.meta = {}
        self.busy = None
        self._was_busy = False
        self._k = self.k

    def _i(self, ns, chunk_):
        self._last = ('I', self.vr)
        super()._i(ns, chunk_)

    def _rr(self, pf=False, cmd=False, kind='RR'):
        if kind == 'RR' and self._is_busy():
            kind = 'RNR'
        self._last = (kind, self.vr)
        super()._rr(pf, cmd, kind)

    def _send(self, frame, octets=20):
        self.meta[id(frame)] = getattr(self, '_last', (frame.ctl_byte.flag, None))
        self._last = (None, None)
        super()._send(frame, octets)

    def _is_busy(self):
        return bool(self.busy) and self.busy[0] <= self.now() < self.busy[1]

    def pump(self):
        if self.state == 'up':
            b = self._is_busy()
            if b != self._was_busy:
                self._was_busy = b
                self.k = 0 if b else self._k
                self._rr()
        super().pump()


def drive(link, peer, until, done=None, before=None):
    """ dec.drive with a hook before each frame of the peer is handed to us """
    while link.clock.now < link.t0 + until:
        peer.pump()
        while peer.to_us and peer.to_us[0][0] <= link.clock.now:
            f = peer.to_us.pop(0)[1]
            if before is not None:
                before(f, peer.meta.get(id(f), (None, None)))
            link.c.handle_rx(f)
            link._flush()
        if not link.c.closed:
            link.c.exec_cron()
            link._flush()
        if done is not None and done():
            return True
        link.clock.now += TICK
    return False


def scripted(test, baud=9600, modulo=8, mode='copy', at=None, n_out=120, n_in=40, busy=None, peer_busy=None,
             dama=False, max_s=300.0, port_typ='KISSSER'):
    """ The scripted Linux/TNN-like peer connects at 0, both sides send. mode:
        - 'copy_nr0': a copy of its connect SABM comes right before its first frame with N(R) 0 in our window over
          0 (REP-3 reverse side), if that happens before 2.9 s
        - 'copy': a copy of its connect SABM at `at` s; 'reset': its real reset (SABM, from 0) at `at` s
        busy: (0, secs) we RNR from at for secs; peer_busy: (dt, secs) the peer RNR from at+dt for secs.
        dama: our port is a DAMA slave. Returns a dict of the run """
    link = dec.peer_link(test, baud, modulo, paclen=CH, port_typ=port_typ)
    c = link.c
    if dama:
        c.own_port = SimpleNamespace(port_id=0, port_typ=port_typ, _dama_master=lambda: 'MD9MAS')
    peer = FPeer(link, baud, modulo=modulo, k=7)
    want_out = [chunk(i) for i in range(n_out)]
    want_in = tokens(b'B', 0, n_in)
    c.tx_raw += b''.join(want_out)
    peer.add(want_in)
    resets = track_resets(c, link.now)
    ev = {}

    def before(_f, meta):
        flag, nr = meta
        if mode != 'copy_nr0' or ev or link.now() >= 2.9 or flag not in ('I', 'RR', 'RNR', 'REJ'):
            return
        if wraps_nr0(c, nr):
            ev.update(t=link.now(), flag=flag, open=list(c.tx_buf_unACK), vs=c.vs, vr=c.vr)
            c.handle_rx(sabm(modulo))
            link._flush()

    def done():
        return ((not chunk_report(peer.rx, want_out)['missing'] and not stream_report(c.rx_data, want_in)['missing']
                 and not c.tx_buf_unACK and not c.tx_raw and not c._tx_buf_l3 and not peer.unacked and not peer.data)
                or c.closed or c.l3_state_id < 5 or peer.state == 'gone')

    if mode == 'copy_nr0':
        drive(link, peer, 3.0, done, before)
        t_ev = ev.get('t', 3.0)
    else:
        drive(link, peer, at)
        t_ev = at
        if busy:
            c.set_RNR()
            link._flush()
        if peer_busy:
            peer.busy = (link.clock.now + peer_busy[0], link.clock.now + peer_busy[0] + peer_busy[1])
        if mode == 'copy':
            c.handle_rx(sabm(modulo))
            link._flush()
        elif mode == 'reset':
            peer.reset()
        if busy:
            drive(link, peer, at + busy[1])
            c.unset_RNR()
            link._flush()
    finished = drive(link, peer, t_ev + max_s, done, before)
    out = chunk_report(peer.rx, want_out)
    inn = stream_report(c.rx_data, want_in)
    return dict(out=out, inn=inn, secs=round(link.now() - t_ev, 1), finished=finished, ev=ev, resets=resets,
                peer_resets=peer.resets, nr_errors=peer.nr_errors, our_resets=peer.our_resets, state=c.l3_state_id,
                closed=bool(c.closed), sent=flags(link).count('DISC'), frmr=flags(link).count('FRMR'),
                pending=c.__dict__.get('_sabm_pending'), link=link, peer=peer)


def brief(r):
    return {k: v for k, v in r.items() if k not in ('link', 'peer')}


# ================================================================ 1
class TestCopyThenLegalNr0(unittest.TestCase):
    """ REP-3 reverse side: the peer did not reset; its first frame after the copy acknowledges 6, 7 with N(R) 0 """

    def _healthy(self, r, info, max_dups):
        self.assertTrue(r['finished'], 'stall / not finished ' + info)
        self.assertEqual((r['out']['missing'], r['inn']['missing']), (0, 0), 'data lost ' + info)
        self.assertEqual(r['out']['foreign'], 0, 'garbage ' + info)
        self.assertTrue(r['out']['in_order'], 'order ' + info)
        self.assertGreaterEqual(r['state'], 5, 'link ended ' + info)
        self.assertEqual((r['sent'], r['frmr']), (0, 0), info)
        self.assertLessEqual(r['out']['dups'] + r['inn']['dups'], max_dups, 'duplicates ' + info)
        self.assertLess(r['secs'], 60.0, 'recovery time ' + info)

    def test_scripted_peer(self):
        """ Linux/TNN-like peer; its data: none (V(R) 0) or a little (V(R) 1..; only S frames after it) or
            continuous (I frames carry the N(R) 0: N(S) = V(R) shows the copy) """
        hits = 0
        for baud in (9600, 1200):
            for n_in in (0, 2, 200):
                with self.subTest(baud=baud, n_in=n_in):
                    with assert_no_logs(self, level='ERROR'):
                        r = scripted(self, baud, mode='copy_nr0', n_in=n_in)
                    ref = scripted(self, baud, mode='none', at=0.1, n_in=n_in)
                    info = f'{baud} Bd peer data {n_in}: {brief(r)} | without copy {brief(ref)["out"]} {ref["secs"]} s'
                    note('1 scripted', info)
                    if not r['ev']:
                        continue
                    hits += 1
                    self._healthy(r, info, max_dups=WINDOW)
                    # V(R) not 0: our N(R) 0 after the false reset is an N(R) error for the peer, it resets once
                    # ("the link heals with an own reset")
                    self.assertLessEqual(r['peer_resets'], 1, 'the peer had to reset more than once ' + info)
        self.assertGreater(hits, 0, 'the case never came up inside 3 s')

    def test_two_popt_stations(self):
        """ A calls B; B sends (paclen 16, k 7), A acknowledges; a copy of A's connect SABM reaches B right before
            A's first frame with N(R) 0 in B's window over 0 (2a time 30 s here, see popt_copy_nr0) """
        hits = 0
        for baud, maxframe in ((9600, 7), (9600, 3), (1200, 3)):
            for a_tokens in (0, 200):
                with self.subTest(baud=baud, maxframe=maxframe, a_tokens=a_tokens):
                    with assert_no_logs(self, level='ERROR'):
                        r = popt_copy_nr0(baud, a_tokens, repeat_s=30.0, maxframe=maxframe)
                    ref = popt_copy_nr0(baud, a_tokens, repeat_s=30.0, maxframe=maxframe, inject=False)
                    info = f'{baud} Bd k {maxframe} A data {a_tokens}: {r} | without copy {ref["total"]} s'
                    note('1 PoPT-PoPT', info)
                    if not r['ev']:
                        continue
                    hits += 1
                    self.assertTrue(r['finished'], 'stall ' + info)
                    self.assertEqual((r['ba']['missing'], r['ab']['missing']), (0, 0), 'data lost ' + info)
                    self.assertTrue(r['ba']['in_order'], info)
                    self.assertEqual(r['ba']['foreign'], 0, info)
                    self.assertLessEqual(r['ba']['dups'] + r['ab']['dups'], maxframe, 'duplicates ' + info)
                    self.assertLessEqual(r['total'], ref['total'] + 30.0, 'recovery time ' + info)
        self.assertGreater(hits, 0, 'the case never came up inside 3 s')

    def _deterministic(self, modulo, old0_arrived, peer_i=True):
        """ dec wrapped(): open m-2, m-1, 0 (9 / 129 frames), then the copy; the peer (no reset) acknowledges
            m-2, m-1 with RR N(R) 0. old0_arrived: our open frame 0 reached it after that RR (crossing). Then a
            scripted peer with the old numbers takes over; 40 chunks more each way """
        link, _open = dec.TestAmbiguousNr0.wrapped(self, modulo, peer_i)
        c = link.c
        total = modulo + 1
        resets = track_resets(c, link.now)
        peer = FPeer(link, 115200 if modulo == 128 else 9600, modulo=modulo, k=7)
        peer.vs = 1 if peer_i else 0
        peer.vr = 1 if old0_arrived else 0
        peer.rx = bytearray(b''.join(chunk_old(i) for i in range(total if old0_arrived else total - 1)))
        link.after(0.2, [(0.0, mk('RR', nr=0, modulo=modulo))])
        decided = (c.vs, c.vr, list(c.tx_buf_unACK), c.__dict__.get('_sabm_pending'))
        more = [chunk(1000 + i) for i in range(40)]
        c.tx_raw += b''.join(more)
        want_in = tokens(b'B', 0, 40)
        peer.add(want_in)
        want_out = [chunk_old(i) for i in range(total)] + more

        def done():
            return ((not chunk_report(peer.rx, want_out)['missing']
                     and not stream_report(c.rx_data, want_in)['missing']
                     and not c.tx_buf_unACK and not c.tx_raw and not c._tx_buf_l3 and not peer.unacked)
                    or c.closed or peer.state == 'gone')
        t0 = link.now()
        finished = drive(link, peer, t0 + 300, done)
        out, inn = chunk_report(peer.rx, want_out), stream_report(c.rx_data, want_in)
        info = (f'mod {modulo} old0 arrived {old0_arrived} peer_i {peer_i}: after RR 0 {decided} resets {resets} '
                f'out {out} in {inn} {round(link.now() - t0, 1)} s peer resets {peer.resets} nr errors '
                f'{peer.nr_errors} state {c.l3_state_id}')
        note('1 deterministic', info)
        self.assertTrue(finished, 'stall ' + info)
        self.assertEqual((out['missing'], inn['missing']), (0, 0), 'data lost ' + info)
        self.assertEqual(out['foreign'], 0, info)
        self.assertLessEqual(out['dups'], 3, 'duplicates ' + info)
        self.assertGreaterEqual(c.l3_state_id, 5, info)
        return out, resets

    def test_mod8_old0_lost(self):
        self._deterministic(8, False)

    def test_mod8_old0_crossing(self):
        self._deterministic(8, True)

    def test_mod8_peer_sent_nothing(self):
        self._deterministic(8, False, peer_i=False)

    def test_mod128_old0_lost(self):
        self._deterministic(128, False)

    def test_mod128_old0_crossing(self):
        self._deterministic(128, True)

    def test_how_often_copy_hits_it(self):
        """ measurement: a copy of the connect SABM at t (0.6-2.9 s, step 0.1) while both send; how many copies
            are taken as a reset, and what it costs. No loss, no stall in any of them """
        for baud in (9600, 1200):
            for n_in in (0, 200):
                false_resets, worst = [], 0
                for i in range(6, 30):
                    t = i / 10
                    with self.subTest(baud=baud, n_in=n_in, t=t):
                        r = scripted(self, baud, mode='copy', at=t, n_in=n_in)
                        info = f'{baud} Bd peer data {n_in} copy at {t}: {brief(r)}'
                        if r['resets']:
                            false_resets.append(t)
                            worst = max(worst, r['out']['dups'] + r['inn']['dups'])
                        self._healthy(r, info, max_dups=WINDOW)
                note('1 rate', f'{baud} Bd peer data {n_in}: copies taken as a reset at {false_resets} of 24 '
                               f'copy times, most duplicates {worst}')


def chunk_old(i):
    """ the chunks of dec wrapped() (b'F%03d-' padded to 16) """
    return dec.chunk(i, CH)


def popt_copy_nr0(baud, a_tokens, n_b=240, max_s=300.0, repeat_s=REPEAT_S, maxframe=7, inject=True):
    """ repeat_s: the 2a time for this run (the two-station sim with 0.1 s ticks and T2 is slower than a real
        AXIP link: a window over 0 comes only after 3 s; with 30 s the copy is still a repeat there) """
    with mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', repeat_s), \
            Sim(baud=baud, maxframe=maxframe, paclen=CH, n2=200) as sim:
        st = dict(raw=None, t=None, ev=None)

        def hook(dst, frame, raw):
            k = frame.ctl_byte
            b = sim.b
            if dst == 'B' and k.flag == 'SABM' and st['raw'] is None:
                st['raw'], st['t'] = raw, sim.clock.now
            elif (inject and dst == 'B' and st['ev'] is None and b is not None and b.l3_state_id >= 5
                  and k.flag in ('I', 'RR', 'RNR', 'REJ') and sim.clock.now - st['t'] < repeat_s - 0.1
                  and wraps_nr0(b, int(k.nr))):
                st['ev'] = (round(sim.clock.now - st['t'], 2), k.flag, list(b.tx_buf_unACK), b.vs, b.vr)
                cp = AX25Frame()
                cp.decode_ax25frame(st['raw'])
                b.handle_rx(cp)
            return True
        sim.rx_hook = hook
        assert sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5 and sim.a.l3_state_id == 5)
        want_ba = [chunk(i) for i in range(n_b)]
        want_ab = tokens(b'A', 0, a_tokens)
        sim.b.tx_raw += b''.join(want_ba)
        sim.a.tx_raw += want_ab
        resets = track_resets(sim.b, lambda: round(sim.clock.now - st['t'], 2))

        def done():
            return ((not chunk_report(sim.a.rx_data, want_ba)['missing']
                     and not stream_report(sim.b.rx_data, want_ab)['missing']
                     and not sim.a.tx_buf_unACK and not sim.b.tx_buf_unACK and not sim.b._tx_buf_l3)
                    or sim.a.closed or sim.b.closed)
        finished = sim.run_until(done, max_ticks=sim.tick + int(max_s / 0.1))
        return dict(ev=st['ev'], resets=resets, finished=finished and not sim.a.closed and not sim.b.closed,
                    ba=chunk_report(sim.a.rx_data, want_ba), ab=stream_report(sim.b.rx_data, want_ab),
                    secs=round(sim.clock.now - st['t'] - (st['ev'][0] if st['ev'] else 0.0), 1),
                    total=round(sim.clock.now - st['t'], 1), states=(sim.a.l3_state_id, sim.b.l3_state_id))


# ================================================================ 2
def pending_link(test, open_frames):
    """ P0 of the peer taken (V(R) 1); ours 0..3 out; acknowledged to 2 (open 2, 3) or all (idle); SABM at 1.5 """
    link = dec.peer_link(test, 9600, paclen=CH)
    c = link.c
    c.tx_raw += b''.join(chunk(i) for i in range(4))
    link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
    link.after(0.3, [(0.0, mk('RR', nr=2 if open_frames else 4))])
    link.at(1.5, sabm())
    test.assertIsNotNone(c.__dict__.get('_sabm_pending'))
    return link


def our_data(c):
    data = b''.join(bytes(f.payload) for f in c.tx_buf_unACK.values())
    return data + b''.join(bytes(p) for _pid, p in c._tx_buf_l3) + bytes(c.tx_raw)


class TestNoTimeLimit(unittest.TestCase):

    def test_idle_10_min_then_copy_traffic(self):
        link = pending_link(self, open_frames=False)
        c = link.c
        resets = track_resets(c, link.now)
        link.after(600.0)
        self.assertIsNotNone(c.__dict__.get('_sabm_pending'), 'still undecided after 10 min')
        link.after(0.3, [(0.0, mk('I', ns=1, nr=4, data=b'P1', cmd=True)),
                         (0.1, mk('I', ns=2, nr=4, data=b'P2', cmd=True))])
        info = f'rx {bytes(c.rx_data)} V(S) {c.vs} V(R) {c.vr} resets {resets} state {c.l3_state_id}'
        note('2 idle copy', info)
        self.assertEqual(bytes(c.rx_data), b'P0P1P2', info)
        self.assertEqual(resets, [], info)
        self.assertIsNone(c.__dict__.get('_sabm_pending'))

    def test_idle_10_min_then_reset_traffic(self):
        link = pending_link(self, open_frames=False)
        c = link.c
        resets = track_resets(c, link.now)
        link.after(600.0)
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True)),
                         (0.1, mk('I', ns=1, nr=0, data=b'Q1', cmd=True))])
        info = f'rx {bytes(c.rx_data)} V(S) {c.vs} V(R) {c.vr} resets {resets} state {c.l3_state_id}'
        note('2 idle reset', info)
        self.assertEqual(bytes(c.rx_data), b'P0Q0Q1', info)
        self.assertEqual(len(resets), 1, info)
        self.assertEqual((c.vs, c.vr), (0, 2), info)

    def test_open_frames_10_min_polls_then_reset_answer(self):
        """ our open 2, 3: T1 polls for 10 minutes (N2 1000) unanswered, then the reset peer's RR F N(R) 0 """
        link = pending_link(self, open_frames=True)
        c = link.c
        link.after(600.0)
        self.assertIsNotNone(c.__dict__.get('_sabm_pending'))
        self.assertGreaterEqual(c.l3_state_id, 5)
        n = len(link.out)
        link.after(0.3, [(0.0, mk('RR', nr=0, pf=True))])
        link.after(1.0, [(0.0, mk('RR', nr=1))])
        sent = [(o[2], o[7] if len(o) > 7 else None) for o in i_frames(link, n)]
        info = f'after RR F 0: {sent} V(S) {c.vs} open {list(c.tx_buf_unACK)} data {our_data(c)}'
        note('2 open reset', info)
        self.assertEqual(sent[0], (0, chunk(2)), info)
        self.assertTrue(our_data(c).startswith(chunk(3)), info)

    def test_open_frames_10_min_polls_then_copy_answer(self):
        link = pending_link(self, open_frames=True)
        c = link.c
        resets = track_resets(c, link.now)
        link.after(600.0)
        link.after(0.3, [(0.0, mk('RR', nr=4, pf=True))])
        self.assertEqual((resets, c.vs, list(c.tx_buf_unACK)), ([], 4, []))


class TestPendingCleared(unittest.TestCase):
    """ the undecided note must not act into a new link """

    def test_own_reset_then_peer_rr_0(self):
        """ own reset (link_reset_own, as after an N(R) error) while undecided; the peer's UA; our requeued frame
            goes as I N(S) 0; the peer's RR N(R) 0 crosses it. That is no reset of the peer.
            R53-REP-6 (red on 67864bc55): link_reset_own leaves _sabm_pending; the RR N(R) 0 fits the new window
            [0] and is taken as the ambiguous N(R) 0 of REP-3 - a second reset (requeue, careful restart, NET/ROM
            reset event). Counter-check: self._sabm_pending = None in link_reset_own - green """
        link = pending_link(self, open_frames=True)
        c = link.c
        resets = track_resets(c, link.now)
        c.link_reset_own(why='test: own reset')
        c._l3_state_exec._change_state(2)
        link._flush()
        link.after(0.3, [(0.0, mk('UA', pf=True))])
        n = len(link.out)
        link.after(0.3)
        link.after(0.3, [(0.0, mk('RR', nr=0))])
        info = (f'pending after the UA {c.__dict__.get("_sabm_pending")} resets {resets} '
                f'out {[(o[1], o[2], o[3]) for o in link.out[n:]]} open {list(c.tx_buf_unACK)}')
        note('2 own reset', info)
        self.assertEqual(resets, [], 'a second (peer) reset after our own reset ' + info)

    def test_own_reset_clears_the_note(self):
        """ R53-REP-6: the note of the old numbering must go with our own reset """
        link = pending_link(self, open_frames=True)
        c = link.c
        c.link_reset_own(why='test: own reset')
        c._l3_state_exec._change_state(2)
        link._flush()
        link.after(0.3, [(0.0, mk('UA', pf=True))])
        self.assertIsNone(c.__dict__.get('_sabm_pending'), 'note left after own reset + UA')

    def test_new_sabm_reset_clears(self):
        link = pending_link(self, open_frames=True)
        c = link.c
        resets = track_resets(c, link.now)
        link.at(5.0, sabm())
        self.assertEqual(len(resets), 1)
        self.assertIsNone(c.__dict__.get('_sabm_pending'))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        self.assertEqual(len(resets), 1)
        self.assertEqual(bytes(c.rx_data), b'P0Q0')

    def test_disc_then_new_connect_same_object(self):
        """ DISC of the peer while undecided, then a new connect (SABM) on the same link object: the new link
            starts clean; the peer's first frame RR N(R) 0 / I N(S) 0 must not reset it again """
        for first in ('RR', 'I'):
            with self.subTest(first=first):
                link = pending_link(self, open_frames=True)
                c = link.c
                link.after(0.3, [(0.0, mk('DISC', pf=True, cmd=True))])
                state_after_disc = (c.l3_state_id, c.closed)
                if c.closed:
                    note('2 disc', f'link object ended after DISC {state_after_disc}: a new connect is a new object')
                    continue
                link.after(1.0, [(0.0, sabm())])
                resets = track_resets(c, link.now)
                c.tx_raw += chunk(50)
                link.after(0.5)
                frame = (mk('RR', nr=0) if first == 'RR' else mk('I', ns=0, nr=0, data=b'N0', cmd=True))
                link.after(0.3, [(0.0, frame)])
                info = f'after DISC {state_after_disc} state {c.l3_state_id} resets {resets}'
                note('2 disc', info)
                self.assertEqual(resets, [], info)

    def test_chain_reset_at_60s_clears_and_no_double_reset(self):
        """ undecided, the peer goes on with SABMs every 2.4 s (repeats); at 60 s the chain resets; the peer's
            I N(S) 0 N(R) 0 after it is taken without a further reset """
        link = pending_link(self, open_frames=True)
        c = link.c
        resets = track_resets(c, link.now)
        t = 1.5
        while not resets and t < 70:
            t = round(t + 2.4, 2)
            link.at(t, sabm())
        self.assertEqual(len(resets), 1, resets)
        self.assertLessEqual(resets[0][0], 62.0, resets)
        self.assertIsNone(c.__dict__.get('_sabm_pending'))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        self.assertEqual(len(resets), 1, resets)
        self.assertEqual(bytes(c.rx_data), b'P0Q0')


# ================================================================ 3
class TestSpecialCases(unittest.TestCase):

    def _check(self, r, info, mode, ref=None):
        self.assertTrue(r['finished'], 'stall ' + info)
        self.assertEqual((r['out']['missing'], r['inn']['missing']), (0, 0), 'data lost ' + info)
        self.assertEqual(r['out']['foreign'], 0, info)
        self.assertGreaterEqual(r['state'], 5, info)
        if mode == 'copy':
            self.assertEqual(r['resets'], [], 'copy taken as a reset ' + info)
            self.assertEqual(r['out']['dups'] + r['inn']['dups'], 0, info)
        else:
            self.assertLessEqual(r['out']['dups'] + r['inn']['dups'],
                                 ref['out']['dups'] + ref['inn']['dups'] + 3, info)
            # its real reset happens once; our frames after the UA must not drive it into further resets
            self.assertLessEqual(r['peer_resets'], ref['peer_resets'] + 1, 'reset loop of the peer ' + info)

    def _run(self, label, **kw):
        for mode in ('copy', 'reset'):
            for at in (1.0, 2.0):
                with self.subTest(label=label, mode=mode, at=at):
                    with assert_no_logs(self, level='ERROR'):
                        r = scripted(self, mode=mode, at=at, **kw)
                    ref = None
                    if mode == 'reset':
                        with mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0):
                            ref = scripted(self, mode=mode, at=at, **kw)
                    info = f'{label} {mode} at {at}: {brief(r)}' + (f' | AX.25 2.2 ref {brief(ref)}' if ref else '')
                    note('3', info)
                    self._check(r, info, mode, ref)

    def test_mod128_copy_crossing_via_digi(self):
        for at in (0.6, 1.0, 1.5, 2.0, 2.5, 2.9):
            with self.subTest(at=at):
                r = scripted(self, baud=9600, modulo=128, mode='copy', at=at, n_in=200)
                info = f'mod 128 copy at {at}: {brief(r)}'
                note('3 mod128 crossing', info)
                self._check(r, info, 'copy')

    def test_mod128_reset_crossing(self):
        for at in (1.0, 2.5):
            with self.subTest(at=at):
                r = scripted(self, baud=9600, modulo=128, mode='reset', at=at, n_in=200)
                with mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0):
                    ref = scripted(self, baud=9600, modulo=128, mode='reset', at=at, n_in=200)
                info = f'mod 128 reset at {at}: {brief(r)} | ref {brief(ref)}'
                note('3 mod128 reset', info)
                self._check(r, info, 'reset', ref)

    def test_we_busy(self):
        self._run('we RNR', n_in=200, busy=(0.0, 4.0))

    def test_peer_busy(self):
        self._run('peer RNR', n_in=200, peer_busy=(0.0, 4.0))

    def test_dama_slave(self):
        self._run('DAMA slave', n_in=200, dama=True)

    def test_we_busy_long_real_reset(self):
        """ we stay busy 30 s; the peer resets for real 1 s after its connect. Count its SABMs (a Linux/TNN-like
            peer takes an RNR with our old N(R) as an N(R) error and resets again).
            R53-REP-7 (red on 67864bc55): the repeat is answered UA + RNR with our OLD N(R) (2a "and RNR after it
            while we are busy"); for a peer that really reset that N(R) is invalid: N(R) error, SABM again (< 3 s:
            a repeat again, UA + RNR again) - a SABM loop as long as we are busy (up to the 60 s chain limit).
            Measured: 295 resets of the peer in 30 s busy (AX.25 2.2: 1). Counter-check: no RNR behind the UA while
            undecided (the RNR goes with the decision, link_reset_by_peer ua=False) - green """
        r = scripted(self, mode='reset', at=1.0, n_in=200, busy=(0.0, 30.0))
        with mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0):
            ref = scripted(self, mode='reset', at=1.0, n_in=200, busy=(0.0, 30.0))
        info = f'busy 30 s, real reset at 1.0: {brief(r)} | AX.25 2.2 ref {brief(ref)}'
        note('3 busy long', info)
        self._check(r, info, 'reset', ref)

    def test_mod128_wrapped_reset_stream(self):
        """ 126, 127, 0 open; the peer reset for real (it has 0..125); RR N(R) 0 first; then a scripted peer
            counting from 0: our stream exact, nothing twice """
        link, _open = dec.TestAmbiguousNr0.wrapped(self, 128, True)
        c = link.c
        peer = FPeer(link, 115200, modulo=128, k=7)
        peer.rx = bytearray(b''.join(chunk_old(i) for i in range(126)))
        link.after(0.2, [(0.0, mk('RR', nr=0, modulo=128))])
        want_out = [chunk_old(i) for i in range(129)] + [chunk(1000 + i) for i in range(40)]
        c.tx_raw += b''.join(want_out[129:])
        want_in = tokens(b'B', 0, 40)
        peer.add(want_in)
        t0 = link.now()
        finished = drive(link, peer, t0 + 300, lambda: (not chunk_report(peer.rx, want_out)['missing']
                                                        and not stream_report(c.rx_data, want_in)['missing']
                                                        and not c.tx_buf_unACK and not c._tx_buf_l3))
        out, inn = chunk_report(peer.rx, want_out), stream_report(c.rx_data, want_in)
        info = f'out {out} in {inn} {round(link.now() - t0, 1)} s nr errors {peer.nr_errors}'
        note('3 mod128 wrapped reset', info)
        self.assertTrue(finished, info)
        self.assertEqual((out['missing'], out['dups'], inn['missing']), (0, 0, 0), info)


if __name__ == '__main__':
    unittest.main()
