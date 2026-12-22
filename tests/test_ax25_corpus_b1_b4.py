"""
KOORDINATION, live AXIP corpus of a TNN node (1 h, 17589 frames, anonymized; the corpus itself is not in the repo).
Findings B1-B4, layer 2. Fixture extracts (anonymized a second time, info scrubbed) in tests/data/axip_replay/:
b3_frmr_link.txt and b2_xid_flood.txt; the decode of every case file is in test_ax25_axip_replay.
- B1 SABM to a dead neighbour: TNN called one 93 times in 64 min (3 SABM within 1.3 s, every 2 min). PoPT's L2:
  one attempt ends after N2 SABMs with T1 growing; the repeat of the attempt is the link manager's (DEV-NetRom).
- B2 XID without end from a peer (TNN does not answer): PoPT answers each XID command before the link (since B5,
  test_ax25_corpus_3h) and on a modulo-128 link once (no more), ignores it on a modulo-8 link, builds nothing up.
- B3 the FRMR link: the peer counted a repeated I frame twice and acknowledged a frame TNN never sent (N(R)=3,
  V(S)=2), TNN sent FRMR 79 14 08, the peer reset. PoPT on both sides of that link.
- B4 REJ recovery with the loss pattern of five real links (which first transmissions the peers asked for again).
Calls are made up (MD<n>xxx).
"""
import logging
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from axip_replay import decode_and_classify, load_cases
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3 import ax25Connection, ax25_L3_StateTab, ax25RTT
from ax25.ax25_l3.ax25Connection import NR_ERROR_HOLD_S, NR_ERROR_IN_ROW, NR_ERROR_RESETS_MAX
from ax25.ax25_l3.eax_config import eax_peers_clear
from test_ax25_l2_two_station_sim import Clock, Sim, SimConn, TICK, _data

CASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'axip_replay')


def _replay_frames(name):
    """ [(t, decoded frame)] of a case file; t from the comment 't+<s>' """
    out = []
    for raw, _expect, comment in load_cases(os.path.join(CASE_DIR, name)):
        out.append((float(re.search(r't\+([\d.]+)', comment).group(1)), decode_and_classify(raw).frame))
    return out


class _Replay:
    """ One PoPT connection (SimConn: the real state machine) fed with the frames of one side of a recorded link
        at their times; what PoPT sends is recorded (t, flag, nr, pf, cmd). Virtual clock, no threads. """

    def __init__(self):
        self.clock = Clock()
        self.t0 = self.clock.now
        self.conn = None
        self.out = []
        self.port_cfg = {}          # port keys for each connection the replay makes
        self._patches = [mock.patch.object(m, 'time', SimpleNamespace(time=self.clock.time))
                         for m in (ax25Connection, ax25_L3_StateTab, ax25RTT)]

    def __enter__(self):
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()
        return False

    def now(self):
        return round(self.clock.now - self.t0, 2)

    def _flush(self):
        conn = self.conn
        if conn is None or conn.closed or self.clock.now < conn.t2:
            return
        frames = list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)
        conn.tx_buf_ctl, conn.tx_buf_2send = [], []
        conn.REJ_is_set = False
        for frame in frames:
            frame.encode_ax25frame()
            back = AX25Frame()
            back.decode_ax25frame(bytes(frame.data_bytes))
            c = back.ctl_byte
            self.out.append((self.now(), c.flag, c.nr, bool(c.pf), bool(c.cmd)))

    def advance(self, t):
        while self.clock.now < self.t0 + t:
            if self.conn is not None and not self.conn.closed:
                self.conn.exec_cron()
                self._flush()
            self.clock.now += 0.05

    def feed(self, t, frame, me, peer):
        self.advance(t)
        if self.conn is None:
            self.conn = SimConn(me, peer, incoming=True)      # like AX25Conn(rx=True) of the port
            self.conn._port_cfg.update(self.port_cfg)
            self.conn.set_T1()
            self.conn.set_T3()
        self.conn.handle_rx(frame)
        self._flush()
        return self.now()

    def sent_at(self, t):
        return [o for o in self.out if abs(o[0] - t) < 0.01]


