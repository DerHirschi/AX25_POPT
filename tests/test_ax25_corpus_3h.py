"""
KOORDINATION, second live AXIP corpus of the TNN node (3 h, 48250 frames, anonymized with the same names as the
1 h corpus; the corpus itself is not in the repo). Findings B5, B6 and 4, layer 2. Fixture extracts (anonymized a
second time, info scrubbed) in tests/data/axip_replay/: b5_xid_setup.txt, b6_frmr_rej.txt, b6_frmr_rej2.txt,
b4_rej_repeat.txt; the decode of every case file is in test_ax25_axip_replay.
- B5 XID before the link: two stations sent the node an XID command (P = 1) every ~5 s for 3 h (869 frames). TNN
  never answered; they connected only when TNN called them. AX.25 2.2 4.3.3.7: an XID command is answered. PoPT
  answers it now with an XID response (its own values, F = P); on a port with eax_mode 'off' or for a field that
  does not parse with DM, so the peer falls back to SABM. ACHTUNG, Funkverhalten geändert (before: no answer).
- B6 FRMR Z on a REJ with an invalid N(R): the peer answered every poll with REJ F and gave N(R) 3 (7) while V(S)
  of TNN was 2 (6); TNN sent FRMR 79 14 08 (f9 1c 08), the peer reset. PoPT in the peer's place gives no such
  N(R) and resets on the FRMR; in TNN's place it sends no FRMR (2.2), ignores the N(R) and resets only after
  NR_ERROR_IN_ROW of them (B3).
- Finding 4 REJ and repeats: a link where the peer polled with I P and TNN left the polls without F until the peer
  sent DM; and the loss patterns of the three most repeated links (regression for the REJ recovery of B4).
Calls are made up (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25_xid import decode_xid_info, encode_xid_info
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_l3.eax_config import eax_peers_clear, getNew_eax_cfg
from test_ax25_corpus_b1_b4 import TestB4RejRecovery, _Replay, _replay_frames
from test_ax25_l2_two_station_sim import Sim, SimConn, _data

NODE, XID_PEER, REJ_PEER = 'MD1TNN', 'MD5XID-14', 'MD6REJ'


def _frame(kind, src, dst, pf=True, cmd=True, payload=b''):
    f = AX25Frame(dict(from_call_str=src, to_call_str=dst, via_calls=[]))
    getattr(f.ctl_byte, f'{kind}cByte')()
    f.ctl_byte.cmd = cmd
    f.ctl_byte.pf = pf
    if payload:
        f.payload = payload
    f.encode_ax25frame()
    back = AX25Frame()
    back.decode_ax25frame(bytes(f.data_bytes))
    return back


def _sent(conn):
    """ what the connection sends, as decoded frames (the buffers are emptied) """
    out = []
    for frame in list(conn.tx_buf_ctl) + list(conn.tx_buf_2send):
        frame.encode_ax25frame()
        back = AX25Frame()
        back.decode_ax25frame(bytes(frame.data_bytes))
        out.append(back)
    conn.tx_buf_ctl, conn.tx_buf_2send = [], []
    return out


class TestB5XidBeforeLink(unittest.TestCase):
    """ the XID of the corpus (MD5XID-14 > MD1TNN, P = 1, one run of 18) to a node without a link """

    def setUp(self):
        eax_peers_clear()                                       # XID answer times are per process (port, call)
        self.addCleanup(eax_peers_clear)
        self.frames = _replay_frames('b5_xid_setup.txt')
        self.assertEqual({(f.ctl_byte.flag, bool(f.ctl_byte.cmd), bool(f.ctl_byte.pf)) for _t, f in self.frames},
                         {('XID', True, True)})

    def _node(self, **cfg):
        conn = SimConn(NODE, XID_PEER, incoming=True)       # like AX25Conn(rx=True) of the port: S1
        conn._port_cfg.update(cfg)
        return conn

    def _replay(self, **cfg):
        """ the 18 XIDs, each on a new link object once the port dropped the last one; (times fed, replay) """
        at = []
        with _Replay() as rp:
            rp.port_cfg.update(cfg)
            for t, frame in self.frames:
                rp.advance(t)
                if rp.conn is not None and (rp.conn.closed or rp.conn.l3_state_id == 0):
                    rp.conn = None
                at.append(rp.feed(t, frame, NODE, XID_PEER))
            rp.advance(self.frames[-1][0] + 60)
        return at, rp

    def test_default_one_answer_a_minute(self):
        """ SOLL 1 (PLAN-PROTOKOLL>AX25-16): with the default (60 s) a station gets at most one answer a minute,
            the XIDs between stay unanswered as before B5 (no DM either). The corpus peer asks twice within 5 s,
            every 2 min: the first of each pair is answered, the second not """
        self.assertEqual(getNew_eax_cfg()['parm_eax_xid_answer_s'], 60)
        at, rp = self._replay()
        expected, last = [], None
        for t in at:
            if last is None or t - last >= 60:
                expected.append(t)
                last = t
        self.assertEqual(len(expected), 9)                      # 18 XIDs in 9 pairs
        self.assertEqual(expected, at[::2])
        self.assertEqual([o[0] for o in rp.out], expected)
        self.assertEqual({o[1] for o in rp.out}, {'XID'})
        self.assertTrue(rp.conn.closed or rp.conn.l3_state_id == 0)

    def test_replay_each_answered_once(self):
        """ before: no answer at all (the corpus peer asked for 3 h). With parm_eax_xid_answer_s 0 one XID response
            with F per command, nothing else, no link, no channel; the link object ends on its own as before """
        at = []
        with _Replay() as rp:
            rp.port_cfg['parm_eax_xid_answer_s'] = 0
            for t, frame in self.frames:
                rp.advance(t)                                   # the port's cron runs before the next frame
                if rp.conn is not None and (rp.conn.closed or rp.conn.l3_state_id == 0):
                    rp.conn = None                              # the port drops it, the next XID makes a new one
                at.append(rp.feed(t, frame, NODE, XID_PEER))
            rp.advance(self.frames[-1][0] + 60)
            self.assertEqual([o[1:] for o in rp.out if o[1] != 'XID'], [])
            self.assertEqual([(o[1], o[3], o[4]) for o in rp.out], [('XID', True, False)] * len(self.frames))
            for t in at:
                self.assertEqual(len(rp.sent_at(t)), 1, t)                 # at once, not on a timer
            self.assertTrue(rp.conn.closed or rp.conn.l3_state_id == 0)
            self.assertNotIn('insert', rp.conn.events)

    def test_answer_carries_our_values(self):
        """ the corpus offers modulo 8, k 7, N1 256 octets: the answer is for modulo 8 (k 7), REJ, our N1 """
        with Sim(with_b=False):
            conn = self._node()
            conn.handle_rx(self.frames[0][1])
            out = _sent(conn)
            self.assertEqual(len(out), 1)
            self.assertEqual((out[0].ctl_byte.flag, bool(out[0].ctl_byte.cmd), bool(out[0].ctl_byte.pf)),
                             ('XID', False, True))
            self.assertEqual((out[0].from_call.call_str, out[0].to_call.call_str), (NODE, XID_PEER))
            ours = decode_xid_info(bytes(out[0].payload))
            self.assertEqual((ours['modulo'], ours['k_rx'], ours['rej'], ours['srej']), (8, 7, True, False))
            self.assertGreaterEqual(ours['n1_rx'], conn.parm_PacLen)
            self.assertEqual(conn.l3_state_id, 1)
            self.assertEqual(conn.events, [])

    def test_p0_answered_with_f0(self):
        with Sim(with_b=False):
            conn = self._node()
            conn.handle_rx(_frame('XID', XID_PEER, NODE, pf=False, payload=bytes(self.frames[0][1].payload)))
            self.assertEqual([(f.ctl_byte.flag, bool(f.ctl_byte.pf)) for f in _sent(conn)], [('XID', False)])

    def test_peer_falls_back_to_sabm(self):
        """ after the answer the peer connects (SABM): UA, link up modulo 8, its XID values left alone (R22a) """
        with Sim(with_b=False):
            conn = self._node()
            conn.handle_rx(self.frames[0][1])
            _sent(conn)
            paclen, k = conn.parm_PacLen, conn.k_max()
            conn.handle_rx(_frame('SABM', XID_PEER, NODE))
            self.assertEqual([f.ctl_byte.flag for f in _sent(conn)], ['UA'])
            self.assertEqual((conn.l3_state_id, conn.modulo), (5, 8))
            self.assertEqual(conn.events[:2], ['insert', 'accept'])
            self.assertEqual((conn.parm_PacLen, conn.k_max()), (paclen, k))

    def test_modulo128_offer_then_sabme(self):
        """ a 2.2 peer offering modulo 128: our answer is for modulo 128; its values count once SABME is up """
        with Sim(with_b=False):
            conn = self._node()
            conn.parm_PacLen = 200
            conn.handle_rx(_frame('XID', XID_PEER, NODE,
                                  payload=encode_xid_info(modulo=128, k_rx=12, n1_rx=100, n2=5, half_duplex=False)))
            out = _sent(conn)
            self.assertEqual(decode_xid_info(bytes(out[0].payload))['modulo'], 128)
            conn.handle_rx(_frame('SABME', XID_PEER, NODE))
            self.assertEqual([f.ctl_byte.flag for f in _sent(conn)], ['UA'])
            self.assertEqual((conn.l3_state_id, conn.modulo), (5, 128))
            self.assertEqual((conn.parm_PacLen, conn.xid_peer.get('k_rx')), (100, 12))

    def test_modulo128_offer_then_sabm_keeps_20_values(self):
        with Sim(with_b=False):
            conn = self._node()
            conn.parm_PacLen = 200
            conn.handle_rx(_frame('XID', XID_PEER, NODE, payload=encode_xid_info(modulo=128, k_rx=12, n1_rx=100)))
            _sent(conn)
            conn.handle_rx(_frame('SABM', XID_PEER, NODE))
            self.assertEqual((conn.l3_state_id, conn.modulo, conn.parm_PacLen), (5, 8, 200))

    def test_throttle_per_station_and_port(self):
        """ within the time: the same station on the same port gets nothing, a second XID on a new link object
            neither (the time is kept beyond the link object); another station or the same on another port does """
        payload = bytes(self.frames[0][1].payload)
        with Sim(with_b=False):
            first = self._node()
            first.handle_rx(_frame('XID', XID_PEER, NODE, payload=payload))
            self.assertEqual([f.ctl_byte.flag for f in _sent(first)], ['XID'])
            again = self._node()
            again.handle_rx(_frame('XID', XID_PEER, NODE, payload=payload))
            self.assertEqual(_sent(again), [])
            self.assertEqual(again.l3_state_id, 1)
            other = SimConn(NODE, 'MD7XID', incoming=True)
            other.handle_rx(_frame('XID', 'MD7XID', NODE, payload=payload))
            self.assertEqual([f.ctl_byte.flag for f in _sent(other)], ['XID'])
            other_port = self._node()
            other_port.port_id = 7
            other_port.handle_rx(_frame('XID', XID_PEER, NODE, payload=payload))
            self.assertEqual([f.ctl_byte.flag for f in _sent(other_port)], ['XID'])

    def test_throttled_peer_still_connects(self):
        """ the throttle is for XID only: the peer's SABM after it is taken at once """
        payload = bytes(self.frames[0][1].payload)
        with Sim(with_b=False):
            self._node().handle_rx(_frame('XID', XID_PEER, NODE, payload=payload))
            conn = self._node()
            conn.handle_rx(_frame('XID', XID_PEER, NODE, payload=payload))
            self.assertEqual(_sent(conn), [])
            conn.handle_rx(_frame('SABM', XID_PEER, NODE))
            self.assertEqual([f.ctl_byte.flag for f in _sent(conn)], ['UA'])
            self.assertEqual((conn.l3_state_id, conn.modulo), (5, 8))

    def test_dm_is_throttled_too(self):
        """ eax_mode off: one DM, then nothing within the time (a DM every 5 s is no better on the channel) """
        with Sim(with_b=False):
            conn = self._node(parm_eax_mode='off')
            conn.handle_rx(self.frames[0][1])
            self.assertEqual([f.ctl_byte.flag for f in _sent(conn)], ['DM'])
            conn = self._node(parm_eax_mode='off')
            conn.handle_rx(self.frames[1][1])
            self.assertEqual(_sent(conn), [])

    def test_eax_off_dm(self):
        """ a port without 2.2 (eax_mode off): DM, the peer falls back to SABM; the link object ends """
        with Sim(with_b=False):
            conn = self._node(parm_eax_mode='off')
            conn.handle_rx(self.frames[0][1])
            self.assertEqual([(f.ctl_byte.flag, bool(f.ctl_byte.pf)) for f in _sent(conn)], [('DM', True)])
            self.assertIn('end', conn.events)

    def test_unreadable_field_dm(self):
        with Sim(with_b=False):
            conn = self._node()
            conn.handle_rx(_frame('XID', XID_PEER, NODE, payload=b'\x82\x80\x00\x09nonsense'))
            self.assertEqual([f.ctl_byte.flag for f in _sent(conn)], ['DM'])

    def test_response_ignored(self):
        """ an XID response to nothing: no answer (no ping-pong between two stations) """
        with Sim(with_b=False):
            conn = self._node()
            conn.handle_rx(_frame('XID', XID_PEER, NODE, cmd=False, payload=bytes(self.frames[0][1].payload)))
            self.assertEqual(_sent(conn), [])
            self.assertEqual(conn.l3_state_id, 1)


