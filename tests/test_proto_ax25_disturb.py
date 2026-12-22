"""Protocol tests: the AX.25 link layer under a disturbed channel ("Herz und Nieren", R41 order of DEV-Koordination).

Two real AX25Conn objects (tests/test_ax25_l2_two_station_sim) talk over a channel that loses, delays, duplicates,
reorders and (radio) collides frames. The port parameters are those of the connection: port type (AXIP/radio),
baud, PACLEN, MaxFrame, N2. Background: the anonymised live capture of 22.12. (AGENTS/testdaten/
fbb_fwd_live_anon_2212.json) shows over AXIP an I frame repeated after 0.4 s without a poll, a DISC storm every 0.4 s
that the peer answers with more I frames, and REJ on duplicates.

Target values (DEV-Koordination 22.12.):
- no repetition of an I frame before the T1 lower bound (3 x IRTT; AXIP IRTT >= 500 ms), unless the peer asked for
  it (REJ, or an answer with F to our poll);
- a T1 expiry first polls (RR/RNR/I with P), nothing is repeated without a poll or a REJ;
- a DISC is answered at once with UA (or DM), also while I frames are open, and no I frame of ours follows;
- N2 is not used up in seconds: the link gives up at the earliest after N2 x T1 lower bound;
- the data arrives complete, in order and once (duplicates and reordering must not show in the data).
Calls MD<n>xxx. Seeded (tests/proto_helpers.SEED); POPT_FUZZ_CASES scales the number of random runs.
"""
import collections
import unittest
from unittest import mock

from tests.proto_helpers import rng, FUZZ_CASES
from tests.test_ax25_l2_two_station_sim import Sim, SimConn, Channel, _data, TICK
from ax25.ax25_l2.ax25dec_enc import AX25Frame

MOD = 8


def _conf(raw):
    f = AX25Frame()
    f.decode_ax25frame(raw)
    return f.get_frame_conf()


class DisturbChannel(Channel):
    """ loss / delay (ticks, random in [lo, hi] -> reordering) / duplicates / collisions (radio: two senders in
        the same tick lose both frames). Logs what was sent (log, like Channel) and what was delivered (dlog). """

    def __init__(self, r, loss=0.0, dup=0.0, delay=(2, 2), collide=False, drop=None):
        super().__init__(drop)
        self.r = r
        self.loss, self.dup, self.delay, self.collide = loss, dup, delay, collide
        self.dlog = []          # (tick, dst, conf)
        self.slog = []          # (tick, src, conf, dropped)
        self._tick_src = {}     # tick -> {src: [queue items]}

    def send(self, tick, src, dst, frame):
        raw = bytes(frame.data_bytes)
        conf = _conf(raw)
        n = self.count.get(src, 0)
        self.count[src] = n + 1
        dropped = bool(self.drop(src, conf, n)) or self.r.random() < self.loss
        if self.collide:
            seen = self._tick_src.setdefault(tick, {})
            other = [s for s in seen if s != src]
            if other:
                dropped = True
                for s in other:         # the frames of the other sender in this tick are lost too
                    for item in seen[s]:
                        if item in self.queue:
                            self.queue.remove(item)
            seen.setdefault(src, [])
        self.log.append((tick, src, conf['ctl_mon_str'], dropped))
        self.slog.append((tick, src, conf, dropped))
        if dropped or dst is None:
            return
        for _ in range(2 if self.r.random() < self.dup else 1):
            item = (tick + self.r.randint(*self.delay), dst, raw)
            self.queue.append(item)
            if self.collide:
                self._tick_src[tick][src].append(item)

    def due(self, tick):
        now = super().due(tick)
        for _t, dst, raw in now:
            self.dlog.append((tick, dst, _conf(raw)))
        if self.collide:
            self._tick_src.pop(tick - 50, None)
        return now


def _sim(chan, axip=True, **kw):
    """ Sim with port type AXIP or radio; the channel replaced """
    orig = SimConn.__init__

    def init(self, *a, **k):
        orig(self, *a, **k)
        self.own_port.port_typ = 'AXIP' if axip else 'KISS'
        self.calc_irtt()
    patch = mock.patch.object(SimConn, '__init__', init)
    patch.start()
    sim = Sim(**kw)
    sim.chan = chan
    sim._unpatch = patch
    return sim


