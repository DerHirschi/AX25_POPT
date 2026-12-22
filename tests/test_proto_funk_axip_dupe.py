"""
AXIP I-frame duplicate filter (R43 AX25-52, spec 58dc9eb8 doc/protokolle/foreign_protocols_axip_agwpe.md
'I-frame duplicate filter', implementation 9c0dee98) on whole links: two PoPT links (AppConn) over a path that plays
AXIP - no foreign traffic, short TXD, 9600 Bd, loss per datagram, and late copies of datagrams (0.1 to 3 s, as
DEV-Multicast measured). Each station runs its port's filter (axip_dupe.AxipIDupeFilter + i_frame_poll, as
ax25Port_AXIP._axip_i_copy) before the link sees a frame.

Tested against the behaviour of 9c0dee98, not against the two open MUST points of the spec:
1. Without the filter (window 0) late copies give wrong data at modulo 8 (the problem the filter is for).
2. With the filter (10 s) the same runs deliver the data unchanged.
3. Cost: what the filter drops that was no copy but a sending of the peer the link needed. After a lost frame the
   receiver drops the frames behind it (out of sequence) and asks again (REJ, or the sender's poll); the sender
   sends them again without P - with the same bytes as long as its N(R) did not move, so the filter takes them
   for copies (Testwache 22.12.: AX-DUPE1, expectedFailure, see TestCostOnLoss).
Calls MD<n>xxx only, addresses RFC 5737.
"""
import os
import random
import unittest

from ax25.ax25_l3.eax_config import eax_peers_clear
from tests.funk_sim import FunkSim

try:
    from ax25.ax25_ports.axip_dupe import AxipIDupeFilter, i_frame_poll
except ImportError:                     # before 9c0dee98
    AxipIDupeFilter = i_frame_poll = None
from ax25.ax25_l2.ax25dec_enc import AX25Frame

# 8bcffaef (PP AX25-58): remembered only what a link took (callback axip_i_taken on the frame), the link decides
NEW_API = AxipIDupeFilter is not None and hasattr(AxipIDupeFilter, 'remember')

LANG = bool(os.environ.get('POPT_FUNK_LANG'))
# AX-DUPE3 (Testwache 22.12., 8bcffaef): seeds of the long set where a late copy gets through (pinned test below)
DUPE3_SEEDS = (6, 7, 9, 12)
SEEDS = list(range(1, 13)) if LANG else [1, 2, 3, 4]
AXIP_KISS = dict(kiss_txd=1, kiss_tail=1, kiss_pers=255, kiss_slot=1)
ADDR = {'A': ('192.0.2.1', 10093), 'B': ('192.0.2.2', 10093)}


def _text(n, seed):
    out, i = bytearray(), 0
    while len(out) < n:
        out += b'%02d %05d the quick brown fox jumps over the lazy dog\r' % (seed, i)
        i += 1
    return bytes(out[:n])