def _frmr_vs(frame) -> int:
    """ V(S) of the FRMR sender (second octet of the information field, bits 1..3) """
    return (bytes(frame.frmr_raw)[1] >> 1) & 0x07


class TestB6FrmrOnRejAsPeer(unittest.TestCase):
    """ PoPT in the place of the peer (MD5XID-14), fed with every frame TNN (MD1TNN) sent on the two links of the
        corpus that ended in FRMR Z """

    def _replay(self, name):
        rp = _Replay()
        fed = []
        with rp:
            for t, frame in _replay_frames(name):
                if frame.from_call.call_str == NODE:
                    fed.append((rp.feed(t, frame, XID_PEER, NODE), frame))
            rp.advance(fed[-1][0] + 1)
        return rp, fed

    def test_both_links(self):
        for name in ('b6_frmr_rej.txt', 'b6_frmr_rej2.txt'):
            with self.subTest(case=name):
                rp, fed = self._replay(name)
                frmr_t, frmr = [(t, f) for t, f in fed if f.ctl_byte.flag == 'FRMR'][0]
                # every poll of TNN (I, RR with P) gets exactly one response with F at once
                for t, frame in fed:
                    c = frame.ctl_byte
                    if c.flag in ('I', 'RR') and c.pf and c.cmd:
                        answers = [o for o in rp.sent_at(t) if o[3] and not o[4]]
                        self.assertEqual(len(answers), 1, (t, rp.out))
                # the corpus peer gave N(R) V(S)+1 there; PoPT gives what arrived: TNN's V(S) from its FRMR
                before = [o for o in rp.out if o[0] < frmr_t and o[1] in ('RR', 'REJ', 'RNR')]
                self.assertEqual(before[-1][2], _frmr_vs(frmr))
                self.assertNotIn('FRMR', [o[1] for o in rp.out])
                # FRMR: link reset (SABM at once), the link and the data go on
                self.assertIn(('SABM', True), [(o[1], o[4]) for o in rp.sent_at(frmr_t)])
                after = [f for t, f in fed if t > frmr_t and f.ctl_byte.flag == 'I']
                self.assertTrue(after)
                self.assertGreaterEqual(rp.conn.l3_state_id, 5)
                self.assertFalse(rp.conn.closed)

    def test_no_rej_for_frames_that_arrived(self):
        """ the corpus peer answered polls with REJ although nothing was missing; PoPT answers with RR then """
        rp, fed = self._replay('b6_frmr_rej.txt')
        polls = [t for t, f in fed if f.ctl_byte.flag == 'RR' and f.ctl_byte.pf]
        self.assertTrue(polls)
        for t in polls:
            self.assertEqual([o[1] for o in rp.sent_at(t) if o[3]], ['RR'], t)