class TestB1DeadNeighbour(unittest.TestCase):
    def test_one_attempt_is_bounded(self):
        """ the AXIP default N2 20: 20 SABM, T1 never shorter than before, then DISC and the link is gone. TNN in
        the corpus: 3 SABM within 1.3 s, again every 2 min, for the whole hour """
        with Sim(with_b=False, n2=20, baud=115200) as sim:
            sim.a._parm_T1_jitter = 0.0     # the growth of T1 exactly (R42 random part: tests/test_ax25_ht1.py)
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=100000))
            t = [tick * TICK for tick, src, mon, _d in sim.chan.log if src == 'A' and mon.startswith('SABM')]
            self.assertEqual(len(t), 20)
            gaps = [b - a for a, b in zip(t, t[1:])]
            self.assertGreaterEqual(min(gaps), 3.0)
            self.assertEqual(gaps, sorted(gaps))                # T1 grows, never shrinks
            self.assertGreater(t[-1] - t[0], 240)              # one attempt takes minutes, not seconds
            self.assertEqual(sim.chan.mon('A')[-1], 'DISC+')
            self.assertEqual(sim.a.l2_end_reason, 'failed')


class TestB1RoutingLinkSabmLimit(unittest.TestCase):
    """ B1 (c), KOORDINATION: a routing link we call sends at most engine.link_max_sabm(conn) SABM per try
        (DEV-NetRom: 5 by default; 0 = the port's N2), then DISC and 'failed' as on N2 """

    def _sabm(self, engine, l3_link=True):
        sim = Sim(with_b=False, n2=20, baud=115200)
        sim.a._popt_handler = SimpleNamespace(get_routing_engine=lambda: engine)
        if l3_link:
            sim.a.set_l3_link(engine if engine is not None else object())    # right after the connect (DEV-NetRom)
        with sim:
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=100000))
            self.assertEqual(sim.chan.mon('A')[-1], 'DISC+')
            self.assertEqual(sim.a.l2_end_reason, 'failed')
            return sum(1 for m in sim.chan.mon('A') if m.startswith('SABM'))

    def test_routing_link_limited(self):
        for most, sabm in ((5, 5), (1, 1), (20, 20), (30, 20), (0, 20)):
            with self.subTest(most=most):
                self.assertEqual(self._sabm(SimpleNamespace(link_max_sabm=lambda conn, m=most: m)), sabm)

    def test_people_and_engines_without_it_keep_n2(self):
        five = SimpleNamespace(link_max_sabm=lambda conn: 5)
        self.assertEqual(self._sabm(five, l3_link=False), 20)            # no routing link
        self.assertEqual(self._sabm(None), 20)                           # no engine
        self.assertEqual(self._sabm(SimpleNamespace()), 20)              # engine without link_max_sabm

    def test_port_n2_once_the_link_is_up(self):
        with Sim(n2=20, baud=115200) as sim:
            sim.a._popt_handler = SimpleNamespace(
                get_routing_engine=lambda: SimpleNamespace(link_max_sabm=lambda conn: 5))
            sim.a.set_l3_link(object())
            self.assertEqual(sim.a.parm_N2, 5)
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            self.assertEqual(sim.a.parm_N2, 20)

    def test_engine_error_keeps_n2(self):
        def boom(conn):
            raise RuntimeError('test')
        self.assertEqual(self._sabm(SimpleNamespace(link_max_sabm=boom)), 20)