class _Run:
    """ one connection: connect, data both ways, disconnect; afterwards the checks """

    def __init__(self, chan, axip=True, nbytes=1500, max_ticks=60000, **kw):
        self.chan = chan
        self.sim = sim = _sim(chan, axip=axip, **kw)
        try:
            with sim:
                self.up = sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                        and sim.b.l3_state_id == 5, max_ticks=6000)
                self.t1min = {s: c.IRTT * 3 / 1000 for s, c in (('A', sim.a), ('B', sim.b)) if c is not None}
                self.da, self.db = _data(nbytes, 1), _data(nbytes, 2)
                if self.up:
                    sim.a.tx_raw += self.da
                    sim.b.tx_raw += self.db
                    self.done = sim.run_until(lambda: len(sim.b.rx_data) >= nbytes and len(sim.a.rx_data) >= nbytes
                                              or sim.a.closed or sim.b.closed, max_ticks=max_ticks)
        finally:
            sim._unpatch.stop()

    # -- checks, each returns a list of findings (empty = good)
    def data(self):
        a, b = self.sim.a, self.sim.b
        res = []
        if bytes(b.rx_data) != self.da[:len(b.rx_data)] or bytes(a.rx_data) != self.db[:len(a.rx_data)]:
            res.append('data wrong (duplicate / order / loss)')
        if len(b.rx_data) > len(self.da) or len(a.rx_data) > len(self.db):
            res.append('more data than sent')
        return res

    def repeats(self):
        """ every repetition of an I frame: not before T1 lower bound without REJ / F answer; a T1 repetition polls """
        res = []
        for x, y in (('A', 'B'), ('B', 'A')):
            last, trig, polled = {}, {}, {}
            t1min = self.t1min.get(x, 0)
            # in one tick the deliveries are handled before the station sends (Sim.step)
            events = [(t, 1, 's', c, d) for t, s, c, d in self.chan.slog if s == x] + \
                     [(t, 0, 'd', c, False) for t, dst, c in self.chan.dlog if dst == x]
            for t, _o, kind, c, _dr in sorted(events, key=lambda e: (e[0], e[1])):
                typ = c['ctl_flag']
                if kind == 'd':
                    if typ in ('SABM', 'UA', 'DM', 'DISC'):
                        last.clear()
                    if typ == 'REJ' or (c['ctl_pf'] and not c['ctl_cmd'] and typ in ('RR', 'RNR', 'REJ', 'I')):
                        for ns in last:
                            trig[ns] = trig.get(ns, 0) + 1          # each REJ / F answer allows one repeat
                    continue
                if typ in ('SABM', 'DISC'):
                    last.clear()
                if c['ctl_pf'] and c['ctl_cmd'] and typ in ('RR', 'RNR', 'I'):
                    for ns in last:
                        polled[ns] = True
                if typ != 'I':
                    continue
                ns = (c['ctl_ns'], bytes(c['payload'] or b''))      # N(S) wraps: same N(S) + same data = repeat
                if ns in last:
                    dt = (t - last[ns]) * TICK
                    if not trig.get(ns):
                        if dt < t1min * 0.95:
                            res.append(f'{x}: I ns={ns[0]} repeated after {dt:.1f} s < T1 lower bound {t1min:.1f} s')
                        if not polled.get(ns) and not c['ctl_pf']:
                            res.append(f'{x}: I ns={ns[0]} repeated after {dt:.1f} s without poll or REJ')
                last[ns] = t
                trig[ns] = max(0, trig.get(ns, 0) - 1)
                polled[ns] = False
        return res

    def disc(self):
        """ a delivered DISC: UA/DM within T2 + 1 s, no own I frame after it """
        res = []
        for t, dst, c in self.chan.dlog:
            if c['ctl_flag'] != 'DISC':
                continue
            conn = self.sim.a if dst == 'A' else self.sim.b
            sent = [(ts, cs) for ts, s, cs, _d in self.chan.slog if s == dst and ts >= t]
            ans = [ts for ts, cs in sent if cs['ctl_flag'] in ('UA', 'DM')]
            limit = conn._parm_T2 + 1.0
            if not ans or (ans[0] - t) * TICK > limit:
                res.append(f'{dst}: DISC not answered within {limit:.1f} s')
            if any(cs['ctl_flag'] == 'I' for _ts, cs in sent):
                res.append(f'{dst}: I frame sent after a DISC')
            break
        return res

    def disc_storm(self):
        """ own DISC repetitions: not faster than T1 lower bound """
        res = []
        for x in ('A', 'B'):
            ts = [t for t, s, c, _d in self.chan.slog if s == x and c['ctl_flag'] == 'DISC']
            for a, b in zip(ts, ts[1:]):
                if (b - a) * TICK < self.t1min.get(x, 0) * 0.95:
                    res.append(f'{x}: DISC repeated after {(b - a) * TICK:.1f} s')
        return res


