"""
KOORDINATION>NETROM-108 (R48): our own NRR came back over a loop (a node behind the forced first hop routes the
destination over us) and counted as 'ok' with neither the destination nor a turning '*' in the path.
Now: status 'not_reached' with the hop where it turned; never sent on again. Calls are free inventions.
"""
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from ax25.ax25_netrom.nrr import answer_status
from core.routing.route_check import HARD_FAIL
from tests import test_routing_sim as rsim

ME, N1, N2, DEST, OTHER = 'MD1NOD', 'MD2NNA', 'MD3NNB', 'MD9ZZZ', 'MD4XXX'
UID = 0x1234


def entry(call, lt, echo=False):
    return bytes(codec.encode_ax25call(call)), (lt | (codec.NRR_ECHO_FLAG if echo else 0)) & 0xFF


def payload(origin, dest, entries, ttl=13):
    return codec.encode_nrr(origin, dest, ttl, bytes([0, 1, UID >> 8, UID & 0xFF, 0]), entries)


class _Base(unittest.TestCase):

    def setUp(self):
        self.eng = rsim.make_engine(ME, 'NODEA', [(N1, rsim.INP), (N2, rsim.INP)])
        self.nrr = self.eng.nrr
        self.sent = []
        self.nrr._send = lambda *args, **kw: self.sent.append((args, kw)) or True
        self.nrr.pending[UID] = dict(dest=DEST, started=time.time(), requester='TEST', via=N1, forced=True)

    def rx(self, origin, dest, entries, ttl=13, peer=N2):
        self.nrr.rx(self.eng.db.find_peer(peer, 0), origin, dest, ttl, payload(origin, dest, entries, ttl))

    def result(self):
        results = self.nrr.get_results()
        self.assertEqual(len(results), 1)
        return results[0]