class TestB2XidFlood(unittest.TestCase):
    """ the XID of the corpus (MD3XID > MD1TNN, P = 1, 12 of 224) """

    def setUp(self):
        self.frames = _replay_frames('b2_xid_flood.txt')
        self.assertEqual({f.ctl_byte.flag for _t, f in self.frames}, {'XID'})
        eax_peers_clear()                                       # XID answer times are per process
        self.addCleanup(eax_peers_clear)

    def test_before_the_link_answered(self):
        """ no link: the port's new link object (S1) answers an XID (B5, AX.25 2.2; before R40 it sent nothing),
            at most once per parm_eax_xid_answer_s (60 s, SOLL 1), builds no link and ends on its own """
        at = []
        with _Replay() as rp:
            for t, frame in self.frames:
                rp.advance(t)
                if rp.conn is not None and (rp.conn.closed or rp.conn.l3_state_id == 0):
                    rp.conn = None                              # the port drops it, the next XID makes a new one
                at.append(rp.feed(t, frame, 'MD1TNN', 'MD3XID'))
            rp.advance(self.frames[-1][0] + 60)
            expected, last = [], None
            for t in at:
                if last is None or t - last >= 60:
                    expected.append(t)
                    last = t
            self.assertEqual([(o[1], o[3], o[4]) for o in rp.out], [('XID', True, False)] * len(expected))
            self.assertEqual([o[0] for o in rp.out], expected)
            self.assertTrue(rp.conn.closed or rp.conn.l3_state_id == 0)
            self.assertEqual(rp.conn.rx_pack_count, 0)

    def _linked(self, modulo):
        conn = SimConn('MD1TNN', 'MD3XID', incoming=True, paclen=200, maxframe=7, n2=10)
        if modulo == 128:
            conn.set_modulo(128)
        conn.change_l3_state(5)
        return conn

    def _out(self, conn):
        out = [f.ctl_byte for f in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send)]
        conn.tx_buf_ctl, conn.tx_buf_2send = [], []
        return [(c.flag, bool(c.cmd), bool(c.pf)) for c in out]

    def test_modulo8_link_ignores(self):
        with Sim(with_b=False):
            conn = self._linked(8)
            for _t, frame in self.frames:
                conn.handle_rx(frame)
            self.assertEqual(self._out(conn), [])
            self.assertEqual(conn.l3_state_id, 5)

    def test_modulo128_link_answers_each_once(self):
        """ AX.25 2.2: an XID command is answered; one response per command, never more (no load from it) """
        with Sim(with_b=False):
            conn = self._linked(128)
            for _t, frame in self.frames:
                conn.handle_rx(frame)
            self.assertEqual(self._out(conn), [('XID', False, True)] * len(self.frames))
            self.assertEqual(conn.l3_state_id, 5)


class TestB3ReplayAsPeer(unittest.TestCase):
    """ PoPT in the place of the peer (MD2PEE-14), fed with every frame TNN (MD1TNN) sent on that link """

    def setUp(self):
        self.rp = _Replay()
        with self.rp:
            for t, frame in _replay_frames('b3_frmr_link.txt'):
                if frame.from_call.call_str == 'MD1TNN':
                    at = self.rp.feed(t, frame, 'MD2PEE-14', 'MD1TNN')
                    self.fed = getattr(self, 'fed', []) + [(at, frame)]
            self.rp.advance(self.fed[-1][0] + 1)

    def test_every_poll_answered_with_final(self):
        """ every command with P = 1 of TNN (I and RR) gets a response with F = 1 at once. Before, TNN's RR P at
            t+18.25 (PoPT waiting for its own final, S7) counted as PoPT's final and went unanswered """
        for t, frame in self.fed:
            c = frame.ctl_byte
            if c.flag in ('I', 'RR') and c.pf and c.cmd:
                with self.subTest(t=t, flag=c.flag):
                    answers = [o for o in self.rp.sent_at(t) if o[3] and not o[4]]
                    self.assertEqual(len(answers), 1, self.rp.out)

    def test_no_n_r_beyond_what_arrived(self):
        """ the peer's bug: after I1, I1 P it gave N(R) 3. PoPT gives 2 """
        before_frmr = [o for o in self.rp.out if o[0] < 25.3]
        self.assertEqual(before_frmr[-1][2], 2)

    def test_frmr_resets_and_data_goes_on(self):
        frmr_t = [t for t, f in self.fed if f.ctl_byte.flag == 'FRMR'][0]
        self.assertIn(('SABM', True), [(o[1], o[4]) for o in self.rp.sent_at(frmr_t)])
        conn = self.rp.conn
        self.assertGreaterEqual(conn.l3_state_id, 5)
        self.assertEqual(conn.rx_pack_count, 11)            # 10 I frames before the reset, the repeated one after
        self.assertFalse(conn.closed)


