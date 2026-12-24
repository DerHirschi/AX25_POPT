"""
DEV-Testwache R53, against doc/protokolle/AX25_PEER_RESET.md 2a/3.2 as of 9c8237e8e (written from the spec, not from
tests/test_ax25_sabm_repeat_decide_r53.py of DEV-AX25): a SABM(E) less than 3 s after the last one gets UA only; where
the numberings differ the NEXT frame of the peer decides (copy: old numbers; real reset: N(R) 0 / I N(S) 0); "in
doubt the reset"; undecided after 60 s a copy; a SABM is a repeat only up to 60 s after the last SABM taken as reset.

1. TestRealResetGrid: a real reset 0.5-2.9 s after the connect SABM with load both ways, 1200/9600 Bd: two PoPT
   stations (test_ax25_l2_two_station_sim) and a scripted Linux/TNN-like peer (ScriptPeer). Streams complete, no
   duplicates beyond a reset on both sides, no stall.
2. TestAmbiguousNr0: our open window wraps over 0 (V(A) 6, V(S) 1: N(R) 0 is a valid acknowledgement) and the
   peer's first frame after its real reset is RR/RNR/REJ N(R) 0, or a second SABM.
3. TestCopiesStayCopies: SABM copies (digi/MCast) 0.6-2.9 s after the connect while I frames run both ways.
4. TestPending: nothing comes after the UA (our polls), our own I frames meanwhile, DISC/DM/FRMR, busy, DAMA slave.
5. TestSixtySeconds: a SABM chain every 2.4 s with and without progress.
6. modulo 128 (SABME) variants of 1 and 2 inside the classes.

Calls MD<n>xxx only (MD1AAA us, MD1BBB the peer).
"""
import logging
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import ax25Connection
from tests.test_proto_r53_peer_reset_burst import Link, flags, i_frames, mk, sabm
from tests.test_proto_r53_sabm_repeat import real_reset_run, stream_report, tokens

TICK = 0.05
BUNDLE_MAX_S = 60.0     # spec 2a/3.2; deliberately not imported from the code
PEER_T1 = 2.4


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def note(*a):
    print('[r53-decide]', *a, file=sys.stderr)


class PLink(Link):
    """ Link that also hands the payload of our I frames to the peer: (t, flag, ns, nr, pf, cmd, octets, payload) """

    def _flush(self):
        c = self.c
        if c.closed or self.clock.now < c.t2:
            return
        frames = list(c.tx_buf_ctl) + list(c.tx_buf_2send)
        c.tx_buf_ctl, c.tx_buf_2send = [], []
        c.REJ_is_set = False
        for f in frames:
            f.encode_ax25frame()
            k = f.ctl_byte
            sent = (self.now(), k.flag, int(k.ns) if k.flag == 'I' else None,
                    int(k.nr) if k.flag in ('I', 'RR', 'RNR', 'REJ') else None, bool(k.pf), bool(k.cmd),
                    len(f.data_bytes), bytes(f.payload) if k.flag == 'I' else b'')
            self.out.append(sent)
            if self.peer is not None:
                self.peer(self, sent)