PORTS = (
    dict(axip=True, baud=1200),
    dict(axip=True, baud=9600),
    dict(axip=True, baud=115200),
    dict(axip=False, baud=1200),
    dict(axip=False, baud=9600),
)


def _desc(p, kw):
    return f"{'AXIP' if p['axip'] else 'radio'} {p['baud']} Bd {kw}"


class TestCleanChannelPerParameters(unittest.TestCase):
    """ no disturbance: all targets hold for every port type, baud, PACLEN, MaxFrame """

    def test_matrix(self):
        r = rng('ax25-clean')
        for p in PORTS:
            for paclen in (64, 128, 256):
                for maxframe in (1, 3, 7):
                    kw = dict(paclen=paclen, maxframe=maxframe)
                    run = _Run(DisturbChannel(r), axip=p['axip'], baud=p['baud'], **kw)
                    with self.subTest(_desc(p, kw)):
                        self.assertTrue(run.up)
                        self.assertTrue(run.done)
                        self.assertEqual(run.data() + run.repeats(), [])


class TestDisturbedChannel(unittest.TestCase):

    def _many(self, name, chan_kw, ports=PORTS, cases=None, extra=()):
        r = rng(name)
        found = {}
        for i in range(cases or max(4, FUZZ_CASES // 30)):
            p = ports[i % len(ports)]
            kw = dict(paclen=r.choice((64, 128, 256)), maxframe=r.choice((1, 3, 7)), n2=r.choice((10, 20)))
            run = _Run(DisturbChannel(r, **chan_kw(r)), axip=p['axip'], baud=p['baud'], nbytes=800, **kw)
            res = run.data() + run.repeats() + [f for ex in extra for f in getattr(run, ex)()]
            if run.up and not run.done and not (run.sim.a.closed or run.sim.b.closed):
                res.append('transfer did not finish')
            for f in res:
                found.setdefault(f.split(' after ')[0].split(' within ')[0], (_desc(p, kw), f))
        return found
    def test_loss(self):
        found = self._many('ax25-loss', lambda r: dict(loss=r.choice((0.05, 0.15, 0.3))))
        self.assertEqual(found, {})
    def test_delay_and_reorder(self):
        found = self._many('ax25-delay', lambda r: dict(delay=(1, r.choice((5, 15, 30)))))
        self.assertEqual(found, {})

    def test_duplicates(self):
        found = self._many('ax25-dup', lambda r: dict(dup=r.choice((0.1, 0.3))))
        self.assertEqual(found, {})
    def test_everything_at_once(self):
        # the cases 2 and 72 (known limits of modulo 8, PLAN-PROTOKOLL>TESTWACHE-3) are green on r42 d20aee7e
        # (DEV-AX25, I poll taken back fff7342f): no exception any more. In the big fuzz (POPT_FUZZ_CASES=20000) a
        # late duplicate SABM in the data phase (legitimate reset by 2.2, data twice to the application) is still
        # the known limit; AX-D4 (two REJ before sending) is pinned in TestTwoRejBeforeSending
        found = self._many('ax25-all', lambda r: dict(loss=0.1, dup=0.15, delay=(1, 12)))
        self.assertEqual(found, {})

    def test_radio_collisions(self):
        found = self._many('ax25-coll', lambda r: dict(collide=True, delay=(2, 4)),
                           ports=[p for p in PORTS if not p['axip']])
        self.assertEqual(found, {})


class _DupRejChannel(DisturbChannel):
    """ A's first I frame with N(S) 1 is lost; every REJ arrives twice, the copy one tick later while the station
        still waits to send (a duplicate of the channel, as in the fuzz cases ax25-all 190, 390, 606 on r42
        d20aee7e) """

    def __init__(self, r):
        super().__init__(r, drop=self._drop)
        self._lost = False

    def _drop(self, src, conf, n):
        if src == 'A' and conf['ctl_flag'] == 'I' and conf['ctl_ns'] == 1 and not self._lost:
            self._lost = True
            return True
        return False

    def send(self, tick, src, dst, frame):
        before = len(self.queue)
        super().send(tick, src, dst, frame)
        if _conf(bytes(frame.data_bytes))['ctl_flag'] == 'REJ' and len(self.queue) > before:
            t, dst_, raw = self.queue.pop()
            # late, together with the peer's I frames (the station waits T2 to answer them), the copy a tick later
            self.queue += [(t + 2, dst_, raw), (t + 3, dst_, raw)]


class TestTwoRejBeforeSending(unittest.TestCase):
    """ AX-D4 (TESTWACHE 22.12., fuzz ax25-all on r42 d20aee7e, cases 190/390/606): two REJ reach the station
        before it sends (a duplicate, or REJ N(R)=0 and REJ N(R)=1 one after the other). Each one sets the open
        I frames up again (go back N): the frames go out twice in one burst, the second copies are repetitions
        without poll or REJ. One go back per burst is enough; the second REJ asks for frames already queued """

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D4)
    def test_open_frames_once_per_burst(self):
        for p in PORTS:
            with self.subTest(_desc(p, dict(paclen=64, maxframe=7))):
                run = _Run(_DupRejChannel(rng('ax25-d4')), axip=p['axip'], baud=p['baud'], nbytes=800,
                           paclen=64, maxframe=7)
                self.assertTrue(run.up and run.done)
                self.assertEqual(run.data(), [])
                same_burst = collections.Counter((t, src, c['ctl_ns'], bytes(c['payload'] or b''))
                                                 for t, src, c, _d in run.chan.slog if c['ctl_flag'] == 'I')
                self.assertEqual(sorted(k[:3] for k, n in same_burst.items() if n > 1), [])


class TestN2NotInSeconds(unittest.TestCase):
    """ the peer vanishes during a transfer: the link gives up at the earliest after N2 x T1 lower bound """

    def test_peer_vanishes(self):
        for p in PORTS:
            for n2 in (3, 10, 20):
                gone = {'on': False}
                chan = DisturbChannel(rng('ax25-n2'), drop=lambda src, conf, n: gone['on'])
                sim = _sim(chan, axip=p['axip'], baud=p['baud'], n2=n2)
                try:
                    with sim:
                        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                                      and sim.b.l3_state_id == 5))
                        sim.a.tx_raw += _data(2000)
                        sim.run_until(lambda: len(sim.b.rx_data) >= 200)
                        gone['on'] = True
                        t0 = sim.tick
                        t1min = sim.a.IRTT * 3 / 1000
                        ended = sim.run_until(lambda: 'n2_fail' in sim.a.events or sim.a.closed, max_ticks=t0 + 200000)
                        dt = (sim.tick - t0) * TICK
                finally:
                    sim._unpatch.stop()
                with self.subTest(_desc(p, dict(n2=n2))):
                    self.assertTrue(ended)
                    self.assertGreaterEqual(dt, n2 * t1min * 0.95, f'gave up after {dt:.1f} s')


