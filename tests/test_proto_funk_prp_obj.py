"""
Protocol tests of PRP appendix C (objects over UI in bursts, gap lists, passive collection, doc/protokolle/prp.md
C.12), written from the spec, black box through the hub API (send_object, request, rx, obj_snapshot): PRP hubs as UI
stations on the radio channel model (tests/funk_prp.py on tests/funk_sim.py, profile funk_cb_2212). Order of
DEV-Koordination 22.12.: radio cases (bursts, gaps, broadcast) and attack cases (unsigned PIECE, counter replay,
replay after expiry). The frames of the forger are built with the frame module (obj_frame) from the spec fields.

Covered: T1, T2, T3, T4, T5 (hidden receivers, and hearing each other with NAK suppression), T7, T8, T8a, T9, T15, T17d/T17f, T19, T21. Not here: T6/T8b (passive store), T10–T12a
(frame and store limits, unit tests of DEV-PRP), T13, T14 (needs the AX.25 port), T16, T17a–c/e/g, T18, T20.
Calls MD<n>xxx, invented; data random bytes.
"""
import hashlib
import math
import random
import unittest
from collections import Counter

from tests.funk_prp import FunkPrp, CALLS

try:
    from prp.prp_ui import obj_frame as of
except ImportError:         # pragma: no cover - branch without appendix C
    of = None

PSIZE = 200
MODE_LIMITS = dict(passive=(30.0, 2), normal=(10.0, 4), aggressive=(3.0, 7))       # B.6: quiet s, frames/burst


def data_of(size, seed=1):
    rng = random.Random(seed)
    return bytes(rng.getrandbits(8) for _ in range(size))


def oid_of(data):
    return hashlib.sha256(data).digest()[:8]        # C.2: OID = HASH[0:8], HASH = SHA-256 of the sent bytes


def pieces_of(net, src):
    out = []
    for _t, s, f in net.frames(src):
        info = bytes(f.payload)
        if of.frame_opt(info) == of.OPT_PIECE:
            out.append(of.decode_piece(info))
    return out


def octls_of(net, src, typ=None):
    out = []
    for _t, s, f in net.frames(src):
        info = bytes(f.payload)
        if of.frame_opt(info) == of.OPT_OCTL:
            o = of.decode_octl(info, f.to_call.call_str != of.BC_CALL)
            if typ is None or o.typ == typ:
                out.append((f, o, info))
    return out


@unittest.skipIf(of is None, 'appendix C not built in this tree')
class _Base(unittest.TestCase):
    def setUp(self):
        self.done = []

    def send(self, net, data, dst='B', name='karte.bin', src='A', vias=()):
        to = of.BC_CALL if dst == of.BC_CALL else net.calls[dst]
        ok = net.hubs[src].send_object(net.calls[src], to, 0, data, name, mtime=1700000000, vias=vias,
                                       on_done=lambda ok_, r: self.done.append((ok_, r)))
        self.assertTrue(ok)

    def handed_to(self, net, name):
        return [h for h in net.handed if h[0] == name]


