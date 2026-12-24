"""
PRIO 76, spec appendix C: PRP object flow tests, part 1 (hubs on one simulated channel, virtual clock;
base and helpers in prp_ui_obj_util.py). The flow tests are split by run time only, not by topic.
"""
import unittest

from prp.prp_ui import obj_frame as of
from prp.prp_ui import obj_send
from prp.prp_ui.ui_sig import TAG_LEN
from tests.prp_ui_obj_util import KEY2, A, B, C, _data, ObjFlowBase


class ObjFlowTest1(ObjFlowBase):
    def test_t8b_poisoned_passive_store(self):
        """ listener keeps forged blocks (forged unsigned ANN of the same HASH); signed transfer repairs """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(3000, seed=11)
        ann, body, _bl = obj_send.prepare(data, 200)
        fake = bytes(len(body))
        fblist = of.make_blist(fake, 200)
        fann = of.Ann(ann.size, 200, ann.orig, 0, ann.hash, of.sha256(fblist), 0, fblist, 0, 1, 'x')
        tag = b'\0' * TAG_LEN
        net.inject.append(('x', A, 'MD8OTH', of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 1,
                                                                    of.ann_fields(fann), tag), True)))
        for i in range(fann.n):
            net.inject.append(('x', A, 'MD8OTH', of.encode_piece(of.Piece(ann.hash[:4], i, 1, 0,
                                                                          fake[i * 200:(i + 1) * 200]))))
        net.run(10)
        self.assertTrue(net.hubs['c']._obj_store.get(ann.hash).kept)
        self._send(net, data, dst='c')
        net.run(900)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def test_forged_heard_ann_other_blhash_does_not_lock(self):
        """ PLAN-PROTOKOLL>PRP-10 MUSS 1 (a): heard ANN with another BLHASH (L > 0), then the signed transfer """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(60 * 1024, seed=21)
        ann, _body, _bl = obj_send.prepare(data, 200)
        self.assertGreater(ann.l, 0)
        fblist = bytes(len(_bl))
        self._forged_heard_ann(net, ann, blhash=of.sha256(fblist))
        self.assertEqual(len(net.hubs['c']._obj_rx.open_objects()), 1)
        self._send(net, data, dst='c')
        net.run(6000)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def test_t21_forged_done_keeps_blocks(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=13)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_PIECE and of.decode_piece(info).index >= 40
        self._send(net, data, dst=of.BC_CALL)
        net.run(200)
        store = net.hubs['b']._obj_store.get(of.sha256(data))
        before = set(store.checked)
        self.assertTrue(before)
        done = of.encode_octl(of.Octl(of.T_DONE, store.hash[:8], 0, bytes((of.DONE_GIVEN_UP,))), False)
        net.hubs['b'].rx(0, net._conf(A, of.BC_CALL, done))
        net.hubs['b'].process()
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])
        self.assertEqual(store.checked, before)

    def test_t12_store_full_refuses(self):
        net = self.net(budget=2000)
        net.key('a', 'b')
        self._send(net, _data(5000, seed=14))
        net.run(300)
        self.assertEqual(net.handed, [])
        self.assertEqual(net.sent('b'), [])
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])

    def test_t20_forged_far_qry_moves_only_first_step(self):
        """ C.9 (spec bc918fbb, PRP-C4 b): a receiver without a GAPS of ROUND > 0 yet takes the ROUND of the next
        QRY it hears, also a far one (late receiver). A forged far QRY moves only this first step: repeats and
        further jumps are not taken, the receiver answers at most once for it """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=16)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_PIECE and of.decode_piece(info).index >= 40
        self._send(net, data, dst=of.BC_CALL)
        net.run(120)
        net.hubs['a']._obj_tx._tx.clear()
        net.log.clear()
        o = net.hubs['b']._obj_rx.open_objects()[0]
        for rnd in (7, 7, 7, 0):
            q = of.encode_octl(of.Octl(of.T_QRY, o.ann.hash[:8], 0, bytes((rnd,))), False)
            net.inject.append(('x', A, of.BC_CALL, q))
        net.run(120)
        gaps = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertLessEqual(gaps.count(7), 1, gaps)
        self.assertLessEqual(len(gaps), 2, gaps)
        for rnd in (30, 60):                                    # after the first step: only current or next
            q = of.encode_octl(of.Octl(of.T_QRY, o.ann.hash[:8], 0, bytes((rnd,))), False)
            net.inject.append(('x', A, of.BC_CALL, q))
        net.run(120)
        gaps = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertNotIn(30, gaps)
        self.assertNotIn(60, gaps)

    def test_t19_forged_broadcast_gaps_capped(self):
        net = self.net(names={'a': A}, ui_obj_bc_resend=1.0)
        data = _data(2000, seed=17)
        self._send(net, data, dst=of.BC_CALL)
        for _ in range(40):
            net.run(10)
            t = net.hubs['a']._obj_tx._tx
            if not t:
                break
            g = of.gaps_fields(of.Gaps(t[0].round if t[0].state != 'ann' else 0, 0, [(0, 11)]))
            net.hubs['a'].rx(0, net._conf('MD9EVL', of.BC_CALL, of.encode_octl(
                of.Octl(of.T_GAPS, t[0].oid, 0, g, b'', True), False)))
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])
        self.assertLessEqual(len(self._pieces(net)), 11 + 11)

    def test_c1_directed_have_all_ends_ok_in_any_state(self):
        """ PRP-C1: a signed HAVE=2 of the peer ends the transfer ok, whatever round it names """
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024, seed=32)
        self._send(net, data)
        net.run(4)
        t = net.hubs['a']._obj_tx._tx[0]
        net.hubs['a']._obj_tx.on_gaps(B, t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=True)
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_c4b_forged_round0_gaps_given_up_no_hang(self):
        """ known limit (spec bc918fbb): a forged GAPS r0 under a foreign call in round 3 keeps the broadcast open
        for that 'late receiver': at most 3 QRY without answer, then DONE given up - it never hangs """
        def drop(src, dst, info):
            return src == 'a' and dst == 'b' and of.frame_opt(info) == of.OPT_PIECE and \
                of.decode_piece(info).index == 7 and of.decode_piece(info).round < 3
        net = self._c4_net(drop)
        data = _data(5000, seed=44)
        self._send(net, data, dst=of.BC_CALL)
        injected = None
        for _ in range(400):
            net.run(5)
            t = net.hubs['a']._obj_tx._tx
            if not t:
                break
            if injected is None and t[0].round >= 3 and t[0].state == 'qry':
                g = of.gaps_fields(of.Gaps(0, 0, [(3, 1)]))
                net.hubs['a'].rx(0, net._conf('MD9EVL', of.BC_CALL, of.encode_octl(
                    of.Octl(of.T_GAPS, t[0].oid, 0, g, b'', True), False)))
                injected = t[0].round
        self.assertIsNotNone(injected)
        self.assertEqual(self.done, [(False, of.DONE_GIVEN_UP)])
        qry_after = [r for r in self._c4_qry_rounds(net) if r > injected]
        self.assertLessEqual(len([r for r in qry_after if r > max(p.round for p in self._pieces(net))]), 3, qry_after)


if __name__ == '__main__':
    unittest.main()