class AxipSim(FunkSim):
    """ FunkSim with an IP path between A and B: copies of datagrams, the port filter in front of each link """

    def __init__(self, seed, window_s, dup_p=0.0, dup_delay=(0.1, 3.0), dup_i_only=True, **kw):
        super().__init__(seed=seed, fremd=None, peer='popt', kiss=AXIP_KISS, **kw)
        self.window_s = window_s
        self.dup_p, self.dup_delay, self.dup_i_only = dup_p, dup_delay, dup_i_only
        self.dup_rng = random.Random(seed * 31337 + 5)
        self.pending = []               # (due, station name, raw)
        self.filters = {n: AxipIDupeFilter() for n in ('A', 'B')} if AxipIDupeFilter else {}
        self.stats = dict(copies_made=0, copies_in=0, copies_dropped=0, orig_dropped=0, orig_needed_dropped=0)
        self.drops = []                 # (time, station, 'copy'|'orig', ns, V(R) of the link then)
        for name, st in (('A', self.a), ('B', self.b)):
            self.medium.sinks[name] = (lambda raw, _n=name, _st=st: self._ip_rx(_n, _st, raw, copy=False))

    def _ip_rx(self, name, st, raw, copy):
        if copy:
            self.stats['copies_in'] += 1
        elif self.dup_p and self.dup_rng.random() < self.dup_p and not (
                self.dup_i_only and (len(raw) < 15 or raw[14] & 0x01)):
            self.pending.append((self.clock.now + self.dup_rng.uniform(*self.dup_delay), name, raw))
            self.stats['copies_made'] += 1
        filt = self.filters.get(name)
        taken = None
        if filt is not None and self.window_s > 0:
            is_i, poll = i_frame_poll(raw)
            addr = ADDR['B' if name == 'A' else 'A']
            if NEW_API:                     # 8bcffaef (PP AX25-58): as ax25Port_AXIP._axip_i_copy
                frame = AX25Frame()
                frame.decode_ax25frame(raw)
                copy_found = filt.is_copy(addr, raw, is_i, poll, self.window_s, self.clock.now, frame=frame)
                if not copy_found and is_i and not poll:
                    taken = (lambda on_copy=None, _a=addr, _r=raw: filt.remember(_a, _r, self.window_s, self.clock.now,
                                                                                 on_copy))
            else:
                copy_found = filt.is_copy(addr, raw, is_i, poll, self.window_s, self.clock.now)
            if copy_found:
                ns = raw[14] >> 1 & 7 if len(raw) > 14 else -1
                vr = st.conn.vr if st.conn is not None else -1
                kind = 'copy' if copy else 'orig'
                self.stats['copies_dropped' if copy else 'orig_dropped'] += 1
                if not copy and st.conn is not None and st.conn.modulo == 8 and ns == vr:
                    self.stats['orig_needed_dropped'] += 1      # in sequence: the link would have taken it
                self.drops.append((round(self.clock.now, 2), name, kind, ns, vr))
                return
        conn = st.conn
        if taken is None or conn is None:
            st.rx(raw)
            return
        handle_rx = conn.handle_rx          # the port hangs the callback on the frame the link gets

        def with_callback(frame):
            frame.axip_i_taken = taken
            return handle_rx(frame)
        conn.handle_rx = with_callback
        try:
            st.rx(raw)
        finally:
            conn.__dict__.pop('handle_rx', None)

    def step(self):
        if self.pending:
            now = self.clock.now
            due = [p for p in self.pending if p[0] <= now]
            if due:
                self.pending = [p for p in self.pending if p[0] > now]
                for _t, name, raw in due:
                    self._ip_rx(name, self.a if name == 'A' else self.b, raw, copy=True)
        super().step()


def run(seed, window_s, dup_p=0.0, loss=0.0, n=20000, maxframe=7, mod128=False, max_s=1800.0, dup_i_only=True,
        sabm_copy_at=None, zeros=False):
    eax_peers_clear()
    with AxipSim(seed, window_s, dup_p=dup_p, rauschen=loss, baud=9600, maxframe=maxframe, paclen=128,
                 dup_i_only=dup_i_only) as s:
        if mod128:
            s.a.conn._port_cfg['parm_eax_mode'] = 'try'
            s.b.renew = True                # B takes the SABME (as the port, S1)
        assert s.connect(), 'no link'
        a, b = s.a.conn, s.b.conn
        if sabm_copy_at is not None:        # the late IP copy of A's SABM(E), sabm_copy_at s after it went out
            first = next(tx for tx in s.medium.log if tx.sender == 'A' and (tx.raw[14] & 0xEF) in (0x2F, 0x6F))
            s.pending.append((first.start + sabm_copy_at, 'B', first.raw))
        data = bytes(n) if zeros else _text(n, seed)
        t0 = s.clock.now
        a.send_data(data)
        s.run_until(lambda: len(b.rx_data) >= n or a.closed or b.closed, max_s)
        rx = bytes(b.rx_data)
        res = dict(s.stats, secs=round(s.clock.now - t0, 1), modulo=a.modulo, rx=len(rx),
                   same=rx[:n] == data and len(rx) == n, prefix=rx[:n] == data, closed=a.closed or b.closed)
        res['drops'] = s.drops[:6]
        res['repeating'] = sum(getattr(f, 'repeating', 0) for f in s.filters.values())
        return res