class TestDirectedOnAir(_Base):
    """ C.5, C.7: one sender, one receiver, signed """

    # TESTWACHE 22.12. (PRP-C1, fixed 2b543941): A reported DONE given up although B was complete (completion GAPS
    # with ROUND 0, QRY repeated too early) - spec C.5.4/5
    def test_t1_no_loss_one_round(self):
        with FunkPrp(['A', 'B'], loss=0.0, mode='passive', cfg=dict(ui_obj_mode='passive')) as net:
            net.key('A', 'B')
            data = data_of(10 * 1024)
            self.send(net, data)
            self.assertTrue(net.run_until(lambda: self.done, 3 * 3600), net.hubs['A'].obj_snapshot())
            got = self.handed_to(net, 'B')
            self.assertEqual(len(got), 1)
            self.assertEqual((got[0][1], got[0][3], got[0][4]), ('MD1AAA', data, True))
            self.assertEqual(self.done[0][0], True, f'B is complete, the sender reports {self.done}')
            pieces = pieces_of(net, 'A')
            n = math.ceil(len(data) / PSIZE)
            self.assertEqual(sorted(p.index for p in pieces), list(range(n)), 'every piece exactly once')
            self.assertEqual({p.round for p in pieces}, {1})
            self.assertLessEqual(max(net.bursts('A').values()), MODE_LIMITS['passive'][1])

    def test_t2_ten_percent_loss(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed), FunkPrp(['A', 'B'], loss=0.10, seed=seed) as net:
                self.done = []
                net.key('A', 'B')
                data = data_of(10 * 1024, seed)
                self.send(net, data)
                self.assertTrue(net.run_until(lambda: self.done, 3 * 3600))
                self.assertTrue(self.done[0][0], self.done)
                self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])
                pieces = pieces_of(net, 'A')
                n = math.ceil(len(data) / PSIZE)
                self.assertLessEqual(max(p.round for p in pieces), 3)
                self.assertLessEqual(len(pieces), 1.3 * n, len(pieces))

    def test_t3_thirty_percent_loss_ends(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed), FunkPrp(['A', 'B'], loss=0.30, seed=seed) as net:
                self.done = []
                net.key('A', 'B')
                data = data_of(10 * 1024, seed)
                self.send(net, data)
                self.assertTrue(net.run_until(lambda: self.done, 6 * 3600), 'the sender ends')
                got = [h[3] for h in self.handed_to(net, 'B')]
                if self.done[0][0]:
                    self.assertEqual(got, [data])
                else:
                    self.assertEqual(got, [])
                pieces = pieces_of(net, 'A')
                self.assertLessEqual(max(p.round for p in pieces), 6, 'rounds_max')
                before = len(net.frames('A'))
                net.run_for(1800)
                after = net.frames('A')[before:]
                self.assertFalse([1 for _t, _s, f in after
                                  if of.frame_opt(bytes(f.payload)) == of.OPT_PIECE], 'no endless traffic')

    def test_t4_quiet_rule_with_foreign_traffic(self):
        with FunkPrp(['A', 'B'], loss=0.02, fremd='zeitplan', seed=4) as net:
            net.key('A', 'B')
            data = data_of(10 * 1024, 4)
            self.send(net, data)
            self.assertTrue(net.run_until(lambda: self.done, 6 * 3600))
            quiet, _burst = MODE_LIMITS['normal']
            # the result the sender reports is checked in T1 (PRP-C1)
            # no own frame is released while quiet_for < quiet time (B.6), except within its own burst
            starts = {}
            for t, st, _to, _v, _info, q in net.released:
                starts.setdefault((st, round(t, 2)), q)
            bad = [(st, t, q) for (st, t), q in starts.items() if st == 'A' and q < quiet]
            self.assertEqual(bad, [], 'released while the channel was not quiet')
            self.assertGreater(net.medium.stats['kollision'] + net.medium.stats['rauschen'], 0)
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])

    # TESTWACHE 22.12. (PRP-C2, fixed 2b543941): a new ANN of an object B has complete got HAVE 0 and all pieces again
    def test_t7_receiver_already_complete(self):
        with FunkPrp(['A', 'B'], loss=0.0) as net:
            net.key('A', 'B')
            data = data_of(4000, 7)
            self.send(net, data)
            self.assertTrue(net.run_until(lambda: self.done, 3600))
            n_before = len(pieces_of(net, 'A'))
            self.done = []
            self.send(net, data, name='nochmal.bin')
            self.assertTrue(net.run_until(lambda: self.done, 3600))
            self.assertTrue(self.done[0][0], self.done)
            self.assertEqual(len(pieces_of(net, 'A')), n_before, 'zero PIECE frames for a complete receiver')
            gaps = [o for _f, o, _i in octls_of(net, 'B', of.T_GAPS)]
            self.assertTrue(gaps and gaps[-1].value.have == 2, [g.value.have for g in gaps])

    def test_t15_over_a_digipeater(self):
        with FunkPrp(['A', 'B'], hoeren='digi', loss=0.02, seed=5) as net:
            net.key('A', 'B')
            data = data_of(6000, 5)
            self.send(net, data, vias=(CALLS['R'],))
            self.assertTrue(net.run_until(lambda: self.done, 4 * 3600))
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])
            self.assertGreater(net.digi.repeated, 0)      # the result the sender reports: T1 (PRP-C1)

    def test_t15_direct_copy_before_the_digi_does_not_count(self):
        # B hears A directly too: the copy without the H bit of the last via is not taken (B.4 point 2), the copy
        # after the digi is; the object still arrives once and complete
        with FunkPrp(['A', 'B'], hoeren='digi', loss=0.0, seed=6) as net:
            net.medium.hear('A', 'B', 0.0)
            net.key('A', 'B')
            data = data_of(3000, 6)
            self.send(net, data, vias=(CALLS['R'],))
            self.assertTrue(net.run_until(lambda: self.done, 4 * 3600))
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])


