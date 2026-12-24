"""
PRIO 76, spec appendix C: PRP object flow tests, part 3 (hubs on one simulated channel, virtual clock;
base and helpers in prp_ui_obj_util.py). The flow tests are split by run time only, not by topic.
"""
import unittest
from unittest import mock

from prp.prp_ui import obj_frame as of
from prp.prp_ui import obj_send
from tests.prp_ui_obj_util import KEY2, A, B, C, _data, ObjFlowBase


class ObjFlowTest3(ObjFlowBase):
    def test_s1_unencodable_ann_refused_sender_stays_free(self):
        """ S1: an object whose ANN cannot be encoded is refused at once; it does not stay in the sender
        (busy for good) and tick() goes on; the next object to that peer goes through """
        net = self.net()
        net.key('a', 'b')
        real = obj_send.prepare

        def too_many_list_pieces(*a, **kw):
            ann, body, blist = real(*a, **kw)
            ann.l = 256                                     # what a too large object at PSIZE 32 needed
            return ann, body, blist
        with mock.patch.object(obj_send, 'prepare', too_many_list_pieces), self.assertLogs(level='WARNING') as logs:
            self.assertFalse(self._send(net, _data(3000, seed=31)))
        self.assertTrue(any('ANN not possible' in r for r in logs.output), logs.output)
        self.assertFalse(net.hubs['a']._obj_tx.busy(0, net.calls['b']))
        net.run(30)                                         # tick() must not raise
        data = _data(3000, seed=32)
        self.assertTrue(self._send(net, data))
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_list_pieces_object(self):
        """ NB > 8: BLIST in list pieces (psize 32, 10 KiB -> 320 pieces, 10 blocks, L 3) """
        net = self.net(ui_obj_psize=32)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=3)
        self._send(net, data)
        net.run(3000)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertIn(0, {p.index for p in self._pieces(net)})

    def test_compressed_object(self):
        net = self.net()
        net.key('a', 'b')
        data = b'PoPT packet radio ' * 600
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[3] for h in net.handed], [data])
        ann = of.decode_octl(net.sent('a', of.OPT_OCTL, of.T_ANN)[0], True).value
        self.assertEqual(ann.comp, of.COMP_LZHUF)
        self.assertEqual(ann.orig, len(data))

    def test_t7_receiver_already_complete(self):
        """ the object is complete in B's store (hand-over held back): GAPS HAVE=2 on ANN, DONE, no piece """
        net = self.net()
        net.key('a', 'b')
        net.hubs['b']._handover = lambda *a: False
        data = _data(3000, seed=5)
        self._send(net, data)
        net.run(600)
        self.assertTrue(net.hubs['b']._obj_store.get(of.sha256(data)).done)
        net.log.clear()
        self.done.clear()
        self._send(net, data)
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual(self._pieces(net), [])

    def test_t8a_forged_piece_first(self):
        """ the forged piece arrives first, the real one after: 2 candidates, block checks, no extra round """
        net = self.net(names={'a': A, 'b': B, 'x': 'MD9EVL'})
        net.key('a', 'b')
        data = _data(3000, seed=6)
        forged = []

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                if p.index == 3 and not forged:
                    forged.append(1)
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
            return False
        net.drop = drop
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertEqual({p.round for p in self._pieces(net)}, {1})

    def test_forged_heard_ann_other_size_does_not_lock(self):
        """ PLAN-PROTOKOLL>PRP-10 MUSS 1 (b): heard ANN with SIZE + 400, then the signed transfer """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True)
        net.key('a', 'c', KEY2)
        data = _data(3000, seed=22)
        ann, _body, _bl = obj_send.prepare(data, 200)
        big = of.make_blist(bytes(ann.size + 400), 200)
        self._forged_heard_ann(net, ann, size=ann.size + 400, orig=ann.size + 400, blist=big,
                               blhash=of.sha256(big))
        self._send(net, data, dst='c')
        net.run(900)
        self.assertEqual([(h[0], h[3]) for h in net.handed], [('c', data)])

    def test_heard_object_then_broadcast_of_allow_list(self):
        """ C.9: a broadcast ANN of an allowed sender turns a heard (listener) object into a broadcast object """
        net = self.net(names={'a': A, 'c': C}, ui_obj_passive=True, ui_obj_bc_from=['MD1ABC'],
                       ui_obj_bc_auto=True)
        data = _data(3000, seed=23)
        ann, _body, _bl = obj_send.prepare(data, 200)
        self._forged_heard_ann(net, ann)
        self.assertEqual(net.hubs['c']._obj_rx.open_objects()[0].kind, 'listener')
        self._send(net, data, dst=of.BC_CALL)
        net.run(900)
        self.assertEqual([(h[0], h[3], h[4]) for h in net.handed], [('c', data, False)])

    def test_c3_broadcast_qry_lost_gaps_follow(self):
        """ PRP-C3 a: B hears no QRY and not the flagged last piece; its GAPS follow the round's pieces, with the
        round of the pieces """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)

        def drop(src, dst, info):
            if src != 'a' or dst != 'b':
                return False
            if of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.round == 1 and (p.index == 4 or p.last)
            return of.decode_octl(info, False).typ == of.T_QRY
        net.drop = drop
        data = _data(3000, seed=37)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1500)
        self.assertEqual([h[3] for h in net.handed], [data])
        rounds = [of.decode_octl(i, False).value.round for i in net.sent('b', of.OPT_OCTL, of.T_GAPS)]
        self.assertIn(1, rounds)
        last = max(p.index for p in self._pieces(net) if p.round == 1)
        self.assertEqual({p.index for p in self._pieces(net) if p.round == 2}, {4, last})

    def test_c3_pieces_before_lost_ann_kept(self):
        """ B misses the first ANN: its round-1 pieces count once the ANN comes again (round 2) """
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        seen = []

        def drop(src, dst, info):
            if src != 'a':
                return False
            if of.frame_opt(info) == of.OPT_PIECE:
                p = of.decode_piece(info)
                return dst == 'c' and p.round == 1 and p.index == 3
            if dst == 'b' and of.decode_octl(info, False).typ == of.T_ANN and not seen:
                seen.append(1)
                return True
            return False
        net.drop = drop
        data = _data(5000, seed=38)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1500)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertTrue(all(h[3] == data for h in net.handed))
        self.assertEqual({p.index for p in self._pieces(net) if p.round >= 2}, {3}, 'B needed no resend')

    def test_c3_early_pieces_only_from_allow_list(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_auto=True)
        net.drop = lambda src, dst, info: of.frame_opt(info) == of.OPT_OCTL
        self._send(net, _data(3000, seed=39), dst=of.BC_CALL)
        net.run(300)
        self.assertEqual(net.hubs['b']._obj_rx._early, {})

    def test_c3_silent_receiver_keeps_its_wants(self):
        """ C's GAPS of round 2 is lost: its pieces of round 2's GAPS go out again in round 3 """
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)

        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round in (1, 2)
            if src == 'c' and dst == 'a' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round == 2
            return False
        net.drop = drop
        data = _data(5000, seed=40)
        self._send(net, data, dst=of.BC_CALL)
        net.run(2400)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertEqual({p.index for p in self._pieces(net) if p.round == 3}, {5})
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_snapshot_plain(self):
        net = self.net()
        net.key('a', 'b')
        self._send(net, _data(2000, seed=20))
        snap = net.hubs['a'].obj_snapshot()
        self.assertEqual(snap['sending'][0]['to'], B)


if __name__ == '__main__':
    unittest.main()