class TestB6FrmrOnRejAsNode(unittest.TestCase):
    """ PoPT in TNN's place gets the peer's REJ F with the invalid N(R) (V(S) and V(R) as in TNN's FRMR) """

    def setUp(self):
        frames = _replay_frames('b6_frmr_rej.txt')
        frmr_i = [i for i, (_t, f) in enumerate(frames) if f.ctl_byte.flag == 'FRMR'][0]
        self.rej = frames[frmr_i - 1][1]
        self.vs = _frmr_vs(frames[frmr_i][1])
        self.assertEqual((self.rej.ctl_byte.flag, self.rej.from_call.call_str, int(self.rej.ctl_byte.nr)),
                         ('REJ', XID_PEER, self.vs + 1))

    def _node(self):
        conn = SimConn(NODE, XID_PEER, incoming=True, maxframe=7, n2=10)
        conn.change_l3_state(5)
        conn.tx_raw += _data(128 * 4)
        conn.exec_cron()                        # sends I0..I3
        conn.tx_raw.clear()
        for ns in list(conn.tx_buf_unACK):
            if ns not in (self.vs - 1,):
                del conn.tx_buf_unACK[ns]       # I0 acknowledged, I1 out: V(A) 1, V(S) 2 as in TNN's FRMR
        conn.vs = self.vs
        _sent(conn)
        return conn

    def test_ignored_no_frmr(self):
        """ AX.25 2.2 has no FRMR: PoPT neither sends one nor takes the N(R); the link stays """
        with Sim(with_b=False):
            conn = self._node()
            unack = dict(conn.tx_buf_unACK)
            conn.handle_rx(self.rej)
            out = [f.ctl_byte.flag for f in _sent(conn)]
            self.assertNotIn('FRMR', out)
            self.assertNotIn('SABM', out)
            self.assertEqual(conn.tx_buf_unACK, unack)
            self.assertGreaterEqual(conn.l3_state_id, 5)

    def test_peer_that_keeps_it_up_gets_a_reset(self):
        """ the same REJ again and again (as the corpus peer would without TNN's FRMR): link reset by SABM """
        with Sim(with_b=False) as sim:
            conn = self._node()
            sabm = []
            for _ in range(8):
                conn.handle_rx(self.rej)
                sabm += [f for f in _sent(conn) if f.ctl_byte.flag == 'SABM']
                if sabm:
                    break
                sim.clock.now += 5
            self.assertEqual(len(sabm), 1)
            self.assertNotEqual(conn.l3_state_id, 0)


