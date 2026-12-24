"""
PRIO 76, spec appendix C: PRP object flow tests, part 4 (hubs on one simulated channel, virtual clock;
base and helpers in prp_ui_obj_util.py). The flow tests are split by run time only, not by topic.
"""
import unittest
from unittest import mock

from prp.prp_ui import obj_frame as of
from prp.prp_ui import obj_send
from prp.prp_ui import obj_recv
from cfg.logger_config import logger
from tests.prp_ui_obj_util import A, B, _data, ObjFlowBase


class ObjFlowTest4(ObjFlowBase):
    def test_t1_directed_no_loss(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024)
        self.assertTrue(self._send(net, data))
        net.run(600)
        self.assertEqual([h[:5] for h in net.handed], [('b', 'MD1ABC', 'karte.png', data, True)])
        self.assertEqual(self.done, [(True, of.DONE_OK)])
        pieces = self._pieces(net)
        self.assertEqual(len(pieces), len({p.index for p in pieces}))     # no piece twice
        self.assertEqual({p.round for p in pieces}, {1})
        self.assertEqual(net.handed[0][5], 1700000000)

    def test_t2_loss_completes(self):
        net = self.net()
        net.key('a', 'b')
        net.loss = 0.1
        data = _data(10 * 1024, seed=4)
        self._send(net, data)
        net.run(3000)
        self.assertEqual([h[3] for h in net.handed], [data])
        self.assertLessEqual(max(p.round for p in self._pieces(net)), 3)
        self.assertLessEqual(len(self._pieces(net)), 1.3 * 52 + 7)

    def test_t8_forged_piece_only_that_block_again(self):
        net = self.net()
        net.key('a', 'b')
        data = _data(10 * 1024, seed=8)
        state = {'done': False}

        def drop(src, dst, info):
            if src == 'a' and of.frame_opt(info) == of.OPT_PIECE and not state['done']:
                p = of.decode_piece(info)
                if p.index == 40:
                    state['done'] = True
                    bad = of.Piece(p.oid4, p.index, p.round, p.flags, bytes(len(p.data)))
                    net.hubs['b'].rx(0, net._conf(A, B, of.encode_piece(bad)))
                    return True                         # the real one is lost
            return False
        net.drop = drop
        self._send(net, data)
        net.run(1200)
        self.assertEqual([h[3] for h in net.handed], [data])
        round2 = {p.index for p in self._pieces(net) if p.round == 2}
        self.assertEqual(round2, set(range(32, 52)))          # block 1 only (pieces 32..51)

    def test_unsigned_qry_does_not_move_directed_round(self):
        """ PLAN-PROTOKOLL>PRP-10 SOLL 1: unsigned QRY (round 5) on a directed object in round 1; the signed
        QRY of round 2 is still answered """
        net = self.net(ui_obj_bc_from=['MD1ABC'])
        net.key('a', 'b')
        data = _data(3000, seed=24)
        ann, _body, _bl = obj_send.prepare(data, 200)
        rx = net.hubs['b']._obj_rx
        o = obj_recv.RxObj(A, B, 0, (), ann, net.hubs['b']._obj_store.open(ann, A, 'signed'), 'directed',
                           net.clock())
        o.round = 1
        rx._open[(A, ann.hash)] = o
        for rnd in (2, 3, 4, 5):
            rx.on_qry(A, ann.hash[:8], rnd, directed=False)
        self.assertEqual(o.round, 1)
        sent = []
        rx._send_gaps = lambda obj, rnd, force=False: sent.append(rnd)
        rx.on_qry(A, ann.hash[:8], 2, directed=True)
        self.assertEqual(sent, [2])

    def test_broadcast_not_from_allow_list_ignored(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_auto=True)
        self._send(net, _data(2000), dst=of.BC_CALL)
        net.run(300)
        self.assertEqual(net.handed, [])
        self.assertEqual(net.sent('b'), [])

    def test_t18_oid_collision_two_objects(self):
        net = self.net()
        e1 = mock.Mock()
        h1 = b'\x11' * 8 + b'\x01' * 24
        h2 = b'\x11' * 8 + b'\x02' * 24
        rx = net.hubs['b']._obj_rx
        for h in (h1, h2):
            o = obj_recv.RxObj(A, B, 0, (), mock.Mock(hash=h), e1, 'directed', net.clock())
            rx._open[(A, h)] = o
        self.assertEqual(len(rx._objs(A, h1[:8])), 2)

    def test_obj_off_frames_not_taken(self):
        net = self.net(ui_obj_enabled=False)
        info = of.encode_piece(of.Piece(b'abcd', 0, 1, 0, b'x'))
        self.assertFalse(net.hubs['b'].rx(0, net._conf(A, B, info)))
        self.assertFalse(self._send(net, b'x' * 100))

    def test_counter_shared_with_datagrams(self):
        """ T17: OCTL and OPT 40 of one direction share the counter, none dropped as old """
        net = self.net()
        net.key('a', 'b')
        got = []
        net.hubs['b'].register_service(1, 'GPIO', lambda p, d: b'ok')
        self._send(net, _data(2000, seed=18))
        net.hubs['a'].request(A, B, 0, 1, b'q', lambda ok, ans: got.append(ok))
        net.run(600)
        self.assertEqual(got, [True])
        self.assertEqual(len(net.handed), 1)

    def test_c3_broadcast_gaps_with_own_call(self):
        """ PRP-C3 b: broadcast GAPS carry the receiver's own call, never PRPDAT """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        net.drop = lambda src, dst, info: src == 'a' and of.frame_opt(info) == of.OPT_PIECE and \
            of.decode_piece(info).index == 2 and of.decode_piece(info).round == 1
        data = _data(3000, seed=35)
        self._send(net, data, dst=of.BC_CALL)
        net.run(1200)
        self.assertEqual([h[3] for h in net.handed], [data])
        own = {o for s, o, _i in net.own if s == 'b'}
        self.assertEqual(own, {B})

    def test_c3_broadcast_gaps_without_own_call_not_sent(self):
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        net.hubs['b']._port_call = lambda port: ''
        net.hubs['b']._own_calls = lambda: set()
        with self.assertLogs(logger, level='WARNING'):
            self._send(net, _data(3000, seed=36), dst=of.BC_CALL)
            net.run(300)
        self.assertEqual(net.sent('b'), [])

    def test_c3_port_call_falls_back_to_own_calls(self):
        net = self.net(names={'a': A, 'b': B})
        net.hubs['b']._port_call = None
        self.assertEqual(net.hubs['b']._port_call_of(0), B)

    def test_forged_pieces_cannot_push_the_round(self):
        """ PLAN-PROTOKOLL>PRP-12 KANN: unsigned pieces move a broadcast round at most to the last QRY + 1 """
        net = self.net(names={'a': A, 'b': B}, ui_obj_bc_from=['MD1ABC'], ui_obj_bc_auto=True)
        self._send(net, _data(10 * 1024, seed=41), dst=of.BC_CALL)
        for _ in range(100):
            net.run(2)
            objs = net.hubs['b']._obj_rx.open_objects()
            if objs and objs[0].round == 1:
                break
        o = net.hubs['b']._obj_rx.open_objects()[0]
        self.assertEqual(o.round, 1)
        for rnd in range(2, 12):
            bad = of.Piece(o.ann.hash[:4], 0, rnd, 0, bytes(o.ann.psize))
            net.hubs['b'].rx(0, net._conf(A, of.BC_CALL, of.encode_piece(bad)))
            net.hubs['b'].process()
        self.assertLessEqual(o.round, 2)
        self.assertLessEqual(o.round_cap, 2)

    def test_silent_complete_receiver_done_ok(self):
        """ C asks for piece 5 in round 1, gets it in round 2 and stays silent from then on (its GAPS are
        suppressed or lost): piece 5 goes out again at most twice after its GAPS, then one check QRY, DONE ok """
        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round == 1
            if src == 'c' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round >= 2
            return False
        net = self._c4_net(drop)
        data = _data(5000, seed=41)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        resent = sorted(p.round for p in self._pieces(net) if p.index == 5 and p.round > 1)
        self.assertLessEqual(len(resent), 2, resent)
        last_piece_round = max(p.round for p in self._pieces(net))
        self.assertGreater(max(self._c4_qry_rounds(net)), last_piece_round)   # the check QRY: a round without pieces
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    def test_receiver_answers_check_qry(self):
        """ C keeps missing piece 5 and its GAPS of rounds 2 and 3 are lost: after two resends the check QRY
        comes; C answers it with its gap, a further round brings piece 5, DONE ok """
        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 5 and p.round <= 3
            if src == 'c' and opt == of.OPT_OCTL:
                o = of.decode_octl(info, False)
                return o.typ == of.T_GAPS and o.value.round in (2, 3)
            return False
        net = self._c4_net(drop)
        data = _data(5000, seed=42)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        rounds_5 = sorted(p.round for p in self._pieces(net) if p.index == 5)
        self.assertGreater(rounds_5[-1], 3, rounds_5)                 # sent again after C's answer
        gaps_c = [of.decode_octl(i, False).value for i in net.sent('c', of.OPT_OCTL, of.T_GAPS)]
        self.assertTrue(any(g.round > 3 and 5 in set(g.indexes()) for g in gaps_c), gaps_c)
        self.assertEqual(self.done, [(True, of.DONE_OK)])

    # ---- PRP-C4 b (spec bc918fbb): late receiver and forged GAPS of round 0
    def test_c4b_late_receiver_gets_its_pieces(self):
        """ C hears nothing before the ANN of round 3 (B needs rounds 2 and 3): its GAPS r0 then is taken as
        'heard only in round 0', it takes the ROUND of the next QRY (C.9) and gets every piece; DONE ok """
        seen = {'ann_c': 0}

        def drop(src, dst, info):
            opt = of.frame_opt(info)
            if src == 'a' and dst == 'c':
                if opt == of.OPT_OCTL and of.decode_octl(info, False).typ == of.T_ANN:
                    seen['ann_c'] += 1
                    return seen['ann_c'] <= 2                   # first ANN and the one of round 2 lost
                if opt == of.OPT_PIECE:
                    return of.decode_piece(info).round < 3
                return seen['ann_c'] <= 2                      # QRY before it joined: lost too
            if src == 'a' and dst == 'b' and opt == of.OPT_PIECE:
                p = of.decode_piece(info)
                return p.index == 7 and p.round < 3            # B needs rounds 2 and 3
            return False
        net = self._c4_net(drop, ui_obj_bc_resend=3.0)      # C needs every piece: not the budget under test
        data = _data(5000, seed=43)
        self._send(net, data, dst=of.BC_CALL)
        net.run(3600)
        self.assertEqual(sorted(h[0] for h in net.handed), ['b', 'c'])
        self.assertEqual(self.done, [(True, of.DONE_OK)])


if __name__ == '__main__':
    unittest.main()