class TestB3FrmrThroughTheDigi(unittest.TestCase):
    """ a digi (L2 or routing) passes the FRMR of the corpus on: the information field must stay the 3 octets.
        Before, decode put the monitor text into payload and the encoder sent that (18 -> 77 octets) """

    def test_corpus_frmr_roundtrip(self):
        frmr = [f for _t, f in _replay_frames('b3_frmr_link.txt') if f.ctl_byte.flag == 'FRMR'][0]
        raw = [r for r, _e, c in load_cases(os.path.join(CASE_DIR, 'b3_frmr_link.txt')) if 'FRMR' in c][0][:-2]
        self.assertEqual(bytes(frmr.frmr_raw), bytes.fromhex('791408'))
        frmr.encode_ax25frame()
        self.assertEqual(bytes(frmr.data_bytes), raw)

    def test_digipeated(self):
        f = AX25Frame(dict(from_call_str='MD1TNN', to_call_str='MD2PEE', via_calls=['MD3DIG']))
        f.ctl_byte.FRMRcByte()
        f.payload = bytes.fromhex('791408')
        f.encode_ax25frame()
        raw = bytes(f.data_bytes)
        rx = AX25Frame()
        rx.decode_ax25frame(raw)
        self.assertTrue(rx.digi_check_and_encode(call='MD3DIG', h_bit_enc=True))
        out = bytes(rx.data_bytes)
        self.assertEqual(len(out), len(raw))
        self.assertEqual(out[-3:], bytes.fromhex('791408'))
        self.assertEqual(out[20] & 0x80, 0x80)              # H bit of the digi set, nothing else changed
        self.assertEqual(out[:20] + out[21:], raw[:20] + raw[21:])


class _BuggyPeer:
    """ the peer of the corpus link: every I frame counts as new (a repeated one too), only polls are answered,
        always with REJ F N(R)=V(R). back_every n: every n-th poll is answered with N(R)=V(R)-1 (one frame
        "missing"), so that a repeat comes; since R41 PoPT polls instead of sending the window again and the
        plain corpus peer gets every frame once """

    def __init__(self, sim, back_every=0):
        self.sim = sim
        self.vr = 0
        self.sent = []
        self.back_every = back_every
        self.polls = 0

    def rx(self, raw):
        f = AX25Frame()
        f.decode_ax25frame(raw)
        c = f.ctl_byte
        if c.flag == 'SABM':
            self.vr = 0
            self._send('UA')
        elif c.flag == 'I':
            self.vr = (self.vr + 1) % 8
            if c.pf:
                self._send('REJ')
        elif c.flag in ('RR', 'REJ', 'RNR') and c.pf and c.cmd:
            self.polls += 1
            back = self.back_every and self.polls % self.back_every == 0
            self._send('REJ', back=bool(back))
        elif c.flag == 'DISC':
            self._send('UA')

    def _send(self, kind, back=False):
        f = AX25Frame(dict(from_call_str='MD2PEE', to_call_str='MD1AAA', via_calls=[]))
        getattr(f.ctl_byte, f'{kind}cByte')()
        f.ctl_byte.pf = True
        nr = (self.vr - 1) % 8 if back else self.vr
        f.ctl_byte.nr = nr
        f.encode_ax25frame()
        self.sent.append(f'{kind}{nr}')
        self.sim.chan.queue.append((self.sim.tick + 2, 'A', bytes(f.data_bytes)))