class TestFinalOnPendingRej(unittest.TestCase):
    """ REJ with F (finding 4): a poll while our REJ still waits for T2 goes out on the REJ, exactly one frame """

    def _link(self):
        conn = SimConn(NODE, 'MD6REJ', incoming=True)
        conn.change_l3_state(5)
        conn.vr = 3
        conn.send_REJ()
        self.assertTrue(conn.REJ_is_set)
        return conn

    def _out(self, conn):
        return [(f.ctl_byte.flag, bool(f.ctl_byte.cmd), bool(f.ctl_byte.pf), f.ctl_byte.nr) for f in _sent(conn)]

    def test_peer_poll_answered_by_the_rej(self):
        with Sim(with_b=False):
            conn = self._link()
            conn.vr = 4                                         # a frame taken meanwhile: N(R) is the new V(R)
            conn.send_RR(pf_bit=True, cmd_bit=False)
            self.assertEqual(self._out(conn), [('REJ', False, True, 4)])

    def test_own_poll_makes_a_rej_command(self):
        """ PLAN-PROTOKOLL>AX25-16 KANN 3, wanted: our own RR P (T1) on a pending REJ sends REJ command with P
            (AX.25 2.2: valid, the peer repeats from N(R) and answers with F) - one frame, not REJ and RR P """
        with Sim(with_b=False):
            conn = self._link()
            conn.send_RR(pf_bit=True, cmd_bit=True)
            self.assertEqual(self._out(conn), [('REJ', True, True, 3)])

    def test_no_poll_keeps_the_rej(self):
        with Sim(with_b=False):
            conn = self._link()
            conn.send_RR()
            self.assertEqual(self._out(conn), [('REJ', False, False, 3)])

    def test_rej_already_sent_rr_f_follows(self):
        with Sim(with_b=False):
            conn = self._link()
            _sent(conn)
            conn.REJ_is_set = True                              # flag still set, but the REJ has left the buffer
            conn.send_RR(pf_bit=True, cmd_bit=False)
            self.assertEqual(self._out(conn), [('RR', False, True, 3)])