@unittest.skipIf(AxipIDupeFilter is None, 'needs 9c0dee98 (axip_dupe)')
class TestLateCopies(unittest.TestCase):
    """ copies of 20 % of the datagrams, 0.1-3 s late, no loss """

    def test_without_filter_modulo_8_gets_wrong_data(self):
        bad = [seed for seed in SEEDS if not run(seed, 0, dup_p=0.2)['same']]
        self.assertTrue(bad, 'the model shows no harm of late copies: the filter tests below prove nothing')

    def test_with_filter_data_unchanged(self):
        for seed in [x for x in SEEDS if not (NEW_API and x in DUPE3_SEEDS)]:
            with self.subTest(seed=seed):
                res = run(seed, 10, dup_p=0.2)
                self.assertTrue(res['same'], res)
                self.assertEqual(res['orig_dropped'], 0, res)

    def test_with_filter_modulo_128(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                res = run(seed, 10, dup_p=0.2, mod128=True)
                self.assertEqual(res['modulo'], 128)
                self.assertTrue(res['same'], res)


@unittest.skipUnless(NEW_API, 'needs 8bcffaef (PP AX25-58)')
class TestLossAndCopies(unittest.TestCase):
    """ the real case: 5 % loss and copies of 20 % of the I frames, 0.1-3 s late """

    def test_with_filter_data_unchanged_and_no_slower(self):
        for seed in [x for x in SEEDS if x not in DUPE3_SEEDS]:
            with self.subTest(seed=seed):
                res = run(seed, 10, dup_p=0.2, loss=0.05)
                self.assertTrue(res['same'], res)
                self.assertEqual(res['orig_dropped'], 0, res)
                self.assertLessEqual(res['secs'], run(seed, 0, loss=0.05)['secs'] * 1.25 + 5, res)

    def test_without_filter_wrong_data(self):
        self.assertTrue([seed for seed in SEEDS if not run(seed, 0, dup_p=0.2, loss=0.05)['same']])

    @unittest.expectedFailure       # AX-DUPE3 (Testwache 22.12.)
    def test_a_passed_repeat_does_not_use_up_the_entry(self):
        """ AX-DUPE3: is_copy takes the entry out on every match, also when the link lets the frame pass (N(S) not
            V(R): a repeat after REJ of a frame it took already, or an early copy). The late IP copy of the same
            frame then finds no entry after the wrap of N(S) and is taken as new data. Long set: seeds 6, 7, 9
            (copies only) and 6, 12 (with loss) deliver wrong data. Counter-check: a filter that keeps the entry
            when the link lets the match pass - all green. """
        for seed in (6, 7, 9):
            with self.subTest(seed=seed, loss=0.0):
                self.assertTrue(run(seed, 10, dup_p=0.2)['same'])
        for seed in (6, 12):
            with self.subTest(seed=seed, loss=0.05):
                self.assertTrue(run(seed, 10, dup_p=0.2, loss=0.05)['same'])


@unittest.skipUnless(NEW_API, 'needs 8bcffaef (PP AX25-58)')
class TestSameContent(unittest.TestCase):
    """ a one-way flow of zero blocks at modulo 8: every 8th frame has the bytes of one the link took (same N(S),
        N(R) 0, same info) - real new data the filter must not hold up (spec rules 3a-3c: one copy per entry, REJ,
        off for a peer that repeats its content) """

    def test_zero_blocks_arrive_not_slower(self):
        for seed in SEEDS:
            for loss in (0.0, 0.05):
                with self.subTest(seed=seed, loss=loss):
                    off, on = run(seed, 0, loss=loss, zeros=True), run(seed, 10, loss=loss, zeros=True)
                    self.assertTrue(on['same'], on)
                    # rule 3b/3c cost one REJ round per wrong drop: long set with 5 % loss 1.4-1.75 x (seeds 9, 10,
                    # 12: 4-5 drops cost 17-32 s), else the same time
                    self.assertLessEqual(on['secs'], off['secs'] * 2.0 + 5, (off, on))

    def test_zero_blocks_with_copies_nothing_lost(self):
        """ known limit (rule 3c): for a peer that repeats its content the filter is off for a window, a late copy
            then passes as one more frame (seed 1: 96 octets too many; without the filter seed 2 the same). Here:
            nothing lost, nothing wrong but zeros, the link stays """
        for seed in SEEDS:
            with self.subTest(seed=seed):
                res = run(seed, 10, loss=0.05, dup_p=0.2, zeros=True)
                self.assertTrue(res['prefix'] and not res['closed'], res)
                self.assertGreater(res['repeating'], 0, res)


@unittest.skipIf(AxipIDupeFilter is None, 'needs 9c0dee98 (axip_dupe)')
class TestLateUFrameCopy(unittest.TestCase):
    """ AX-DUPE2 (Testwache 22.12.): the copies above are of I frames only. A late copy of the SABM that started
        the link (rule 2: U frames are never filtered) reaches B while data flows: B resets the link (AX.25: SABM
        in the connected state), A goes on - the data at B is wrong (seed 6 of the long set: octets of 9 lines
        earlier again). Decision of DEV-AX25: e.g. a SABM(E) equal to the one that made the running link, within
        the window. """

    @unittest.expectedFailure       # AX-DUPE2
    def test_late_sabm_copy_keeps_the_data(self):
        for seed in SEEDS[:2]:
            for mod128 in (False, True):
                with self.subTest(seed=seed, mod128=mod128):
                    res = run(seed, 10, sabm_copy_at=3.0, mod128=mod128)
                    self.assertTrue(res['same'], res)


@unittest.skipIf(AxipIDupeFilter is None, 'needs 9c0dee98 (axip_dupe)')
class TestCostOnLoss(unittest.TestCase):
    """ 5 % loss per datagram, no copies: the filter has nothing to do and must cost nothing.
        AX-DUPE1 (Testwache 22.12., 9c0dee98; fixed in 8bcffaef, PP AX25-58: only frames a link took are
        remembered, the link decides): at modulo 8 (factory: SABM) the filter drops 31-50 sendings per run
        that were no copies, 15-17 of them in sequence; 20000 octets take 113-141 s instead of 40-59 s. A frame
        lost on the way: the receiver drops the frames behind it (out of sequence), the sender sends them again
        after REJ or its poll, without P and with the same bytes (its N(R) did not move) - 'copies' for the filter.
        The spec's cost paragraph only has the lost acknowledgement. Modulo 128 (SREJ) does not suffer. """

    def test_no_needed_frame_dropped(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                res = run(seed, 10, loss=0.05)
                self.assertTrue(res['same'], res)
                self.assertEqual(res['orig_needed_dropped'], 0, res)
                if NEW_API:
                    self.assertEqual(res['orig_dropped'], 0, res)

    def test_not_slower_than_without(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                off, on = run(seed, 0, loss=0.05), run(seed, 10, loss=0.05)
                self.assertLessEqual(on['secs'], off['secs'] * 1.25 + 5, (off, on))

    def test_modulo_128_not_slower_than_without(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                off, on = run(seed, 0, loss=0.05, mod128=True), run(seed, 10, loss=0.05, mod128=True)
                self.assertEqual(on['modulo'], 128)
                self.assertTrue(on['same'], on)
                self.assertLessEqual(on['secs'], off['secs'] * 1.25 + 5, (off, on))


if __name__ == '__main__':
    unittest.main()