class TestB3InvalidNR(unittest.TestCase):
    """ PoPT in TNN's place: an N(R) outside V(A)..V(S) """

    def _sim_with_peer(self, back_every=0):
        sim = Sim(with_b=False, n2=10)
        peer = _BuggyPeer(sim, back_every=back_every)
        due = sim.chan.due

        def due_a(tick):
            out = []
            for q in due(tick):
                if q[1] == 'B':
                    peer.rx(q[2])
                else:
                    out.append(q)
            return out
        sim.chan.due = due_a
        send = sim.chan.send
        sim.chan.send = lambda tick, src, dst, frame: send(tick, src, 'B', frame)
        return sim, peer

    def test_corpus_peer_gets_every_frame_once(self):
        """ R41: T1 expiry polls (AX.25 2.2 timer recovery) instead of sending the window again; the corpus peer,
            which counts a repeated frame as new, gets each frame once and the link stays up without a reset.
            R40: repeats, N(R) errors, resets and DISC (below) """
        sim, peer = self._sim_with_peer()
        with sim:
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            sim.a.tx_raw += _data(128 * 12)
            self.assertTrue(sim.run_until(lambda: not (sim.a.tx_raw or sim.a.tx_buf_2send or sim.a.tx_buf_unACK),
                                          max_ticks=18000))
            mon = sim.chan.mon('A')
            self.assertEqual(sum(1 for m in mon if m.startswith('I')), 12)
            self.assertEqual(mon.count('SABM+'), 1)
            self.assertEqual((sim.a.l3_state_id, peer.vr), (5, 12 % 8))

    def test_buggy_peer_reset_then_disconnect(self):
        """ before: the link went round (repeat, poll, REJ) for the whole simulated hour without progress or
            end. Now: a link reset at each N(R) error, DISC after NR_ERROR_RESETS_MAX in a row without progress.
            Since R41 the peer has to ask for a repeat (back_every) to get one """
        sim, peer = self._sim_with_peer(back_every=2)
        with sim:
            self.assertTrue(sim.run_until(lambda: sim.a.l3_state_id == 5))
            sim.a.tx_raw += _data(128 * 12)
            # each N(R) error needs NR_ERROR_IN_ROW frames over NR_ERROR_HOLD_S (late copies): about 22 min
            self.assertTrue(sim.run_until(lambda: sim.a.closed, max_ticks=18000))
            mon = sim.chan.mon('A')
            self.assertEqual(mon.count('SABM+'), 1 + NR_ERROR_RESETS_MAX)
            self.assertEqual(mon[-1], 'DISC+')
            self.assertEqual(sim.a.l2_end_reason, 'failed')
            self.assertLess(len(mon), 200)

    def _established(self):
        conn = SimConn('MD1AAA', 'MD2PEE', incoming=False)
        conn.change_l3_state(5)
        conn.tx_raw += _data(256)
        conn.build_I_fm_raw_buf()
        conn.build_I_fm_raw_buf()
        conn.tx_buf_2send = []
        self.assertEqual((list(conn.tx_buf_unACK), conn.vs), ([0, 1], 2))
        return conn

    def _rr(self, nr, pf=False, cmd=False):
        f = AX25Frame(dict(from_call_str='MD2PEE', to_call_str='MD1AAA', via_calls=[]))
        f.ctl_byte.RRcByte()
        f.ctl_byte.pf, f.ctl_byte.nr = pf, nr
        f.ctl_byte.cmd = cmd
        f.encode_ax25frame()
        back = AX25Frame()
        back.decode_ax25frame(bytes(f.data_bytes))
        return back

    def _unchanged(self, conn):
        self.assertEqual((list(conn.tx_buf_unACK), conn.l3_state_id, conn.tx_buf_ctl + conn.tx_buf_2send),
                         ([0, 1], 5, []))

    def test_n_r_beyond_v_s_resets(self):
        """ NR_ERROR_IN_ROW frames over NR_ERROR_HOLD_S, no valid N(R) in between: link reset """
        with Sim(with_b=False) as sim:
            logging.disable(logging.NOTSET)
            conn = self._established()
            conn.handle_rx(self._rr(3))
            sim.clock.now += NR_ERROR_HOLD_S / 2
            conn.handle_rx(self._rr(3))
            self._unchanged(conn)
            sim.clock.now += NR_ERROR_HOLD_S / 2
            with self.assertLogs(ax25Connection.logger, 'WARNING') as cm:
                conn.handle_rx(self._rr(3))
            self.assertIn('invalid N(R) 3 in RR (V(A) 0, V(S) 2)', cm.output[0])
            self.assertEqual([f.ctl_byte.flag for f in conn.tx_buf_ctl + conn.tx_buf_2send], ['SABM'])
            self.assertEqual(conn.l3_state_id, 2)
            self.assertEqual((conn.tx_buf_unACK, len(conn._tx_buf_l3)), ({}, 2))   # both go out again after the UA

    def test_late_copies_ignored(self):
        """ a late copy (port group SDR member, busy TNC, second digi path) carries an N(R) of the last round:
            ignored as before, also a burst of them, and a valid N(R) in between starts the count again """
        with Sim(with_b=False) as sim:
            conn = self._established()
            for _i in range(NR_ERROR_IN_ROW + 2):           # a burst: many, but within a short time
                conn.handle_rx(self._rr(6))
                sim.clock.now += 1.0
            self._unchanged(conn)
            sim.clock.now += NR_ERROR_HOLD_S
            conn.handle_rx(self._rr(0))                     # valid
            for _i in range(NR_ERROR_IN_ROW - 1):
                conn.handle_rx(self._rr(6))
                sim.clock.now += NR_ERROR_HOLD_S
            self._unchanged(conn)

    def test_valid_n_r_kept(self):
        with Sim(with_b=False):
            for nr, left in ((0, [0, 1]), (1, [1]), (2, [])):
                with self.subTest(nr=nr):
                    conn = self._established()
                    conn.handle_rx(self._rr(nr))
                    self.assertEqual((list(conn.tx_buf_unACK), conn.l3_state_id), (left, 5))

    def test_progress_clears_the_count(self):
        """ an acknowledged frame in between: the next N(R) error is a first one again (reset, no DISC) """
        with Sim(with_b=False) as sim:
            logging.disable(logging.NOTSET)
            conn = self._established()
            conn._nr_err_resets = NR_ERROR_RESETS_MAX
            conn.handle_rx(self._rr(1))                     # acknowledges frame 0
            self.assertEqual(conn._nr_err_resets, 0)
            with self.assertLogs(ax25Connection.logger, 'WARNING'):
                for _i in range(NR_ERROR_IN_ROW):
                    conn.handle_rx(self._rr(5))
                    sim.clock.now += NR_ERROR_HOLD_S / (NR_ERROR_IN_ROW - 1)
            self.assertEqual([f.ctl_byte.flag for f in conn.tx_buf_ctl + conn.tx_buf_2send], ['SABM'])
            self.assertEqual(conn.l3_state_id, 2)

    def test_count_starts_fresh_after_a_reset(self):
        """ PLAN-PROTOKOLL>AX25-13 KANN 3: an old count does not shorten the window of the new link """
        with Sim(with_b=False) as sim:
            conn = self._established()
            conn.handle_rx(self._rr(5))                     # one error before the reset
            self.assertIsNotNone(conn._nr_bad)
            conn.link_reset_own(why='test')
            self.assertIsNone(conn._nr_bad)
            conn.handle_rx(self._rr(5))
            conn.link_reset_by_peer()
            self.assertIsNone(conn._nr_bad)
            conn._nr_bad = (sim.clock.now, 2)
            conn.change_l3_state(2)
            conn.change_l3_state(5)                         # up again
            self.assertIsNone(conn._nr_bad)

    def test_peer_poll_in_timer_recovery_answered(self):
        """ S7 (we wait for our final): RR P command of the peer -> RR F response, still waiting; RR F response
            -> the wait ends """
        with Sim(with_b=False):
            conn = self._established()
            conn.change_l3_state(7)
            conn.handle_rx(self._rr(0, pf=True, cmd=True))
            out = [(f.ctl_byte.flag, bool(f.ctl_byte.pf), bool(f.ctl_byte.cmd)) for f in conn.tx_buf_ctl]
            self.assertEqual(out, [('RR', True, False)])
            self.assertEqual(conn.l3_state_id, 7)
            conn.tx_buf_ctl = []
            conn.handle_rx(self._rr(2, pf=True, cmd=False))
            self.assertEqual((conn.l3_state_id, conn.tx_buf_ctl), (5, []))