class ScriptPeer:
    """ A Linux/TNN-like peer: window k, no P on I frames, acknowledges in-sequence I frames (RR after 0.1 s or
        piggybacked), one REJ per gap, answers a poll with F, its T1 (3 s) polls and sends again from N(R) after
        the F answer. An invalid N(R) of ours: its own reset (Linux: N(R) error recovery = SABM). Its reset: SABM,
        it waits for UA, counts from 0, its unacknowledged frames go first again (Linux requeue). Frames both ways
        take octets * 10 / baud + 20 ms (crossing frames). """

    def __init__(self, link, baud, modulo=8, k=7, paclen=64):
        self.link, self.baud, self.mod, self.k, self.paclen = link, baud, modulo, k, paclen
        link.peer = self._from_us
        self.data = []
        self.unacked = []           # [(ns, chunk)]
        self.vs = self.vr = 0
        self.rx = bytearray()
        self.state = 'up'
        self.rej = False
        self.ack_due = None
        self.t1 = None
        self.to_us = []             # (t, frame)
        self.from_us = []           # (t, sent)
        self.busy_until = 0.0
        self.resets = 0
        self.nr_errors = 0
        self.our_resets = 0

    # ---- helpers
    def now(self):
        return self.link.clock.now

    def add(self, data):
        self.data += [data[i:i + self.paclen] for i in range(0, len(data), self.paclen)]

    def _send(self, frame, octets=20):
        t = max(self.now(), self.busy_until) + octets * 10 / self.baud + 0.02
        self.busy_until = t
        self.to_us.append((t, frame))

    def _i(self, ns, chunk):
        self._send(mk('I', ns=ns, nr=self.vr, data=chunk, cmd=True, modulo=self.mod), 20 + len(chunk))
        self.ack_due = None

    def _rr(self, pf=False, cmd=False, kind='RR'):
        self._send(mk(kind, nr=self.vr, pf=pf, cmd=cmd, modulo=self.mod))
        self.ack_due = None

    def reset(self):
        """ its own link reset (as after an N(R) error or FRMR) """
        self.resets += 1
        self.state = 'wait_ua'
        self.data = [ch for _ns, ch in self.unacked] + self.data
        self.unacked = []
        self.vs = self.vr = 0
        self.rej = False
        self.ack_due = None
        self._send(sabm(self.mod))
        self.t1 = self.now() + 3.0

    def _nr(self, nr):
        va = self.unacked[0][0] if self.unacked else self.vs
        if (nr - va) % self.mod > (self.vs - va) % self.mod:
            self.nr_errors += 1
            self.reset()
            return False
        while self.unacked and self.unacked[0][0] != nr:
            self.unacked.pop(0)
        self.t1 = self.now() + 3.0 if self.unacked else None
        return True

    def _from_us(self, _link, sent):
        delay = sent[6] * 10 / self.baud + 0.02
        self.from_us.append((self.now() + delay, sent))

    def _take(self, sent):
        _t, flag, ns, nr, pf, cmd, _o, payload = sent
        if flag in ('DISC', 'DM'):
            self.state = 'gone'
            return
        if flag in ('SABM', 'SABME'):           # our own link reset: UA, counters 0, its open frames again
            self.our_resets += 1
            self.data = [ch for _ns, ch in self.unacked] + self.data
            self.unacked = []
            self.vs = self.vr = 0
            self.rej = False
            self.state = 'up'
            self.t1 = None
            self._send(mk('UA', pf=pf, modulo=self.mod))
            return
        if self.state == 'wait_ua':
            if flag == 'UA':
                self.state = 'up'
                self.t1 = None
            return
        if self.state != 'up' or flag not in ('I', 'RR', 'RNR', 'REJ'):
            return
        if not self._nr(nr):
            return
        if flag == 'I':
            if ns == self.vr:
                self.rx += payload
                self.vr = (self.vr + 1) % self.mod
                self.rej = False
                if self.ack_due is None:
                    self.ack_due = self.now() + 0.1
            elif not self.rej:
                self.rej = True
                self._rr(kind='REJ')
        if flag == 'REJ' or (pf and not cmd):
            self._resend()
        if pf and cmd:
            self._rr(pf=True)

    def _resend(self):
        for ns, ch in self.unacked:
            self._i(ns, ch)

    def pump(self):
        t = self.now()
        due = [s for s in self.from_us if s[0] <= t]
        self.from_us = [s for s in self.from_us if s[0] > t]
        for _t, sent in due:
            self._take(sent)
        if self.state == 'wait_ua' and self.t1 is not None and t >= self.t1:
            self._send(sabm(self.mod))
            self.t1 = t + 3.0
        if self.state != 'up':
            return
        while self.data and len(self.unacked) < self.k:
            ch = self.data.pop(0)
            self.unacked.append((self.vs, ch))
            self._i(self.vs, ch)
            self.vs = (self.vs + 1) % self.mod
            if self.t1 is None:
                self.t1 = t + 3.0
        if self.ack_due is not None and t >= self.ack_due:
            self._rr()
        if self.t1 is not None and t >= self.t1:
            self._rr(pf=True, cmd=True)          # T1: poll
            self.t1 = t + 3.0


def drive(link, peer, until, done=None):
    """ link and peer on the virtual clock until (s after t0) or done() """
    while link.clock.now < link.t0 + until:
        peer.pump()
        while peer.to_us and peer.to_us[0][0] <= link.clock.now:
            link.c.handle_rx(peer.to_us.pop(0)[1])
            link._flush()
        if not link.c.closed:
            link.c.exec_cron()
            link._flush()
        if done is not None and done():
            return True
        link.clock.now += TICK
    return False