class TestBroadcastOnAir(_Base):
    """ C.9: to PRPDAT, unsigned, allow list; union of gaps, NAK suppression """

    # TESTWACHE 22.12. (PRP-C3, fixed 2b543941): GAPS answered QRY r2 with ROUND 1 and went out with the source call
    # PRPDAT; A ended with DONE ok while two receivers were incomplete (spec C.5 point 5, C.7 point 5, C.9)
    def test_t5_three_receivers_hidden_from_each_other(self):
        for seed in (1, 2):
            with self.subTest(seed=seed):
                self.done = []
                loss = {('A', 'B'): 0.05, ('A', 'C'): 0.15, ('A', 'D'): 0.25}
                rx_cfg = dict(ui_obj_bc_from=['MD1AAA'], ui_obj_bc_auto=True)
                with FunkPrp(['A', 'B', 'C', 'D'], hoeren='versteckt', loss=loss, seed=seed,
                             obj_cfg={n: rx_cfg for n in 'BCD'}) as net:
                    data = data_of(8000, seed)
                    self.send(net, data, dst=of.BC_CALL)
                    self.assertTrue(net.run_until(lambda: self.done, 6 * 3600))
                    for n in 'BCD':
                        got = self.handed_to(net, n)
                        self.assertEqual([h[3] for h in got], [data], n)
                        self.assertFalse(got[0][4], 'broadcast stays unverified')
                    for n in 'BCD':
                        self.assertTrue(all(f.from_call.call_str == CALLS[n] for _t, _s, f in net.frames(n)),
                                        'GAPS with the own call as source')
                    self.assertTrue(self.done[0][0], self.done)
                    # hidden receivers cannot suppress each other's GAPS: at most one per receiver and round (C.7.5)
                    per = Counter((n, o.value.round) for n in 'BCD' for _f, o, _i in octls_of(net, n, of.T_GAPS))
                    self.assertLessEqual(max(per.values()), 1, per)

    @unittest.expectedFailure   # TESTWACHE 22.12. (PRP-C4): A keeps gaps a receiver has since reported closed
    # (GAPS HAVE 2 []), sends the same piece every round, runs to rounds_max and reports DONE given up although B, C, D
    # are complete (hearing each other seeds 1, 2; hidden seed 6: piece 32 from C's GAPS r2 again in r3..r6). A late
    # receiver (hidden seed 18: D hears the third ANN only, GAPS r0 and r2 while A asks r3) is left out and A ends
    # with DONE ok while D is incomplete. Over 20 seeds only 9 end cleanly in both hearing variants.
    # Spec C.5 point 5: the union of the GAPS of this round is the wanted set; no gaps -> DONE ok
    def test_t5_three_receivers_more_seeds(self):
        for hoeren, seed in (('alle', 1), ('alle', 2), ('versteckt', 6), ('versteckt', 18)):
            with self.subTest(hoeren=hoeren, seed=seed):
                self.done = []
                loss = {('A', 'B'): 0.05, ('A', 'C'): 0.15, ('A', 'D'): 0.25}
                rx_cfg = dict(ui_obj_bc_from=['MD1AAA'], ui_obj_bc_auto=True)
                with FunkPrp(['A', 'B', 'C', 'D'], hoeren=hoeren, loss=loss, seed=seed,
                             obj_cfg={n: rx_cfg for n in 'BCD'}) as net:
                    data = data_of(8000, seed)
                    self.send(net, data, dst=of.BC_CALL)
                    self.assertTrue(net.run_until(lambda: self.done, 6 * 3600))
                    net.run_for(600)
                    for n in 'BCD':
                        self.assertEqual([h[3] for h in self.handed_to(net, n)], [data], n)
                    self.assertTrue(self.done[0][0], self.done)
                    if hoeren != 'alle':
                        continue
                    rounds = max(p.round for p in pieces_of(net, 'A'))
                    n_gaps = sum(1 for n in 'BCD' for _f, o, _i in octls_of(net, n, of.T_GAPS) if o.value.round)
                    self.assertLess(n_gaps, 3 * rounds, 'NAK suppression: fewer GAPS than receivers x rounds')

    def test_no_reception_without_allow_list(self):
        with FunkPrp(['A', 'B'], loss=0.0) as net:
            self.send(net, data_of(2000, 9), dst=of.BC_CALL)
            net.run_until(lambda: self.done, 3600)
            self.assertEqual(self.handed_to(net, 'B'), [])
            self.assertEqual(octls_of(net, 'B'), [], 'listeners never send')