class _Finding4Replay:
    """ the corpus link MD6REJ > MD1TNN (started by MD6REJ, ended by its DM), one side fed to PoPT in the place of
        the other. The N(R) of the fed frames counts the I frames of the recorded station, which PoPT does not
        send (it has no data here): it is set to 0, PoPT's V(S), i.e. 'nothing outstanding'. N(S), P/F, C/R
        and the times stay as recorded: the incoming I frames with their repeats and gaps and the polls """

    def __init__(self, me, peer):
        self.rp = _Replay()
        self.fed = []
        self.firsts = 0
        self.gaps = 0
        next_ns = 0
        with self.rp:
            if me == REJ_PEER:
                # PoPT made the call; TNN's UA is not in the corpus (lost on the way to the capture): link up
                self.rp.conn = SimConn(me, peer, incoming=False)
                self.rp.conn.change_l3_state(5)
                self.rp.conn.set_T3()
            for t, frame in _replay_frames('b4_rej_repeat.txt'):
                if frame.from_call.call_str != peer:
                    continue
                c = frame.ctl_byte
                if c.flag in ('SABM', 'UA'):
                    next_ns = 0
                if c.flag == 'I':
                    if c.ns == next_ns:
                        next_ns = (next_ns + 1) % 8
                        self.firsts += 1
                    elif (c.ns - next_ns) % 8 < 4:
                        self.gaps += 1                  # a frame ahead: one before it is missing
                if c.flag in ('I', 'RR', 'REJ', 'RNR'):
                    c.nr = 0
                self.fed.append((self.rp.feed(t, frame, me, peer), frame))
            self.rp.advance(self.fed[-1][0] + 1)


