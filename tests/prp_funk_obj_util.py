"""
Shared parts of the radio channel protocol tests of PRP appendix C (test_proto_funk_prp_obj*.py): test
data, what was on the air, the test base and the broadcast cases. Split out 24.12. so no test module runs
longer than a suite block allows.
"""
import hashlib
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


class _BroadcastBase(_Base):
    """ C.9 broadcast cases, one test per seed in test_proto_funk_prp_obj_bc<n>.py """

    # TESTWACHE 22.12. (PRP-C3, fixed 2b543941): GAPS answered QRY r2 with ROUND 1 and went out with the source call
    # PRPDAT; A ended with DONE ok while two receivers were incomplete (spec C.5 point 5, C.7 point 5, C.9)
    def _hidden_from_each_other(self, seed):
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

    # (GAPS HAVE 2 []), sends the same piece every round, runs to rounds_max and reports DONE given up although B, C, D
    # are complete (hearing each other seeds 1, 2; hidden seed 6: piece 32 from C's GAPS r2 again in r3..r6). A late
    # receiver (hidden seed 18: D hears the third ANN only, GAPS r0 and r2 while A asks r3) is left out and A ends
    # with DONE ok while D is incomplete. Over 20 seeds only 9 end cleanly in both hearing variants.
    # Spec C.5 point 5: the union of the GAPS of this round is the wanted set; no gaps -> DONE ok
    def _more_seeds(self, hoeren, seed):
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
                return
            rounds = max(p.round for p in pieces_of(net, 'A'))
            n_gaps = sum(1 for n in 'BCD' for _f, o, _i in octls_of(net, n, of.T_GAPS) if o.value.round)
            self.assertLess(n_gaps, 3 * rounds, 'NAK suppression: fewer GAPS than receivers x rounds')