class TestB4RejRecovery(unittest.TestCase):
    """ which first transmissions of TNN's I frames the peer asked for again by REJ, per link of the corpus
        (ordinal of the first transmission; consecutive ones are a burst) """
    LOSSES = {
        'link1': (224, (27, 29, 60, 62, 67, 71, 133, 136, 138, 148, 151, 211, 214, 216)),
        'link2': (142, (7, 15, 36, 37, 38, 49, 50, 74, 123)),
        'link3': (178, (1, 15, 75, 111, 142, 154, 158, 162)),
        'link4': (72, (3, 10, 15, 20, 24, 49, 53, 60)),
        'link5': (229, (153, 157, 197, 204, 205, 208, 212)),
    }

    def _run(self, frames, lost, back=0):
        state = dict(next_ns=0, ordinal=0)
        dropped = []

        def drop(src, conf, n):
            if src != 'A' or conf['ctl_flag'] != 'I':
                return False
            if conf['ctl_ns'] != state['next_ns']:
                return False                                # a repeat: it gets through
            state['next_ns'] = (state['next_ns'] + 1) % 8
            state['ordinal'] += 1
            if state['ordinal'] - 1 in lost:
                dropped.append(state['ordinal'] - 1)
                return True
            return False
        data = _data(128 * frames, 4)
        data_b = _data(40 * frames, 5)                     # traffic back as well: RR and I both ways
        with Sim(drop=drop, n2=10, baud=9600, maxframe=7) as sim:
            self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.a.l3_state_id == 5
                                          and sim.b.l3_state_id == 5))
            sim.a.tx_raw += data
            if back:
                sim.b.tx_raw += data_b
            done = lambda: (len(sim.b.rx_data) == len(data) and not sim.a.tx_buf_unACK
                            and (not back or len(sim.a.rx_data) == len(data_b)))
            self.assertTrue(sim.run_until(done, max_ticks=400000))
            self.assertEqual(bytes(sim.b.rx_data), data)
            if back:
                self.assertEqual(bytes(sim.a.rx_data), data_b)
            self.assertEqual((sim.a.l3_state_id, sim.b.l3_state_id), (5, 5))
            self.assertEqual(sorted(dropped), sorted(lost))
            mon_a = sim.chan.mon('A')
            self.assertNotIn('SABM+', mon_a[1:])            # no link reset
            self.assertNotIn('DISC+', mon_a)
            i_frames = sum(1 for m in mon_a if m.startswith('I'))
            return i_frames, sim.tick * TICK

    def test_real_loss_patterns(self):
        for name, (frames, lost) in self.LOSSES.items():
            for back in (0, 1):
                with self.subTest(link=name, back=back):
                    i_frames, secs = self._run(frames, set(lost), back)
                    # every loss costs repeats of at most one window (maxframe 7), not more
                    self.assertLessEqual(i_frames - frames, 7 * len(lost))


if __name__ == '__main__':
    unittest.main()
