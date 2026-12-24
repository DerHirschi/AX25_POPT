"""
PRIO 76, spec appendix C: PRP object flow tests, part 2 (hubs on one simulated channel, virtual clock;
base and helpers in prp_ui_obj_util.py). The flow tests are split by run time only, not by topic.
"""
import unittest
from unittest import mock

from fnc.lzhuf import LZHUF_Comp
from prp.prp_ui import obj_frame as of
from prp.prp_ui import obj_send
from prp.prp_ui import obj_recv
from tests.prp_ui_obj_util import KEY2, A, B, C, _data, ObjFlowBase


class ObjFlowTest2(ObjFlowBase):
    def test_t8c_forged_blist_piece(self):
        net = self.net(ui_obj_psize=32)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=9)
        state = {'done': False}

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE and not state['done']:
                p = of.decode_piece(info)
                if p.index == 1:
                    state['done'] = True
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
                    return True
            return False
        net.drop = drop
        self._send(net, data)
        net.run(4000)
        self.assertEqual([h[3] for h in net.handed], [data])

    def test_t6_passive_listener_gets_only_the_rest(self):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_passive=True)
        net.key('a', 'b')
        net.key('a', 'c', KEY2)
        data = _data(10 * 1024, seed=10)
        net.drop = lambda src, dst, info: dst == 'c' and of.frame_opt(info) == of.OPT_PIECE and \
            of.decode_piece(info).index % 2 == 0 and of.decode_piece(info).index < 32
        self._send(net, data)
        net.run(600)
        self.assertEqual([h[0] for h in net.handed], ['b'])           # the listener hands nothing over
        c_store = net.hubs['c']._obj_store.get(of.sha256(data))
        self.assertEqual(c_store.kept, {1})                           # block 1 heard whole, not trusted
        self.assertEqual(c_store.checked, set())
        net.drop = None
        net.log.clear()
        self._send(net, data, dst='c')
        net.run(600)
        self.assertEqual([h[0] for h in net.handed], ['b', 'c'])
        self.assertEqual(net.handed[1][3], data)
        self.assertEqual({p.index for p in self._pieces(net)}, set(range(32)))

    def test_t9_directed_ann_wrong_tag_no_gaps(self):
        net = self.net()
        net.key('a', 'b')
        ann, _b, _bl = obj_send.prepare(_data(500), 200)
        info = of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 5, of.ann_fields(ann), b'\x01' * 6), True)
        net.inject.append(('x', A, B, info))
        net.run(60)
        self.assertEqual(net.sent('b'), [])
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])

    def test_t11_bomb(self):
        """ LZHUF data whose output is larger than ORIG: dropped as bomb, notice, nothing handed over """
        net = self.net()
        net.key('a', 'b')
        big = b'A' * 50000
        body = bytes(LZHUF_Comp().encode(big))
        blist = of.make_blist(body, 200)
        ann = of.Ann(len(body), 200, 1000, of.COMP_LZHUF, of.sha256(body), of.sha256(blist), 0, blist, 0, 1, 'b')
        tx = net.hubs['a']._obj_tx
        with mock.patch.object(obj_send, 'prepare', return_value=(ann, body, blist)):
            self.assertTrue(self._send(net, big[:1000]))
        net.run(600)
        self.assertEqual(net.handed, [])
        self.assertIn('prp_ui_obj_bomb', [n[0] for n in net.notices])
        self.assertIsNotNone(tx)

    def test_t5_broadcast_union_of_gaps(self):
        net = self.net(names={'a': A, 'b': B, 'c': C}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        data = _data(10 * 1024, seed=12)
        net.drop = lambda src, dst, info: src == 'a' and of.frame_opt(info) == of.OPT_PIECE and \
            ((dst == 'b' and of.decode_piece(info).index in (3, 4)) or
             (dst == 'c' and of.decode_piece(info).index == 40)) and of.decode_piece(info).round == 1
        self._send(net, data, dst=of.BC_CALL)
        net.run(1200)
        self.assertEqual(sorted((h[0], h[4]) for h in net.handed), [('b', False), ('c', False)])
        self.assertTrue(all(h[3] == data for h in net.handed))
        round2 = {p.index for p in self._pieces(net) if p.round == 2}
        self.assertEqual(round2, {3, 4, 40})

    def test_t13_gap_beacon(self):
        net = self.net(ui_obj_gap_beacon_s=120)
        net.key('a', 'b')
        data = _data(10 * 1024, seed=15)
        self._send(net, data)
        net.run(16)                                       # ANN, GAPS and some pieces
        net.hubs['a']._obj_tx._tx.clear()                 # the sender falls silent
        net.hubs['a']._planners[0]._low.clear()
        net.log.clear()
        net.run(2000)
        beacons = net.sent('b', of.OPT_OCTL, of.T_GAPS)
        self.assertEqual(len(beacons), obj_recv.BEACONS_MAX)

    def test_directed_without_key_never_broadcast(self):
        """ a directed frame to us without key/tag is never read as broadcast (C.3) """
        net = self.net(ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        ann, _b, _bl = obj_send.prepare(_data(500), 200)
        info = of.encode_octl(of.Octl(of.T_ANN, ann.hash[:8], 0, of.ann_fields(ann)), False)
        net.inject.append(('x', A, B, info))
        net.run(30)
        self.assertEqual(net.hubs['b']._obj_rx.open_objects(), [])

    def test_handover_error_keeps_object(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(2000, seed=19)
        net.hubs['b']._handover = mock.Mock(side_effect=OSError('disk'))
        self._send(net, data)
        net.run(300)
        e = net.hubs['b']._obj_store.get(of.sha256(data))
        self.assertIsNotNone(e)
        self.assertTrue(e.done)

    # -------------------------------------------------------------- TESTWACHE>PRP-4..6 (PRP-C1..C3)
    def test_c1_ann_wait_counts_from_release(self):
        """ PRP-C1: a busy channel holds the ANN in the planner; the answer time starts when it is sent """
        net = self.net()
        net.key('a', 'b')
        net.quiet = 0.0
        data = _data(3000, seed=31)
        self._send(net, data)
        net.run(400)
        self.assertEqual(net.sent('a'), [], 'busy channel: nothing on air')
        self.assertEqual(self.done, [], 'not given up while the ANN waits in the planner')
        net.quiet = 100.0
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual([h[3] for h in net.handed], [data])

    def test_c1_unsigned_have_all_does_not_end_directed(self):
        net = self.net()
        net.key('a', 'b')
        self._send(net, _data(10 * 1024, seed=33))
        net.run(4)
        t = net.hubs['a']._obj_tx._tx[0]
        net.hubs['a']._obj_tx.on_gaps(B, t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=False)
        net.hubs['a']._obj_tx.on_gaps('MD9EVL', t.oid, of.Gaps(9, of.HAVE_ALL, []), directed=True)
        self.assertEqual(self.done, [])

    def test_c2_handed_object_answered_complete(self):
        """ PRP-C2 (T7): an object received and handed over before is answered HAVE=2, no piece again """
        net = self.net()
        net.key('a', 'b')
        data = _data(3000, seed=34)
        self._send(net, data)
        net.run(600)
        self.assertEqual(len(net.handed), 1)
        self.assertTrue(net.hubs['b']._obj_store.was_handed(of.sha256(data)))
        net.log.clear()
        self.done.clear()
        self._send(net, data)
        net.run(600)
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        self.assertEqual(self._pieces(net), [])
        self.assertEqual(len(net.handed), 1, 'not handed over twice')


if __name__ == '__main__':
    unittest.main()