class TestFinding4AsNode(unittest.TestCase):
    """ PoPT in TNN's place, fed with MD6REJ's frames. MD6REJ polled with I P; TNN answered those polls with I frames
        without F (and polled itself), MD6REJ repeated the I frame with P and finally sent DM """

    @classmethod
    def setUpClass(cls):
        cls.r = _Finding4Replay(NODE, REJ_PEER)

    def test_corpus_shape(self):
        flags = [f.ctl_byte.flag for _t, f in self.r.fed]
        self.assertEqual((flags[0], flags[-1]), ('SABM', 'DM'))
        self.assertGreater(sum(1 for _t, f in self.r.fed if f.ctl_byte.flag == 'I' and f.ctl_byte.pf), 3)

    def test_every_poll_answered_with_final(self):
        """ polls that came together with the DM (MD6REJ's last 4 I P in 20 ms) cannot be answered by anyone """
        end = self.r.fed[-1][0]
        for t, frame in self.r.fed:
            c = frame.ctl_byte
            if c.pf and c.cmd and c.flag in ('I', 'RR', 'RNR', 'REJ') and t < end - 0.5:
                with self.subTest(t=t, flag=c.flag):
                    answers = [o for o in self.r.rp.sent_at(t) if o[3] and not o[4]]
                    self.assertEqual(len(answers), 1, self.r.rp.sent_at(t))

    def test_data_taken_once(self):
        self.assertEqual(self.r.rp.conn.rx_pack_count, self.r.firsts)

    def test_no_reset_no_disc_the_dm_ends_it(self):
        """ PoPT neither resets nor ends the link; the peer's DM does (PoPT answers it with DISC, as always) """
        flags = [o[1] for o in self.r.rp.out]
        for flag in ('FRMR', 'SABM'):
            self.assertNotIn(flag, flags)
        self.assertNotIn('DISC', flags[:-1])
        self.assertTrue(self.r.rp.conn.closed or self.r.rp.conn.l3_state_id == 0)