def peer_link(test, baud, modulo=8, paclen=64, maxframe=7, port_typ='KISSSER'):
    link = PLink(port_typ=port_typ, baud=baud, vias=0, paclen=paclen)
    test.addCleanup(link.stop)
    link.at(0.0, sabm(modulo))
    test.assertEqual((link.c.l3_state_id, link.c.modulo), (5, modulo))
    if modulo == 8:
        link.c.parm_MaxFrame = maxframe
    link.c.parm_N2 = 1000
    return link


def scripted_run(test, t_reset, baud, modulo=8, n1=40, n2=200, max_s=600, reset=True):
    """ the scripted peer connects at 0; both send n1 tokens; at t_reset its real reset (reset False: nothing);
        then n2 more each. Returns (report us->peer, report peer->us, seconds after t_reset, peer, link) """
    link = peer_link(test, baud, modulo)
    peer = ScriptPeer(link, baud, modulo=modulo)
    want_out, want_in = tokens(b'A', 0, n1), tokens(b'B', 0, n1)
    link.c.tx_raw += want_out
    peer.add(want_in)
    drive(link, peer, t_reset)
    if reset:
        peer.reset()
    t0 = link.clock.now
    more_out, more_in = tokens(b'C', 0, n2), tokens(b'D', 0, n2)
    link.c.tx_raw += more_out
    peer.add(more_in)
    want_out += more_out
    want_in += more_in
    c = link.c

    def done():
        return ((not stream_report(peer.rx, want_out)['missing'] and not stream_report(c.rx_data, want_in)['missing']
                 and not c.tx_buf_unACK and not c.tx_raw and not peer.unacked and not peer.data)
                or c.closed or peer.state == 'gone')
    drive(link, peer, t_reset + max_s, done)
    out, inn = stream_report(peer.rx, want_out), stream_report(c.rx_data, want_in)
    out.update(state=c.l3_state_id, open=len(c.tx_buf_unACK), peer_resets=peer.resets, nr_errors=peer.nr_errors,
               our_resets=peer.our_resets, peer_end=(peer.state, peer.vs, peer.vr, [u[0] for u in peer.unacked],
                                                    len(peer.data)), our_end=(c.vs, c.vr, len(c.tx_raw)),
               last=[o[:6] for o in link.out[-4:]])
    return out, inn, round(link.clock.now - t0, 1), peer, link


GRID = (0.5, 1.0, 1.5, 2.0, 2.5, 2.9)


# ================================================================ 1 (and 6)
class TestRealResetGrid(unittest.TestCase):

    def test_two_popt_stations(self):
        """ A resets for real (link_reset_own) t s after its connect SABM; B applies 2a and decides """
        for baud in (9600, 1200):
            for t in GRID:
                with self.subTest(baud=baud, t_reset=t):
                    ab, ba, secs, b_vr = real_reset_run(t, baud)
                    ref_ab, ref_ba, ref_secs, _ = real_reset_run(t, baud, repeat_s=0.0)
                    info = (f'{baud} Bd t {t}: A->B {ab} B->A {ba} {secs} s (B V(R) {b_vr}) | reset both sides: '
                            f'dups {ref_ab["dups"]}/{ref_ba["dups"]} {ref_secs} s')
                    note('1 PoPT-PoPT', info)
                    self.assertEqual((ab['missing'], ba['missing']), (0, 0), 'data lost ' + info)
                    self.assertLessEqual(ab['dups'] + ba['dups'], ref_ab['dups'] + ref_ba['dups'], 'dups ' + info)
                    self.assertLessEqual(secs, max(60.0, 2 * ref_secs), 'stall ' + info)

    def _scripted(self, modulo, bauds=(9600, 1200), grid=GRID):
        for baud in bauds:
            for t in grid:
                with self.subTest(baud=baud, t_reset=t, modulo=modulo):
                    out, inn, secs, peer, _link = scripted_run(self, t, baud, modulo=modulo)
                    with mock.patch.object(ax25Connection, 'PEER_SABM_REPEAT_S', 0.0):   # AX.25 2.2: always reset
                        ref_out, ref_inn, ref_secs, _p, _l = scripted_run(self, t, baud, modulo=modulo)
                    info = (f'mod {modulo} {baud} Bd t {t}: us->peer {out} peer->us {inn} {secs} s | every SABM a '
                            f'reset: missing {ref_out["missing"]}/{ref_inn["missing"]} dups {ref_out["dups"]}/'
                            f'{ref_inn["dups"]} peer resets {ref_out["peer_resets"]} {ref_secs} s')
                    note('1 scripted', info)
                    # the scripted peer itself is not perfect (1200 Bd t 2.5/2.9: one token lost and a stall with
                    # 2a off as well): measured against the same run with every SABM a reset (AX.25 2.2)
                    self.assertLessEqual(out['missing'], ref_out['missing'], 'data lost ' + info)
                    self.assertLessEqual(inn['missing'], ref_inn['missing'], 'data lost ' + info)
                    window = 7 * 64 // 7                 # one window of the peer in tokens
                    self.assertLessEqual(out['dups'], ref_out['dups'] + window, 'our data twice ' + info)
                    self.assertLessEqual(inn['dups'], ref_inn['dups'] + window, 'peer data twice ' + info)
                    self.assertLessEqual(secs, max(60.0, 2 * ref_secs), 'stall ' + info)

    def test_scripted_linux_tnn_peer(self):
        self._scripted(8)

    def test_scripted_linux_tnn_peer_mod128(self):
        """ 6: SABME, the same grid at 9600 Bd and two points at 1200 """
        self._scripted(128, bauds=(9600,))
        self._scripted(128, bauds=(1200,), grid=(1.0, 2.5))