class TestDiscWithOpenFrames(unittest.TestCase):
    """ B sends DISC while A has I frames open (B's acks lost): A answers UA at once, no I frame after it """

    def test_disc_answered(self):
        for p in PORTS:
            lost = {'on': False}
            chan = DisturbChannel(rng('ax25-disc'), drop=lambda src, conf, n: lost['on'] and src == 'B'
                                  and conf['ctl_flag'] != 'DISC')
            sim = _sim(chan, axip=p['axip'], baud=p['baud'], maxframe=7)
            try:
                with sim:
                    self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                                  and sim.b.l3_state_id == 5))
                    sim.a.tx_raw += _data(3000)
                    sim.run_until(lambda: len(sim.b.rx_data) >= 300)
                    lost['on'] = True
                    sim.run_until(lambda: len(sim.a.tx_buf_unACK) >= 3, max_ticks=sim.tick + 2000)
                    open_frames = len(sim.a.tx_buf_unACK)
                    mark = len(chan.dlog)
                    sim.b.send_DISC_ctlBuf()
                    sim.run_until(lambda: sim.a.closed, max_ticks=sim.tick + 3000)
                    for _ in range(300):
                        sim.step()
            finally:
                sim._unpatch.stop()
            run = _Run.__new__(_Run)
            run.sim, run.chan, run.t1min = sim, chan, {'A': sim.a.IRTT * 3 / 1000}
            chan.dlog = chan.dlog[mark:]
            with self.subTest(_desc(p, dict(open=open_frames))):
                self.assertGreater(open_frames, 0)
                self.assertEqual(run.disc(), [])