class TestOwnRequestLoopedBack(_Base):

    def test_own_request_back_on_its_way_out_is_not_reached(self):
        # EIGEN N1 N2 -> back to us, destination still DEST, nobody set '*'
        self.rx(ME, DEST, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        res = self.result()
        self.assertEqual(res['status'], 'not_reached')
        self.assertIn(f'{DEST} not reached, turned at {N2}', res['text'])
        self.assertEqual([h['call'] for h in res['hops'] if h.get('turn')], [N2])
        self.assertEqual(self.sent, [])                  # never sent on again
        self.assertNotIn(UID, self.nrr.pending)
        self.assertNotIn('not_reached', HARD_FAIL)       # counts like a timeout, not as a definite failure

    def test_old_request_looped_back_is_dropped_quietly(self):
        self.nrr.pending.clear()                         # timed out before
        self.rx(ME, DEST, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        self.assertEqual((self.nrr.get_results(), self.sent), ([], []))

    def test_answer_without_turning_node_is_not_ok(self):
        # came back to us as an answer (destination = us), but no node marked itself with '*'
        self.rx(DEST, ME, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        res = self.result()
        self.assertEqual(res['status'], 'not_reached')
        self.assertIn('not reached', res['text'])

    def test_counter_check_real_answer_is_ok(self):
        # EIGEN N3 Z* EIGEN: the destination turned it
        self.rx(DEST, ME, [entry(ME, 16), entry(N1, 15), entry(DEST, 14, echo=True), entry(N1, 13)], ttl=12,
                peer=N1)
        res = self.result()
        self.assertEqual(res['status'], 'ok')
        self.assertNotIn('not reached', res['text'])
        self.assertIn(f'{DEST}*', res['text'])

    def test_answer_status(self):
        self.assertEqual(answer_status([dict(call=N1), dict(call=ME)]), 'not_reached')
        self.assertEqual(answer_status([dict(call=N1), dict(call=DEST, echo=True, reason='')]), 'ok')


class TestForeignRequestWithUsInThePath(_Base):

    def test_returned_to_its_origin_not_circling(self):
        # a foreign NRR to DEST that passed us already comes back to us: sent back to its origin with '*'
        self.rx(OTHER, DEST, [entry(OTHER, 16), entry(ME, 15), entry(N1, 14)], peer=N1)
        self.assertEqual(len(self.sent), 1)
        args, _kw = self.sent[0]
        origin, dest, _ttl, _l4, entries = args[:5]
        self.assertEqual((origin, dest), (ME, OTHER))
        raw, lt = entries[-1]
        self.assertEqual(codec.nrr_entry_call(raw), ME)
        self.assertTrue(lt & codec.NRR_ECHO_FLAG)
        self.assertEqual(self.nrr.get_results(), [])     # not ours: no result



class TestNotReachedCountsAsFailure(unittest.TestCase):
    """Wish of the user (KOORDINATION, NETROM-108): not_reached counts everywhere like 'not reachable'."""

    def setUp(self):
        from core.routing.config import getNew_check_cfg
        self.eng = rsim.make_engine(ME, 'NODEA', [(N1, rsim.INP), (N2, rsim.INP)])
        self.n1, self.n2 = self.eng.db.find_peer(N1, 0), self.eng.db.find_peer(N2, 0)
        for peer, quality in ((self.n1, 10), (self.n2, 50)):
            peer.quality = quality                               # N1 is the better way to DEST
            self.eng.db.add_route(peer, DEST, 150)
        self.cfg = getNew_check_cfg()
        self.chk = self.eng.check
        self.counted = []
        self.eng.history.count = lambda kind, link='', num=1: self.counted.append((kind, link))
        self.nrr = self.eng.nrr
        self.nrr._send = lambda *args, **kw: True

    def configure(self, **values):
        self.cfg.update(values)
        self.chk.configure(self.cfg)

    def request(self, requester='AUTO', via=N1):
        """an NRR to DEST over the forced first hop `via`, as nrr._start() books it"""
        self.nrr.pending[UID] = dict(dest=DEST, started=time.time() - 0.5, requester=requester, via=via,
                                     forced=True)
        self.chk.on_request(UID, DEST, via, 2, auto=requester == 'AUTO')

    def loop_back(self, via=N1):
        """our request comes back from the neighbour behind the first hop: no '*', no DEST"""
        other = N2 if via == N1 else N1
        frame = payload(ME, DEST, [entry(ME, 16), entry(via, 15), entry(other, 14)])
        self.nrr.rx(self.eng.db.find_peer(other, 0), ME, DEST, 13, frame)

    def answer(self, via=N1):
        frame = payload(DEST, ME, [entry(ME, 16), entry(via, 15), entry(DEST, 14, echo=True), entry(via, 13)],
                        ttl=12)
        self.nrr.rx(self.eng.db.find_peer(via, 0), DEST, ME, 12, frame)

    def best(self):
        return self.eng.db.iscall(DEST)[1]

    def loops(self, count, via=N1, requester='AUTO'):
        for _ in range(count):
            self.request(requester=requester, via=via)
            self.loop_back(via=via)

    def timeout(self, via=N1):
        self.request(via=via)
        self.nrr.pending.pop(UID)
        self.chk.nrr_result(dict(uid=UID, dest=DEST, via=via, status='timeout', text='no answer'))

    # decision KOORDINATION 23.12.: not_reached locks exactly like a timeout - only after check.fail_count

    def test_1_one_loop_only_the_status(self):
        self.configure(effect=True, fail_count=3)
        self.loops(1)
        self.assertEqual(self.nrr.get_results()[-1]['status'], 'not_reached')
        state = self.chk.pairs[(DEST, N1)]
        self.assertEqual(state.state, 'suspect')
        self.assertFalse(state.blocked)
        self.assertEqual(self.n1.routes[DEST].quality, 150)

    def test_1_fail_count_loops_lock_the_way(self):
        self.configure(effect=True, fail_count=3)
        self.loops(2)
        self.assertFalse(self.chk.pairs[(DEST, N1)].blocked)
        self.loops(1)
        state = self.chk.pairs[(DEST, N1)]
        self.assertEqual(state.state, 'dead')
        self.assertTrue(state.blocked)
        self.assertEqual(self.n1.routes[DEST].quality, 0)

    def test_1_ok_in_between_resets_the_count(self):
        self.configure(effect=True, fail_count=3)
        self.loops(2)
        self.request()
        self.answer()                                        # the destination answered: way works now
        self.loops(2)
        state = self.chk.pairs[(DEST, N1)]
        self.assertNotEqual(state.state, 'dead')
        self.assertFalse(state.blocked)
        self.loops(1)                                        # 3 since the ok
        self.assertEqual(self.chk.pairs[(DEST, N1)].state, 'dead')

    def test_1_counter_check_counts_together_with_timeouts(self):
        # same counter as 'no answer': 2 loops + 1 timeout = fail_count
        self.configure(effect=True, fail_count=3)
        self.loops(2)
        self.timeout()
        self.assertEqual(self.chk.pairs[(DEST, N1)].state, 'dead')

    def test_2_lock_off_only_the_status(self):
        self.configure(effect=False, fail_count=3)
        self.loops(3)
        self.assertEqual(self.nrr.get_results()[-1]['status'], 'not_reached')
        state = self.chk.pairs[(DEST, N1)]
        self.assertEqual(state.state, 'dead')                # shown as dead ...
        self.assertFalse(state.blocked)                      # ... but not locked
        self.assertEqual(self.n1.routes[DEST].quality, 150)

    def test_3_only_the_forced_way_is_locked(self):
        self.configure(effect=True, fail_count=3)
        self.assertIs(self.best(), self.n1)
        self.request(via=N2)
        self.answer(via=N2)                                  # the other way is ok
        self.loops(3, via=N1)
        self.assertEqual(self.chk.pairs[(DEST, N1)].state, 'dead')
        self.assertEqual(self.chk.pairs[(DEST, N2)].state, 'ok')
        self.assertEqual(self.n2.routes[DEST].quality, 150)
        self.assertIs(self.best(), self.n2)                  # DEST stays reachable over N2
        self.assertIsNotNone(self.eng.db.find_node(DEST))

    def test_3_manual_forced_check_counts_like_a_manual_timeout(self):
        # 'Ueber diesen Weg pruefen' (manual): like a manual 'no answer' - suspect; at fail_count no lock on
        # manual checks alone, one automatic NRR decides (NETROM-113)
        self.configure(effect=True, fail_count=3)
        self.loops(1, requester='GUI')
        state = self.chk.pairs[(DEST, N1)]
        self.assertEqual(state.state, 'suspect')
        self.assertNotIn((DEST, N1), self.chk._verify)       # no verification as for 'no route'
        self.loops(2, requester='GUI')
        self.assertEqual(self.chk.pairs[(DEST, N1)].state, 'suspect')
        self.assertFalse(self.chk.pairs[(DEST, N1)].blocked)
        self.assertIn((DEST, N1), self.chk._verify)          # the automatic check decides

    def test_4_no_success_in_statistics_or_rtt(self):
        self.configure(effect=False)
        rtt_before = (self.n1.last_rtt, self.n2.last_rtt, dict(self.n1.stats), dict(self.n2.stats))
        self.request()
        self.loop_back()
        res = self.nrr.get_results()[-1]
        self.assertEqual(res['rtt'], 0.0)
        self.assertNotIn(DEST, self.chk.paths)               # no path learnt
        self.assertTrue(self.counted)
        self.assertFalse([k for k, _l in self.counted if k.endswith('_ok')], self.counted)
        self.assertIn(('nrr_fail', N1), self.counted)
        self.assertEqual(self.chk.pairs[(DEST, N1)].events[-1][1], False)
        self.assertEqual(rtt_before, (self.n1.last_rtt, self.n2.last_rtt, dict(self.n1.stats), dict(self.n2.stats)))

    def test_4_counter_check_real_answer_counts_as_success(self):
        self.configure(effect=False)
        self.request()
        self.answer()
        res = self.nrr.get_results()[-1]
        self.assertEqual(res['status'], 'ok')
        self.assertGreater(res['rtt'], 0.0)
        self.assertIn(DEST, self.chk.paths)
        self.assertIn(('nrr_ok', N1), self.counted)



class TestReplayRealCase2(unittest.TestCase):
    """KOORDINATION>NETROM-109, anonymised replay from routing.log:
    TX to N1  'EIGEN>Z ttl=33 NRR uid=1 EIGEN'
    RX from N4 'EIGEN>Z ttl=23 NRR uid=1 EIGEN N1 N2 N4'  (7 nodes without NRR entry in between)
    shown as 'Route (DG): EIGEN N1 N2 ? ? ? ? ? ? ? N4 EIGEN', status ok, requester AUTO."""
    N4 = 'MD5NND'

    def setUp(self):
        from core.routing.config import getNew_check_cfg
        self.eng = rsim.make_engine(ME, 'NODEA', [(N1, rsim.INP), (self.N4, rsim.INP)])
        self.n1, self.n4 = self.eng.db.find_peer(N1, 0), self.eng.db.find_peer(self.N4, 0)
        self.n1.quality = 10
        self.eng.db.add_route(self.n1, DEST, 150)
        self.tx = []
        self.eng.l3.send_i = lambda peer, frame: self.tx.append((peer.call, bytes(frame))) or True
        self.eng.check.configure(dict(getNew_check_cfg(), effect=True))
        # our request as sent to N1 (uid 1, ttl 33, own entry lt 34)
        self.nrr = self.eng.nrr
        self.nrr.pending[1] = dict(dest=DEST, started=time.time() - 1, requester='AUTO', via=N1, forced=False)
        self.eng.check.on_request(1, DEST, N1, 2, auto=True)

    @staticmethod
    def frame(origin, dest, ttl, entries):
        return codec.encode_nrr(origin, dest, ttl, bytes([0, 1, 0, 1, 0]), entries)

    def test_tx_frame_of_the_request(self):
        sent = self.frame(ME, DEST, 33, [entry(ME, 34)])
        head = codec.parse_l3(sent)
        self.assertEqual((head['origin'], head['destination'], head['ttl']), (ME, DEST, 33))
        self.assertEqual([codec.nrr_entry_call(r) for r, _lt in codec.decode_nrr(sent)['entries']], [ME])

    def test_own_request_back_from_n4_is_not_reached(self):
        rx = self.frame(ME, DEST, 23, [entry(ME, 34), entry(N1, 33), entry(N2, 32), entry(self.N4, 24)])
        self.eng.l3.rx_frame(self.n4, rx)
        res = self.nrr.get_results()[-1]
        self.assertEqual(res['status'], 'not_reached')
        self.assertEqual(res['text'], f'Route (DG): {ME} {N1} {N2}' + ' ?' * 7 + f' {self.N4} {ME}'
                                      f' - {DEST} not reached, turned at {self.N4} (loop)')
        self.assertEqual(sum(1 for h in res['hops'] if h.get('missing')), 7)    # the TTL gap
        self.assertEqual(self.tx, [])                                           # (3) not sent on again
        state = self.eng.check.pairs[(DEST, N1)]                                # (4) AUTO: like a timeout,
        self.assertEqual(state.state, 'suspect')                                # one loop does not lock yet
        self.assertFalse(state.blocked)

    def test_own_request_back_without_pending_entry_not_sent_on(self):
        self.nrr.pending.clear()
        rx = self.frame(ME, DEST, 23, [entry(ME, 34), entry(N1, 33), entry(N2, 32), entry(self.N4, 24)])
        self.eng.l3.rx_frame(self.n4, rx)
        self.assertEqual((self.tx, self.nrr.get_results()), ([], []))

    def test_counter_check_real_answer_dest_to_us(self):
        rx = self.frame(DEST, ME, 23, [entry(ME, 34), entry(N1, 33), entry(DEST, 32, echo=True), entry(N1, 31)])
        self.eng.l3.rx_frame(self.n1, rx)
        res = self.nrr.get_results()[-1]
        self.assertEqual(res['status'], 'ok')
        self.assertEqual(self.tx, [])
        self.assertEqual(self.eng.check.pairs.get((DEST, N1)).state, 'ok')



class TestHunt48Nrr(_Base):
    """Testwache H48-NRR-1/2 (hunt on 320b3a2c2)."""

    def test_nrr1_our_answer_for_a_foreign_request_coming_back_is_not_ours(self):
        # we answered OTHER (dest = us) with origin us, dest OTHER; it bounces back with the same uid as our request
        self.rx(ME, OTHER, [entry(OTHER, 16), entry(N1, 15), entry(ME, 14, echo=True), entry(N2, 13)], ttl=12)
        self.assertIn(UID, self.nrr.pending)                 # our request still waits for its answer
        self.assertEqual(self.nrr.get_results(), [])

    def test_nrr1_counter_check_own_request_still_not_reached(self):
        self.rx(ME, DEST, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        self.assertEqual(self.result()['status'], 'not_reached')

    def test_nrr2_star_on_our_own_entry_is_not_ok(self):
        self.rx(DEST, ME, [entry(ME, 16, echo=True), entry(N1, 15), entry(N2, 14)])
        self.assertEqual(self.result()['status'], 'not_reached')

    def test_nrr2_star_without_reason_before_the_destination_is_not_ok(self):
        self.rx(N1, ME, [entry(ME, 16), entry(N1, 15, echo=True)], ttl=14, peer=N1)
        self.assertEqual(self.result()['status'], 'not_reached')

    def test_nrr1_same_uid_other_destination_is_not_matched(self):
        # an own request back with our uid but another destination: no request of this check, nothing consumed
        self.rx(ME, OTHER, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        self.assertIn(UID, self.nrr.pending)
        self.assertEqual(self.nrr.get_results(), [])

    def test_nrr1_foreign_frame_listing_us_first_is_not_our_answer(self):
        # L3 destination foreign: never our answer, even with our call as first entry
        self.rx(DEST, OTHER, [entry(ME, 16), entry(N1, 15), entry(DEST, 14, echo=True)])
        self.assertIn(UID, self.nrr.pending)
        self.assertEqual(self.nrr.get_results(), [])

    def test_nrr2_dest_star_but_not_addressed_from_dest_is_not_ok(self):
        # Z* in the path, but the frame comes as N1>us: the destination did not turn it
        self.rx(N1, ME, [entry(ME, 16), entry(N1, 15), entry(DEST, 14, echo=True), entry(N1, 13)], ttl=12, peer=N1)
        self.assertEqual(self.result()['status'], 'not_reached')

    def test_nrr3_tnn_loop_answer_only_suspect_after_one(self):
        from core.routing.route_check import HARD_FAIL as hard
        self.assertNotIn('loop', hard)
        self.assertIn('no_route', hard)

    def test_nrr2_counter_check_star_with_reason_local_is_ok(self):
        raw, lt = entry(N1, 15, echo=True)
        raw = raw[:6] + bytes([(raw[6] & 0x1F) | (1 << 5)])  # TNN return code 'local'
        self.rx(N1, ME, [entry(ME, 16), (raw, lt)], ttl=14, peer=N1)
        self.assertEqual(self.result()['status'], 'ok')
        self.assertEqual(answer_status([dict(call=N1, echo=True, reason='')], dest=N1), 'ok')


if __name__ == '__main__':
    unittest.main()