# ================================================================ 2 (and 6)
def chunk(i, size=16):
    return (b'F%03d-' % i).ljust(size, b'.')


class TestAmbiguousNr0(unittest.TestCase):
    """ our window wraps over 0, so N(R) 0 is a valid acknowledgement. The peer reset for real (it has none of our
        open frames: they arrived before its reset with old numbers, or after it out of sequence). 2a: "In doubt
        the reset"; section 2: the unacknowledged frames go out again from N(S) 0. Nothing of ours may vanish. """

    def wrapped(self, modulo=8, peer_i=True):
        """ connect at 0; 9 frames of ours (mod 8; 129 mod 128), all but the last three acknowledged: open
            m-2, m-1, 0. peer_i: one I frame of the peer taken (V(R) 1). Then the SABM again (< 3 s): UA only """
        fast = modulo == 128
        link = peer_link(self, 115200 if fast else 9600, modulo, paclen=16,
                         port_typ='AXIP' if fast else 'KISSSER')
        c = link.c
        total = modulo + 1
        first = modulo - 2
        c.tx_raw += b''.join(chunk(i) for i in range(first))
        if peer_i:
            link.after(0.05, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True, modulo=modulo))])
        acked = 0
        for _ in range(400):
            link.after(TICK)
            sent = len(i_frames(link))
            if sent != acked and c.tx_buf_unACK:     # each acknowledgement once (a frame of the peer moves T2)
                acked = sent
                c.handle_rx(mk('RR', nr=c.vs, modulo=modulo))
                link._flush()
            if sent >= first and not c.tx_buf_unACK:
                break
        c.tx_raw += b''.join(chunk(i) for i in range(first, total))
        for _ in range(100):
            link.after(TICK)
            if len(c.tx_buf_unACK) >= 3:
                break
        self.assertEqual(list(c.tx_buf_unACK), [modulo - 2, modulo - 1, 0],
                         f'paclen {c.parm_PacLen} sent {[(o[1], o[2], o[6]) for o in link.out[-12:]]}')
        self.assertLess(link.now(), 2.8, 'the setup must stay inside the 3 s of 2a')
        self.n_sabm = len(link.out)
        link.at(link.now() + 0.1, sabm(modulo))
        self.assertTrue(c._sabm_repeat, 'precondition: the SABM is taken as a repeat')
        self.assertEqual(flags(link, self.n_sabm).count('I'), 0)
        return link, [chunk(i) for i in (total - 3, total - 2, total - 1)]

    def our_open_data(self, link):
        """ what of ours is not acknowledged, in sending order: open frames, then the requeued L3 buffer """
        c = link.c
        data = b''.join(bytes(f.payload) for f in c.tx_buf_unACK.values())
        data += b''.join(bytes(p) for _pid, p in c._tx_buf_l3)
        return data + bytes(c.tx_raw)

    def _first(self, kind, modulo=8, peer_i=True):
        link, open_chunks = self.wrapped(modulo, peer_i)
        c = link.c
        before = (c.vs, c.vr, list(c.tx_buf_unACK))
        link.after(0.2, [(0.0, mk(kind, nr=0, modulo=modulo))])
        after_s = (c.vs, c.vr, list(c.tx_buf_unACK), c.__dict__.get('_sabm_pending'))
        link.after(0.2, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True, modulo=modulo))])
        info = (f'{kind} N(R) 0 mod {modulo} peer_i {peer_i}: before {before}, after it {after_s}, after I N(S) 0 '
                f'{(c.vs, c.vr, list(c.tx_buf_unACK), c.__dict__.get("_sabm_pending"))}, rx {bytes(c.rx_data)}')
        note('2', info)
        want = b''.join(open_chunks)
        self.assertTrue(self.our_open_data(link).startswith(want),
                        f'our open frames {open_chunks} must go out again after the real reset: {info}')
        self.assertTrue(bytes(c.rx_data).endswith(b'Q0'), info)

    def test_rr_0_first(self):
        self._first('RR')

    def test_rnr_0_first(self):
        self._first('RNR')

    def test_rej_0_first(self):
        self._first('REJ')

    def test_rr_0_first_peer_side_alike(self):
        """ V(R) 0 as well (the peer sent nothing yet): its I N(S) 0 cannot tell either """
        self._first('RR', peer_i=False)

    def test_rr_0_first_mod128(self):
        self._first('RR', modulo=128)

    def test_rej_0_first_mod128(self):
        self._first('REJ', modulo=128)

    def test_second_sabm_first(self):
        """ the first frame after the repeat is another SABM (a second real reset, again < 3 s): UA, then its
            I N(S) 0 N(R) 0 decides - Q0 taken, our open frames again from N(S) 0 """
        link = peer_link(self, 9600, paclen=16)
        c = link.c
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        link.after(0.3, [(0.0, mk('RR', nr=2))])
        self.assertEqual(list(c.tx_buf_unACK), [2, 3])
        n = len(link.out)
        link.at(1.0, sabm())
        link.at(2.0, sabm())
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        info = f'out {flags(link, n)} V(S) {c.vs} V(R) {c.vr} rx {bytes(c.rx_data)} open {list(c.tx_buf_unACK)}'
        note('2 second SABM', info)
        self.assertEqual(flags(link, n).count('UA'), 2, info)
        self.assertEqual(bytes(c.rx_data), b'P0Q0', info)
        self.assertTrue(self.our_open_data(link).startswith(chunk(2) + chunk(3)), info)
        self.assertEqual(c.vr, 1, info)