class TestDuplicateGivesNoReject(unittest.TestCase):
    """ a duplicate of an I frame already taken (N(S) = V(R) - 1) must not lead to a resend of frames that arrived:
        REJ with N(R) = V(R) is harmless, but nothing that was received may come twice into the data """
    def test_duplicate_each_frame(self):
        for p in PORTS:
            chan = DisturbChannel(rng('ax25-dup1'), dup=1.0, delay=(2, 6))
            run = _Run(chan, axip=p['axip'], baud=p['baud'], nbytes=1000)
            rej = sum(1 for _t, s, c, _d in chan.slog if c['ctl_flag'] == 'REJ')
            iframes = sum(1 for _t, s, c, _d in chan.slog if c['ctl_flag'] == 'I')
            with self.subTest(_desc(p, dict(rej=rej, i=iframes))):
                self.assertTrue(run.done)
                self.assertEqual(run.data(), [])
                # every frame doubled: the number of I frames on air must not explode (at most 2 x the minimum)
                self.assertLessEqual(iframes, 2 * (2000 // 128 + 2) + 4, f'{iframes} I frames, {rej} REJ')


def _up(sim):
    return sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5 and sim.b.l3_state_id == 5)


class TestFindings(unittest.TestCase):
    """ the findings of the disturbed runs, each on its own and deterministic """

    def _ports(self):
        return [p for p in PORTS if p['baud'] != 9600]
    def test_partial_ack_gives_no_early_repeat(self):
        """ A sends I0..I2, I1 and I2 get lost; B acknowledges I0 (RR1). I1/I2 may come again only after T1
            (live capture: I repeated after 0.4 s over AXIP) """
        for p in self._ports():
            chan = DisturbChannel(rng('ax25-d2'), drop=lambda src, conf, n: src == 'A' and conf['ctl_flag'] == 'I'
                                  and conf['ctl_ns'] in (1, 2) and not drop_done.add((conf['ctl_ns'], n)) and
                                  len([x for x in drop_done if x[0] == conf['ctl_ns']]) == 1)
            drop_done = set()
            sim = _sim(chan, axip=p['axip'], baud=p['baud'], maxframe=3)
            try:
                with sim:
                    self.assertTrue(_up(sim))
                    sim.a.tx_raw += _data(3 * 128)
                    sim.run_until(lambda: len(sim.b.rx_data) >= 3 * 128, max_ticks=sim.tick + 3000)
            finally:
                sim._unpatch.stop()
            run = _Run.__new__(_Run)
            run.sim, run.chan, run.t1min = sim, chan, {'A': sim.a.IRTT * 3 / 1000, 'B': sim.b.IRTT * 3 / 1000}
            with self.subTest(_desc(p, {})):
                self.assertEqual([f for f in run.repeats() if '<' in f], [])
    def test_t1_expiry_polls_first(self):
        """ B's acks get lost for a while: on T1 A first polls (RR/I with P), it does not just repeat """
        for p in self._ports():
            lost = {'on': False}
            chan = DisturbChannel(rng('ax25-d1'), drop=lambda src, conf, n: lost['on'] and src == 'B')
            sim = _sim(chan, axip=p['axip'], baud=p['baud'], maxframe=3)
            try:
                with sim:
                    self.assertTrue(_up(sim))
                    sim.a.tx_raw += _data(1000)
                    sim.run_until(lambda: len(sim.b.rx_data) >= 128)
                    lost['on'] = True
                    end = sim.tick + int(sim.a.IRTT * 3 / 1000 / TICK * 3)
                    sim.run_until(lambda: sim.tick >= end)
                    lost['on'] = False
                    sim.run_until(lambda: len(sim.b.rx_data) >= 1000, max_ticks=sim.tick + 20000)
            finally:
                sim._unpatch.stop()
            run = _Run.__new__(_Run)
            run.sim, run.chan, run.t1min = sim, chan, {'A': sim.a.IRTT * 3 / 1000, 'B': sim.b.IRTT * 3 / 1000}
            with self.subTest(_desc(p, {})):
                self.assertEqual([f for f in run.repeats() if f.startswith('A') and 'without poll' in f], [])
    def test_late_ua_keeps_link_and_data(self):    # clears the send buffer
        """ a late copy of the UA (AXIP duplicate) arrives while A is in REJ state (S6): A stays connected, sends no
            SABM and its user data still arrives (before: SABM, S2, the UA copy -> _accept -> tx buffer deleted) """
        for p in self._ports():
            chan = DisturbChannel(rng('ax25-d3'), drop=lambda src, conf, n: src == 'B' and conf['ctl_flag'] == 'I'
                                  and conf['ctl_ns'] == 0 and n < 4)
            sim = _sim(chan, axip=p['axip'], baud=p['baud'], maxframe=3)
            try:
                with sim:
                    self.assertTrue(_up(sim))
                    sim.b.tx_raw += _data(300, 2)
                    self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 6, max_ticks=sim.tick + 500))
                    mark = len(chan.slog)
                    sim.a.tx_raw += _data(600, 1)
                    sim.b.send_UA()                     # the late copy of the UA
                    sim.run_until(lambda: len(sim.b.rx_data) >= 600 and len(sim.a.rx_data) >= 300,
                                  max_ticks=sim.tick + 5000)
            finally:
                sim._unpatch.stop()
            with self.subTest(_desc(p, {})):
                self.assertNotIn('SABM', [c['ctl_flag'] for _t, s, c, _d in chan.slog[mark:] if s == 'A'])
                self.assertEqual(bytes(sim.b.rx_data), _data(600, 1))

    def test_disc_repetition_not_faster_than_t1(self):
        """ A disconnects, B's answers get lost: A's DISC repetitions keep T1 (live capture: DISC every 0.4 s) """
        for p in self._ports():
            chan = DisturbChannel(rng('ax25-disc2'), drop=lambda src, conf, n: src == 'B' and conf['ctl_flag'] == 'UA'
                                  and n > 0)
            sim = _sim(chan, axip=p['axip'], baud=p['baud'], n2=5)
            try:
                with sim:
                    self.assertTrue(_up(sim))
                    sim.a.conn_disco()
                    sim.run_until(lambda: sim.a.closed, max_ticks=sim.tick + 20000)
            finally:
                sim._unpatch.stop()
            run = _Run.__new__(_Run)
            run.sim, run.chan, run.t1min = sim, chan, {'A': sim.a.IRTT * 3 / 1000}
            discs = sum(1 for _t, s, c, _d in chan.slog if s == 'A' and c['ctl_flag'] == 'DISC')
            with self.subTest(_desc(p, dict(discs=discs))):
                self.assertTrue(sim.a.closed)
                self.assertEqual(run.disc_storm(), [])


if __name__ == '__main__':
    unittest.main()