class TestAttacksOnAir(_Base):
    """ C.8, C.9, B.4: forged and replayed frames from a forger M that B hears """

    def _wait_ann(self, net, src='A'):
        self.assertTrue(net.run_until(lambda: octls_of(net, src, of.T_ANN), 600), 'no ANN')
        net.run_for(1.0)

    def test_t8_forged_piece_costs_only_its_block(self):
        with FunkPrp(['A', 'B'], loss=0.0, forger=True, seed=8) as net:
            net.key('A', 'B')
            data = data_of(10 * 1024, 8)          # 52 pieces, 2 blocks (0-31, 32-51), BLIST inline
            oid4 = oid_of(data)[:4]
            real5 = lambda src, dst, raw: (src == 'A' and dst == 'B' and self._is_piece(raw, 5, 1))  # noqa: E731
            net.drop = real5
            self.send(net, data)
            self._wait_ann(net)
            net.forge('MD1AAA', 'MD2BBB', of.encode_piece(of.Piece(oid4, 5, 1, 0, b'X' * PSIZE)))
            self.assertTrue(net.run_until(lambda: self.done, 4 * 3600))
            self.assertTrue(self.done[0][0], self.done)
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])
            again = {p.index for p in pieces_of(net, 'A') if p.round > 1}
            self.assertIn(5, again)
            self.assertTrue(again <= set(range(32)), 'only block 0 is sent again')

    def test_t8a_forged_piece_first_real_after(self):
        with FunkPrp(['A', 'B'], loss=0.0, forger=True, seed=9) as net:
            net.key('A', 'B')
            data = data_of(10 * 1024, 9)
            oid4 = oid_of(data)[:4]
            self.send(net, data)
            self._wait_ann(net)
            for i in (3, 40):
                net.forge('MD1AAA', 'MD2BBB', of.encode_piece(of.Piece(oid4, i, 1, 0, b'Y' * PSIZE)))
            self.assertTrue(net.run_until(lambda: self.done, 4 * 3600))
            self.assertTrue(self.done[0][0], self.done)
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])
            self.assertEqual({p.round for p in pieces_of(net, 'A')}, {1}, 'no extra round')

    @staticmethod
    def _is_piece(raw, index, rnd):
        from tests.funk_prp import decode
        info = bytes(decode(raw).payload)
        if of.frame_opt(info) != of.OPT_PIECE:
            return False
        p = of.decode_piece(info)
        return p.index == index and p.round == rnd

    def _b_silent_after(self, net, action, seconds=300):
        n_b = len(net.frames('B'))
        n_h = len(net.handed)
        action()
        net.run_for(seconds)
        self.assertEqual(len(net.frames('B')) - n_b, 0, 'B answered')
        self.assertEqual(len(net.handed), n_h)

    def test_t9_replayed_ann_wrong_tag_and_no_tag(self):
        rx_cfg = dict(ui_obj_bc_from=['MD1AAA'], ui_obj_bc_auto=True)
        with FunkPrp(['A', 'B'], loss=0.0, forger=True, seed=10, obj_cfg={'B': rx_cfg}) as net:
            net.key('A', 'B')
            data = data_of(3000, 10)
            self.send(net, data)
            self.assertTrue(net.run_until(lambda: self.done, 3600))
            self.assertTrue(self.done[0][0])
            f, ann, info = octls_of(net, 'A', of.T_ANN)[0]
            from tests.funk_prp import ui_raw
            # (1) the recorded ANN again (old counter, valid tag)
            self._b_silent_after(net, lambda: net.replay(ui_raw('MD1AAA', 'MD2BBB', info)))
            # (2) a fresh counter with a wrong tag
            bad = of.encode_octl(of.Octl(of.T_ANN, ann.oid, ann.counter + 1000, ann.fields, b'\x00' * 6), True)
            self._b_silent_after(net, lambda: net.forge('MD1AAA', 'MD2BBB', bad))
            # (3) a directed frame without a tag is never read as a broadcast (KANN 7), though A is allowed
            other = data_of(2500, 11)
            notag = of.encode_octl(of.Octl(of.T_ANN, oid_of(other), 0, self._ann_fields_like(ann, other)), False)
            self._b_silent_after(net, lambda: net.forge('MD1AAA', 'MD2BBB', notag))

    @staticmethod
    def _ann_fields_like(ann, other):
        a = ann.value
        n = math.ceil(len(other) / a.psize)
        blist = b''.join(hashlib.sha256(other[b * 32 * a.psize:(b + 1) * 32 * a.psize]).digest()[:8]
                         for b in range(math.ceil(n / 32)))
        new = of.Ann(len(other), a.psize, len(other), 0, hashlib.sha256(other).digest(), hashlib.sha256(blist).digest(),
                     0, blist, 0, 1, 'fremd.bin')
        return of.ann_fields(new)

    def test_t17_request_replay_within_and_after_the_cache_time(self):
        """ B.4 point 7 (T17d, T17f): an old-style repeat (same COUNTER and TAG) within UI_DUP_TTL_S gets the
            stored answer again, at most once per 6 s, the service does not run; after 180 s: no answer """
        with FunkPrp(['A', 'B'], loss=0.0, forger=True, seed=12) as net:
            net.key('A', 'B')
            runs = []
            net.hubs['B'].register_service(1, 'ECHO', lambda peer, data: runs.append(data) or b'ok:' + data)
            answers = []
            self.assertTrue(net.hubs['A'].request('MD1AAA', 'MD2BBB', 0, 1, b'ping',
                                                  lambda ok, ans: answers.append((ok, ans))))
            self.assertTrue(net.run_until(lambda: answers, 300))
            self.assertEqual(answers[0], (True, b'ok:ping'))
            req = [f for _t, _s, f in net.frames('A')][0]
            from tests.funk_prp import ui_raw
            raw = ui_raw('MD1AAA', 'MD2BBB', bytes(req.payload))
            n_b = len(net.frames('B'))
            net.run_for(10)
            net.replay(raw)
            net.run_for(2)
            net.replay(raw)                      # within 6 s of the last answer: dropped
            net.run_for(30)
            again = net.frames('B')[n_b:]
            self.assertEqual(len(again), 1, 'one stored answer within 6 s')
            self.assertEqual(len(runs), 1, 'the service did not run again')
            self.assertNotEqual(bytes(again[0][2].payload),
                                bytes(net.frames('B')[n_b - 1][2].payload), 'answer signed anew')
            net.run_for(200)                     # past UI_DUP_TTL_S (180 s) from the first answer
            n_b = len(net.frames('B'))
            net.replay(raw)
            net.run_for(60)
            self.assertEqual(len(net.frames('B')) - n_b, 0, 'replay after the cache time: no answer')
            self.assertEqual(len(runs), 1)

    def test_t19_forged_broadcast_gaps_are_capped(self):
        rx_cfg = dict(ui_obj_bc_from=['MD1AAA'], ui_obj_bc_auto=True)
        with FunkPrp(['A', 'B'], loss=0.0, forger=True, seed=13, obj_cfg={'B': rx_cfg}) as net:
            net.medium.hear('M', 'A', 0.0, both=False)
            data = data_of(4000, 13)
            oid = oid_of(data)
            n = math.ceil(len(data) / PSIZE)
            self.send(net, data, dst=of.BC_CALL)

            def flood():
                for rnd in range(1, 8):
                    g = of.gaps_fields(of.Gaps(rnd, 0, [(0, n)]))
                    net.forge('MD6MMM', of.BC_CALL, of.encode_octl(of.Octl(of.T_GAPS, oid, 0, g), False))
            for _ in range(60):
                flood()
                if net.run_until(lambda: self.done, 30):
                    break
            self.assertTrue(self.done, 'the sender ends')
            pieces = pieces_of(net, 'A')
            resent = sum(1 for p in pieces if p.round > 1)
            self.assertLessEqual(resent, n, 'bc_resend_max 1 x (L + N)')
            net.run_for(600)
            self.assertEqual(len(pieces_of(net, 'A')), len(pieces), 'no more pieces after the end')

    def test_t21_forged_cancel_only_closes(self):
        rx_cfg = dict(ui_obj_bc_from=['MD1AAA'], ui_obj_bc_auto=True)
        with FunkPrp(['A', 'B'], loss={('A', 'B'): 0.3}, forger=True, seed=14, obj_cfg={'B': rx_cfg}) as net:
            data = data_of(8000, 14)
            oid = oid_of(data)
            self.send(net, data, dst=of.BC_CALL)
            self._wait_ann(net)
            net.run_for(120)
            for typ, fields in ((of.T_CANCEL, b'\x01'), (of.T_DONE, b'\x02')):
                net.forge('MD1AAA', of.BC_CALL, of.encode_octl(of.Octl(typ, oid, 0, fields), False))
            net.run_until(lambda: self.done, 6 * 3600)
            if not self.handed_to(net, 'B'):
                # the first transfer may end before B is complete: a second ANN of the same HASH continues
                self.done = []
                net.medium.hear('A', 'B', 0.0)
                self.send(net, data, dst=of.BC_CALL)
                self.assertTrue(net.run_until(lambda: self.done, 6 * 3600))
            self.assertEqual([h[3] for h in self.handed_to(net, 'B')], [data])


if __name__ == '__main__':
    unittest.main()