# ================================================================ 3
class TestCopiesStayCopies(unittest.TestCase):

    def test_copy_while_i_frames_cross(self):
        """ the scripted peer never resets; a copy of its connect SABM comes again t s later (digi) """
        for baud in (9600, 1200):
            for t in (0.6, 1.0, 1.5, 2.0, 2.5, 2.9):
                with self.subTest(baud=baud, t_copy=t):
                    link = peer_link(self, baud)
                    peer = ScriptPeer(link, baud)
                    c = link.c
                    want_out, want_in = tokens(b'A', 0, 120), tokens(b'B', 0, 120)
                    c.tx_raw += want_out
                    peer.add(want_in)
                    calls = []
                    orig = c.link_reset_by_peer
                    c.link_reset_by_peer = lambda *a, **k: (calls.append(link.now()), orig(*a, **k))[1]
                    drive(link, peer, t)
                    state = (c.vs, c.vr, len(c.tx_buf_unACK))
                    c.handle_rx(sabm())
                    link._flush()
                    drive(link, peer, t + 300, lambda: (bytes(peer.rx) == want_out
                                                        and bytes(c.rx_data) == want_in and not c.tx_buf_unACK))
                    out, inn = stream_report(peer.rx, want_out), stream_report(c.rx_data, want_in)
                    info = (f'{baud} Bd copy at {t} (V(S), V(R), open {state}): resets {calls} us->peer {out} '
                            f'peer->us {inn} peer resets {peer.resets} t {link.now()}')
                    note('3', info)
                    self.assertEqual(calls, [], 'a copy taken as a reset ' + info)
                    self.assertTrue(out['exact'] and inn['exact'], info)
                    self.assertEqual(peer.resets, 0, info)

    def _pending(self):
        link = peer_link(self, 9600, paclen=16)
        c = link.c
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        link.after(0.3, [(0.0, mk('RR', nr=2))])
        link.at(1.5, sabm())
        self.assertIsNotNone(c._sabm_pending)
        return link

    def test_copy_then_rr_old_nr(self):
        for nr in (2, 3, 4):
            with self.subTest(nr=nr):
                link = self._pending()
                c = link.c
                link.after(0.2, [(0.0, mk('RR', nr=nr))])
                self.assertIsNone(c._sabm_pending)
                self.assertEqual((c.vs, c.vr, bytes(c.rx_data)), (4, 1, b'P0'))
                self.assertEqual(list(c.tx_buf_unACK), list(range(nr, 4)))

    def test_copy_then_rr_old_nr_equal_va(self):
        """ the peer's crossing RR repeats its last N(R) (= V(A) 2): a copy """
        link = self._pending()
        link.after(0.2, [(0.0, mk('RR', nr=2))])
        self.assertIsNone(link.c._sabm_pending)
        self.assertEqual(link.c.vs, 4)

    def test_copy_then_i_ns_vr(self):
        link = self._pending()
        c = link.c
        link.after(0.2, [(0.0, mk('I', ns=1, nr=2, data=b'P1', cmd=True))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr, bytes(c.rx_data)), (4, 2, b'P0P1'))

    def test_mcast_burst_copy_sabm_and_copy_of_first_i(self):
        """ duplicates come in bursts (MCast/AXIP): the SABM copy and a copy of the peer's FIRST I frame (N(S) 0,
            N(R) 0) together. 2a takes it as a real reset (in doubt the reset; "a copy taken as a reset costs a
            duplicate"). Characterisation: P0 reaches the application twice; recorded, spec-conform """
        link = self._pending()
        c = link.c
        link.after(0.2, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        note('3 mcast burst', f'rx {bytes(c.rx_data)} V(S) {c.vs} V(R) {c.vr}')
        self.assertIn(bytes(c.rx_data), (b'P0', b'P0P0'))


# ================================================================ 4
class TestPending(unittest.TestCase):

    def pending(self, baud=9600, ack=True):
        """ P0 of the peer taken (V(R) 1); ours 0..3 out, acked to 2 (ack) or not; SABM at 1.5: pending """
        link = peer_link(self, baud, paclen=16)
        c = link.c
        c.parm_N2 = 1000
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        if ack:
            link.after(0.3, [(0.0, mk('RR', nr=2))])
        link.at(1.5, sabm())
        self.assertIsNotNone(c._sabm_pending)
        self.n = len(link.out)
        return link

    def test_silence_our_polls_then_rr_0(self):
        link = self.pending()
        c = link.c
        link.after(10.0)
        polls = [o for o in link.out[self.n:] if o[1] == 'RR' and o[4] and o[5]]
        info = f'after the UA: {[(o[0], o[1], o[3], o[4]) for o in link.out[self.n:]]}'
        note('4a', info)
        self.assertTrue(polls, 'T1 polls while frames are open ' + info)
        self.assertTrue(all(p[3] == 1 for p in polls), 'polls carry the old V(R) ' + info)
        self.assertIsNotNone(c._sabm_pending)
        link.after(0.3, [(0.0, mk('RR', nr=0, pf=True))])            # the reset peer's F answer
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr), (1, 0), info)
        self.assertTrue(self.our_data(link).startswith(chunk(2) + chunk(3)))

    def test_silence_our_polls_then_rr_old(self):
        link = self.pending()
        c = link.c
        link.after(10.0)
        link.after(0.3, [(0.0, mk('RR', nr=4, pf=True))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr, list(c.tx_buf_unACK)), (4, 1, []))

    def test_silence_idle_t3_poll(self):
        """ nothing open (all acknowledged): T3 polls; the reset peer's RR F N(R) 0 decides (N(R) 0 is outside
            V(A)..V(S) = 4..4) """
        link = peer_link(self, 9600, paclen=16)
        c = link.c
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        link.after(0.3, [(0.0, mk('RR', nr=4))])
        link.at(1.5, sabm())
        n = len(link.out)
        link.after(200.0)
        polls = [o for o in link.out[n:] if o[1] == 'RR' and o[4]]
        note('4a idle', f'polls {[(o[0], o[3]) for o in polls]} pending {c._sabm_pending}')
        self.assertTrue(polls)
        self.assertEqual(polls[0][3], 1)
        # the reset peer talks only now (> 60 s: no decision any more): I N(S) 0 N(R) 0. Our N(R) error recovery
        # (SABM) -> its UA -> it sends Q0 again (Linux requeue). Q0 must arrive once.
        n = len(link.out)
        link.after(3.0, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        if 'SABM' not in flags(link, n):
            # no reaction: the peer's T1 poll for its Q0 (RR P N(R) 0); our F answer with N(R) 1 would acknowledge
            # the Q0 we dropped
            link.after(3.0, [(0.0, mk('RR', nr=0, pf=True, cmd=True))])
        out = [(o[1], o[3], o[4]) for o in link.out[n:]]
        if 'SABM' in flags(link, n):
            link.after(3.0, [(0.0, mk('UA', pf=True)), (0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        info = f'after it {out} rx {bytes(c.rx_data)} V(S) {c.vs} V(R) {c.vr} state {c.l3_state_id}'
        note('4a idle late I', info)
        self.assertEqual(bytes(c.rx_data), b'P0Q0', info)

    def test_idle_peer_answers_t3_poll_after_60s(self):
        """ realistic: the reset peer answers our T3 poll (> 60 s: undecided = copy) with RR F N(R) 0, later it
            sends Q0 (I N(S) 0 N(R) 0) and polls for it. Q0 must arrive (or the link reset), never be acknowledged
            unseen """
        link = peer_link(self, 9600, paclen=16)
        c = link.c
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        link.after(0.3, [(0.0, mk('RR', nr=4))])
        link.at(1.5, sabm())
        n = len(link.out)
        for _ in range(4000):
            link.after(TICK)
            if any(o[1] == 'RR' and o[4] and o[5] for o in link.out[n:]):
                break
        link.after(1.0, [(0.0, mk('RR', nr=0, pf=True))])
        q0_t = link.now()
        link.after(3.0, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        for _ in range(3):
            if 'SABM' in flags(link, n):
                break
            link.after(3.0, [(0.0, mk('RR', nr=0, pf=True, cmd=True))])
        out = [(o[0], o[1], o[3], o[4]) for o in link.out[n:]]
        # a frame of ours with N(R) 1 after Q0 acknowledges Q0 for the peer (its V(S) 1): it does not send Q0
        # again after our SABM (Linux requeues only what is unacknowledged)
        acked = [o for o in link.out[n:] if o[0] > q0_t and o[1] in ('RR', 'RNR', 'REJ', 'I') and o[3] == 1]
        if 'SABM' in flags(link, n):
            link.after(3.0, [(0.0, mk('UA', pf=True))] + ([] if acked else
                                                          [(0.1, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))]))
        info = f'Q0 acknowledged unseen by {acked[:1]}; after the poll {out} rx {bytes(c.rx_data)} V(S) {c.vs} V(R) {c.vr} state {c.l3_state_id}'
        note('4a idle answered', info)
        self.assertEqual(bytes(c.rx_data), b'P0Q0', info)

    def our_data(self, link):
        c = link.c
        data = b''.join(bytes(f.payload) for f in c.tx_buf_unACK.values())
        return data + b''.join(bytes(p) for _pid, p in c._tx_buf_l3) + bytes(c.tx_raw)

    def test_own_i_frames_meanwhile_requeued(self):
        """ we send new I frames with the old numbers while undecided; the reset found later puts all open ones
            back from N(S) 0, in order, once """
        link = peer_link(self, 9600, paclen=16)
        c = link.c
        c.tx_raw += b''.join(chunk(i) for i in range(4))
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'P0', cmd=True))])
        link.after(0.3, [(0.0, mk('RR', nr=4))])
        link.at(1.5, sabm())
        self.assertIsNotNone(c._sabm_pending)
        self.n = len(link.out)
        c.tx_raw += chunk(4) + chunk(5)
        link.after(3.0)
        sent = [(o[2], o[7]) for o in i_frames(link, self.n)]
        self.assertEqual([s[0] for s in sent], [4, 5], f'new frames with the old numbering: {sent} '
                         f'{link.out[self.n:]} k {c.k_max()} open {list(c.tx_buf_unACK)} raw {len(c.tx_raw)}')
        n = len(link.out)
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        info = f'after the decision {[(o[1], o[2], o[7]) for o in link.out[n:]]} open {list(c.tx_buf_unACK)}'
        note('4b', info)
        self.assertEqual(self.our_data(link), chunk(4) + chunk(5), info)
        first = i_frames(link, n)
        self.assertTrue(first and first[0][2] == 0 and first[0][7] == chunk(4), info)

    def test_disc_dm_frmr(self):
        for kind in ('DISC', 'DM', 'FRMR'):
            with self.subTest(kind=kind):
                link = self.pending()
                c = link.c
                link.after(0.3, [(0.0, mk(kind, pf=kind == 'DISC', cmd=kind == 'DISC'))])
                out = flags(link, self.n)
                note('4c', kind, out, c.l3_state_id, c.__dict__.get('_sabm_pending'))
                if kind == 'DISC':
                    self.assertIn('UA', out)
                    self.assertLess(c.l3_state_id, 5)
                elif kind == 'DM':
                    self.assertLess(c.l3_state_id, 5)
                else:
                    self.assertIn(out[-1] if out else None, ('SABM', 'SABME'), out)

    def test_frmr_then_own_reset_then_data(self):
        """ FRMR in the pending state: our own reset (SABM); after the peer's UA the stale pending note must not
            turn the peer's next frames into a reset of the reset """
        link = self.pending()
        c = link.c
        link.after(0.3, [(0.0, mk('FRMR'))])
        link.after(0.3, [(0.0, mk('UA', pf=True))])
        self.assertEqual((c.l3_state_id, c.vr), (5, 0))
        vs = c.vs
        link.after(0.3, [(0.0, mk('I', ns=0, nr=vs, data=b'Q0', cmd=True))])
        link.after(0.3, [(0.0, mk('I', ns=1, nr=vs, data=b'Q1', cmd=True))])
        info = f'V(S) {c.vs} V(R) {c.vr} rx {bytes(c.rx_data)} pending {c.__dict__.get("_sabm_pending")}'
        note('4c FRMR', info)
        self.assertEqual(bytes(c.rx_data), b'P0Q0Q1', info)
        self.assertEqual(c.vr, 2, info)

    def test_busy(self):
        link = self.pending()
        c = link.c
        c.is_RNR = True
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=True))])
        out = flags(link, self.n)
        note('4d busy', out, c.l3_state_id, bytes(c.rx_data))
        self.assertEqual(c.l3_state_id, 8)
        self.assertIn('RNR', out)

    def test_peer_rnr_0_first(self):
        """ the peer is busy after its reset: RNR N(R) 0 decides as RR N(R) 0 """
        link = self.pending()
        c = link.c
        link.after(0.3, [(0.0, mk('RNR', nr=0))])
        self.assertIsNone(c._sabm_pending)
        self.assertEqual((c.vs, c.vr), (0, 0))

    def test_dama_slave(self):
        """ DAMA slave: the delayed reset, then our I frame goes without P (2.5), window 1 """
        link = self.pending()
        c = link.c
        c.own_port = SimpleNamespace(port_id=0, port_typ='KISSSER', _dama_master=lambda: 'MD9MAS')
        n = len(link.out)
        link.after(0.3, [(0.0, mk('I', ns=0, nr=0, data=b'Q0', cmd=False))])
        sent = i_frames(link, n)
        note('4e dama', [(o[2], o[4]) for o in sent], bytes(c.rx_data))
        self.assertEqual(bytes(c.rx_data), b'P0Q0')
        self.assertTrue(sent, 'our open frames go again')
        self.assertEqual([(o[2], o[4]) for o in sent], [(0, False)])