class TestFinding4AsPeer(TestFinding4AsNode):
    """ PoPT in MD6REJ's place, fed with TNN's frames: TNN's repeats (the same I frame several times), its polls by
        RR P at shrinking intervals, the gaps left by lost frames """

    @classmethod
    def setUpClass(cls):
        cls.r = _Finding4Replay(REJ_PEER, NODE)

    def test_corpus_shape(self):
        flags = [f.ctl_byte.flag for _t, f in self.r.fed]
        self.assertNotIn('UA', flags)
        self.assertGreater(sum(1 for _t, f in self.r.fed if f.ctl_byte.flag == 'RR' and f.ctl_byte.pf), 10)

    def test_no_reset_no_disc_the_dm_ends_it(self):
        flags = [o[1] for o in self.r.rp.out]
        for flag in ('FRMR', 'SABM', 'DISC', 'DM'):
            self.assertNotIn(flag, flags)
        self.assertGreaterEqual(self.r.rp.conn.l3_state_id, 5)         # TNN never ended it (MD6REJ did)

    def test_rej_at_most_once_per_gap(self):
        """ one REJ per gap: not again for TNN's repeats of frames that already arrived """
        rejs = [o for o in self.r.rp.out if o[1] == 'REJ']
        self.assertLessEqual(len(rejs), self.r.gaps, rejs)


class TestFinding4LossPatterns(TestB4RejRecovery):
    """ the B4 test with the three most repeated links of the 3 h corpus (which first transmissions of TNN the
        peer asked for again by REJ; ordinal of the first transmission). TNN repeated 201, 112 and 81 I frames
        for them """
    LOSSES = {
        'MD0012': (551, (27, 29, 60, 62, 67, 71, 133, 136, 138, 148, 151, 211, 214, 216, 254, 256, 258, 293, 295,
                         333, 365, 370, 373, 376, 391, 444, 447, 451, 462, 479, 480, 495, 521, 523, 542)),
        'MD0010': (385, (7, 15, 36, 37, 38, 49, 50, 74, 123, 136, 186, 188, 241, 248, 269, 281, 296, 304, 374)),
        'MD001T': (437, (54, 71, 129, 135, 205, 221, 229, 270, 275, 282, 286, 327, 373)),
    }
    TNN_REPEATS = {'MD0012': 201, 'MD0010': 112, 'MD001T': 81}

    def test_real_loss_patterns(self):
        for name, (frames, lost) in self.LOSSES.items():
            with self.subTest(link=name):
                i_frames, _secs = self._run(frames, set(lost), back=1)
                self.assertLessEqual(i_frames - frames, 7 * len(lost))
                self.assertLessEqual(i_frames - frames, self.TNN_REPEATS[name])


del TestB4RejRecovery       # imported for the base class only: not run twice


if __name__ == '__main__':
    unittest.main()