# ================================================================ 5
class TestSixtySeconds(unittest.TestCase):

    def chain(self, progress, until=400.0):
        link = peer_link(self, 1200, paclen=64)
        c = link.c
        c.tx_raw += b'x' * 64 * 60
        link.after(0.3)
        log = []
        j = 1
        while j * PEER_T1 < until and c.l3_state_id >= 5:
            t = round(j * PEER_T1, 2)
            n = len(link.out)
            link.at(t, sabm())
            link.after(0.3)
            out = flags(link, n)
            kind = 'DISC' if 'DISC' in out else ('repeat' if c.__dict__.get('_sabm_repeat') else 'reset')
            log.append((t, kind))
            if progress and kind != 'DISC' and c.tx_buf_unACK:
                link.after(0.5, [(0.0, mk('RR', nr=c.vs, pf=True))])
            j += 1
        return link, log

    def test_without_progress(self):
        link, log = self.chain(progress=False)
        resets = [t for t, k in log if k == 'reset']
        disc = [t for t, k in log if k == 'DISC']
        note('5 no progress', 'resets at', resets, 'DISC at', disc, link.c.__dict__.get('l2_end_cause'))
        self.assertEqual(resets[0], 60.0, f'the first SABM 60 s after the connect SABM starts a new bundle: {log}')
        self.assertTrue(all(k == 'repeat' for t, k in log if t < 60.0))
        self.assertTrue(disc, log)
        self.assertLessEqual(disc[0], 4 * BUNDLE_MAX_S + PEER_T1, log)

    def test_with_progress(self):
        link, log = self.chain(progress=True)
        note('5 progress', [x for x in log if x[1] != 'repeat'], link.c.l3_state_id)
        self.assertNotIn('DISC', [k for _t, k in log])
        self.assertGreaterEqual(link.c.l3_state_id, 5)


if __name__ == '__main__':
    unittest.main()
