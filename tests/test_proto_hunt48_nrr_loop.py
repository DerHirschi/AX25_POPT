"""
Testwache-Jagd R48 (KOORDINATION>NETROM-108/109): own NRR that never reached its destination.

Target semantics (KOORDINATION 23.12., 320b3a2c2): 'not_reached' is never 'ok', counts in the route check exactly
like a timeout (suspect, dead after check.fail_count failures - loops and timeouts together - locked only with
check.effect), an answered NRR 'ok' in between clears the count; no rtt, no learnt path, no success in the
statistics. A foreign NRR must never count as our answer.

Calls are free inventions (MD<n>xxx). Classes whose name ends in 'Red' document findings (fail on 320b3a2c2).
"""
import time
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_netrom import codec
from core.routing.config import getNew_check_cfg
from core.routing.route_check import RouteCheck
from tests import test_routing_sim as rsim
from tests.log_assert import assert_no_logs

ME, N1, N2, N3 = 'MD1NOD', 'MD2NNA', 'MD3NNB', 'MD4NNC'
DEST, DEST2, OTHER = 'MD9ZZZ', 'MD8YYY', 'MD5XXX'
DEST_ALIAS = 'ZZZALI'


def entry(call, lt, echo=False, ret=0):
    """NRR list entry; ret: TNN return code of a turning node (1 no route, 2 local, 3 flexgate, 4 direct, 5 loop)"""
    raw = bytearray(codec.encode_ax25call(call))
    if ret:
        raw[6] = (raw[6] & 0x1F) | (((ret - 1) << 5) & 0xE0)
    return bytes(raw), (lt | (codec.NRR_ECHO_FLAG if echo else 0)) & 0xFF


def frame(origin, dest, uid, entries, ttl=13):
    return codec.encode_nrr(origin, dest, ttl, bytes([0, 1, uid >> 8, uid & 0xFF, 0]), entries)


class _Base(unittest.TestCase):
    """Engine ME with neighbours N1 (best way to DEST), N2, N3; real nrr.request() (send stubbed)."""

    def setUp(self):
        self.eng = rsim.make_engine(ME, 'NODEA', [(N1, rsim.INP), (N2, rsim.INP), (N3, rsim.INP)])
        self.db = self.eng.db
        self.n1, self.n2, self.n3 = (self.db.find_peer(c, 0) for c in (N1, N2, N3))
        for peer, quality in ((self.n1, 10), (self.n2, 50), (self.n3, 90)):
            peer.quality = quality
            peer.link_state = 'up'
        for dest in (DEST, DEST2):
            for peer in (self.n1, self.n2):
                self.db.add_route(peer, dest, 150)
        self.db.update_alias(self.db.find_node(DEST), DEST_ALIAS)
        self.db.add_route(self.n3, OTHER, 150)
        self.chk = self.eng.check
        self.cfg = dict(getNew_check_cfg(), effect=True, fail_count=3)
        self.chk.configure(self.cfg)
        self.counted = []
        self.eng.history.count = lambda kind, link='', num=1: self.counted.append((kind, link))
        self.nrr = self.eng.nrr
        self.sent = []
        self.nrr._send = lambda *args, **kw: self.sent.append((args, kw)) or True

    def configure(self, **values):
        self.cfg.update(values)
        self.chk.configure(self.cfg)

    def request(self, dest=DEST, via='', requester='AUTO'):
        uid, err = self.nrr.request(dest, requester, via=via)
        self.assertEqual(err, '')
        self.assertTrue(uid)
        self.sent.clear()
        # make the rtt measurable
        self.nrr.pending[uid]['started'] -= 0.5
        return uid

    def rx(self, peer_call, origin, dest, uid, entries, ttl=13):
        self.nrr.rx(self.db.find_peer(peer_call, 0), origin, dest, ttl, frame(origin, dest, uid, entries, ttl))

    def loop2(self, uid, first=N1, dest=DEST):
        """2 hops: ME -> first -> ME (first routes dest over us), no '*', no dest"""
        self.rx(first, ME, dest, uid, [entry(ME, 16), entry(first, 15)], ttl=14)

    def loop3(self, uid, first=N1, second=N2, dest=DEST):
        """3 hops: ME -> first -> second -> ME"""
        self.rx(second, ME, dest, uid, [entry(ME, 16), entry(first, 15), entry(second, 14)])

    def answer(self, uid, first=N1, dest=DEST):
        self.rx(first, dest, ME, uid, [entry(ME, 16), entry(first, 15), entry(dest, 14, echo=True), entry(first, 13)],
                ttl=12)

    def results(self):
        return self.nrr.get_results()

    def pair(self, dest=DEST, nbr=N1):
        return self.chk.pairs.get((dest, nbr))

    def ok_counted(self):
        return [k for k, _l in self.counted if k.endswith('_ok')]

    def assert_failure(self, res, dest=DEST):
        self.assertEqual(res['status'], 'not_reached')
        self.assertNotEqual(res['status'], 'ok')
        self.assertEqual(res['rtt'], 0.0)
        self.assertIn(f'{dest} not reached', res['text'])
        self.assertNotIn(dest, self.chk.paths)
        self.assertEqual(self.ok_counted(), [])


# ---------------------------------------------------------------------- (1) + (2): 2/3 hops, forced and AUTO
class TestLoopVariants(_Base):

    def _check(self, via, loop, turn):
        uid = self.request(via=via)
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            loop(uid)
        res = self.results()[-1]
        self.assert_failure(res)
        self.assertEqual([h['call'] for h in res['hops'] if h.get('turn')], [turn])
        self.assertIn(f'turned at {turn} (loop)', res['text'])
        self.assertEqual(self.sent, [])                         # ended here, never sent on
        self.assertNotIn(uid, self.nrr.pending)
        self.assertNotIn(uid, self.chk.pending)
        self.assertIn(('nrr_fail', N1), self.counted)
        state = self.pair()
        self.assertEqual(state.state, 'suspect')                # one loop: only suspect
        self.assertFalse(state.blocked)
        self.assertEqual(self.n1.routes[DEST].quality, 150)
        self.assertEqual(res['via'], N1)

    def test_2hop_forced(self):
        self._check(N1, self.loop2, N1)
        self.assertTrue(self.results()[-1]['forced'])

    def test_3hop_forced(self):
        self._check(N1, self.loop3, N2)

    def test_2hop_auto(self):
        self._check('', self.loop2, N1)
        self.assertFalse(self.results()[-1]['forced'])

    def test_3hop_auto(self):
        self._check('', self.loop3, N2)

    def test_auto_by_alias(self):
        uid = self.request(dest=DEST_ALIAS)
        self.loop3(uid)
        res = self.results()[-1]
        self.assert_failure(res)
        self.assertEqual(res['dest'], DEST)

    def test_forced_over_second_way_counts_only_there(self):
        uid = self.request(via=N2)
        self.loop3(uid, first=N2, second=N3)
        self.assertEqual(self.pair(nbr=N2).state, 'suspect')
        self.assertIsNone(self.pair(nbr=N1))
        self.assertIn(('nrr_fail', N2), self.counted)

    def test_manual_gui_forced_and_cli_requester(self):
        for requester in ('GUI', 'MD7USR'):
            uid = self.request(via=N1, requester=requester)
            self.loop2(uid)
            self.assert_failure(self.results()[-1])
            self.assertEqual(self.results()[-1]['requester'], requester)
        self.assertEqual(self.pair().state, 'suspect')
        self.assertEqual(len(self.pair().fails), 2)
        self.assertNotIn((DEST, N1), self.chk._verify)          # no 'no route' style verification

    def test_answer_to_us_without_star_is_not_ok(self):
        uid = self.request()
        self.rx(N1, DEST, ME, uid, [entry(ME, 16), entry(N1, 15), entry(N2, 14)])
        self.assert_failure(self.results()[-1])


# ---------------------------------------------------------------------- (4) counting like a timeout
class TestCountingLikeTimeout(_Base):

    def loops(self, count, via=N1, dest=DEST, requester='AUTO'):
        for _ in range(count):
            self.loop3(self.request(dest=dest, via=via, requester=requester), first=via,
                       second=N2 if via != N2 else N3, dest=dest)

    def timeouts(self, count, via=N1, dest=DEST):
        self.nrr.timeout = 0
        for _ in range(count):
            uid = self.request(dest=dest, via=via)
            self.nrr.pending[uid]['started'] -= 5
            self.nrr.second_tick()
            self.assertEqual(self.results()[-1]['status'], 'timeout')

    def oks(self, count=1, via=N1, dest=DEST):
        for _ in range(count):
            self.answer(self.request(dest=dest, via=via), first=via, dest=dest)
            self.assertEqual(self.results()[-1]['status'], 'ok')

    def assert_dead(self, dest=DEST, nbr=N1, blocked=True):
        state = self.pair(dest, nbr)
        self.assertEqual(state.state, 'dead')
        self.assertEqual(state.blocked, blocked)
        peer = self.db.find_peer(nbr, 0)
        self.assertEqual(peer.routes[dest].quality, 0 if blocked else 150)

    def assert_alive(self, dest=DEST, nbr=N1):
        state = self.pair(dest, nbr)
        self.assertNotEqual(state.state, 'dead')
        self.assertFalse(state.blocked)
        self.assertEqual(self.db.find_peer(nbr, 0).routes[dest].quality, 150)

    def test_fail_count_minus_one_then_fail_count(self):
        for fail_count in (2, 3, 5):
            with self.subTest(fail_count=fail_count):
                self.setUp()
                self.configure(fail_count=fail_count)
                self.loops(fail_count - 1)
                self.assertEqual(self.pair().state, 'suspect')
                self.assert_alive()
                self.loops(1)
                self.assert_dead()

    def test_mixed_timeout_and_loop(self):
        self.loops(1)
        self.timeouts(1)
        self.assert_alive()
        self.loops(1)
        self.assert_dead()

    def test_mixed_timeouts_first(self):
        self.timeouts(2)
        self.assert_alive()
        self.loops(1)
        self.assert_dead()

    def test_ok_in_the_middle_resets_loops_and_timeouts(self):
        self.loops(1)
        self.timeouts(1)
        self.oks(1)
        self.assertEqual(len(self.pair().fails), 0)
        self.loops(2)
        self.assert_alive()
        self.timeouts(1)
        self.assert_dead()

    def test_effect_off_dead_but_not_locked(self):
        self.configure(effect=False)
        self.loops(3)
        self.assert_dead(blocked=False)
        self.assertIs(self.db.iscall(DEST)[1], self.n1)          # still the best way
        self.configure(effect=True)                              # switched on later: locked now
        self.assert_dead(blocked=True)

    def test_separate_counter_per_destination(self):
        self.loops(2, dest=DEST)
        self.loops(2, dest=DEST2)
        self.assert_alive(DEST)
        self.assert_alive(DEST2)
        self.loops(1, dest=DEST2)
        self.assert_dead(DEST2)
        self.assert_alive(DEST)                                  # other destination over N1 unaffected

    def test_separate_counter_per_neighbour(self):
        self.loops(2, via=N1)
        self.loops(2, via=N2)
        self.assert_alive(DEST, N1)
        self.assert_alive(DEST, N2)

    def test_counter_survives_reconfigure_new_check_starts_empty(self):
        self.loops(2)
        self.configure(fail_count=3)                             # reconfigure: count stays
        self.assertEqual(len(self.pair().fails), 2)
        self.loops(1)
        self.assert_dead()
        fresh = RouteCheck(self.eng)                             # restart: new check object, nothing counted
        self.assertEqual(fresh.pairs, {})

    def _age_fails(self, minutes=31):
        state = self.pair()
        state.fails = type(state.fails)(type(f)(f[0] - minutes * 60, f[1], f.manual) for f in state.fails)

    def test_old_passive_failures_leave_the_window(self):
        # KOORDINATION R50-RC-1: the window holds only for passive failures (L4) and the expiry
        for _ in range(2):
            self.chk.observe(DEST, N1, False, 'l4', 'failure')
        self._age_fails()
        self.chk.observe(DEST, N1, False, 'l4', 'failure')
        self.assert_alive()
        self.assertEqual(len(self.pair().fails), 1)

    def test_active_auto_failures_in_a_row_count_without_the_window(self):
        # R50-RC-1: three automatic failures in a row, no ok between them, are dead even 31 min apart
        self.loops(1)
        self._age_fails()
        self.loops(1)
        self._age_fails()
        self.loops(1)
        self.assert_dead()

    def test_an_ok_between_resets_the_row(self):
        self.loops(2)
        self.oks(1)
        self.loops(1)
        self.assert_alive()

    def test_no_success_in_statistics_or_rtt(self):
        before = (self.n1.last_rtt, dict(self.n1.stats), self.n1.quality)
        self.loops(3)
        self.assertEqual(self.ok_counted(), [])
        self.assertEqual(self.counted.count(('nrr_fail', N1)), 3)
        self.assertTrue(all(r['rtt'] == 0.0 for r in self.results()))
        self.assertEqual(before, (self.n1.last_rtt, dict(self.n1.stats), self.n1.quality))
        self.assertEqual(self.eng.counters.get('nrr_looped_back'), 3)
        self.assertTrue(all(e[1] is False for e in self.pair().events))

    def test_counter_check_real_answer_ok(self):
        self.oks(1)
        res = self.results()[-1]
        self.assertGreater(res['rtt'], 0.0)
        self.assertIn(DEST, self.chk.paths)
        self.assertIn(('nrr_ok', N1), self.counted)


# ---------------------------------------------------------------------- (3) foreign NRR
class TestForeignNrr(_Base):

    def setUp(self):
        super().setUp()
        self.uid = self.request()                    # our own request to DEST is pending

    def assert_ours_untouched(self):
        self.assertIn(self.uid, self.nrr.pending)
        self.assertIn(self.uid, self.chk.pending)
        self.assertEqual(self.results(), [])
        self.assertIsNone(self.pair())
        self.assertEqual(self.counted, [])

    def test_foreign_request_through_us_first_time_same_uid(self):
        self.rx(N3, OTHER, DEST, self.uid, [entry(OTHER, 16), entry(N3, 15)])
        self.assert_ours_untouched()
        self.assertEqual(len(self.sent), 1)
        origin, dest = self.sent[0][0][:2]
        self.assertEqual((origin, dest), (OTHER, DEST))       # forwarded unchanged

    def test_foreign_request_with_us_in_path_returned_to_origin(self):
        self.rx(N2, OTHER, DEST, self.uid, [entry(OTHER, 16), entry(ME, 15), entry(N1, 14), entry(N2, 13)], ttl=12)
        self.assert_ours_untouched()
        self.assertEqual(len(self.sent), 1)
        args = self.sent[0][0]
        self.assertEqual(args[:2], (ME, OTHER))
        raw, lt = args[4][-1]
        self.assertEqual(codec.nrr_entry_call(raw), ME)
        self.assertTrue(lt & codec.NRR_ECHO_FLAG)
        self.assertEqual(codec.nrr_entry_error(raw), 'loop')

    def test_foreign_answer_with_us_in_back_half_forwarded(self):
        # answer DEST>OTHER passing us on its way back (we were on the way out too)
        self.rx(N1, DEST, OTHER, self.uid, [entry(OTHER, 16), entry(ME, 15), entry(N1, 14), entry(DEST, 13, echo=True),
                                           entry(N1, 12)], ttl=11)
        self.assert_ours_untouched()

    def test_foreign_with_ssid_variant_of_our_call(self):
        self.rx(N3, ME + '-1', DEST, self.uid, [entry(ME + '-1', 16), entry(N3, 15)])
        self.assert_ours_untouched()
        self.assertEqual(self.sent[0][0][:2], (ME + '-1', DEST))


class TestForeignNrrRed(_Base):
    """H48-NRR-1: an answer WE turned for someone else has L3 origin = us and a foreign destination. When it comes
    back to us (the neighbour routes the requester over us) it is taken for our own looped-back request: with the
    same uid it consumes our pending request, counts a failure of OUR way and sends nothing on."""

    def setUp(self):
        super().setUp()
        self.uid = self.request()

    def assert_ours_untouched(self):
        self.assertIn(self.uid, self.nrr.pending)
        self.assertEqual(self.results(), [])
        self.assertIsNone(self.pair())
        self.assertEqual(self.counted, [])
        self.assertFalse(self.eng.counters.get('nrr_looped_back'))

    def test_our_direct_answer_to_foreign_request_comes_back_same_uid(self):
        # OTHER asked for us (dest = ME): we answered ME* with origin ME, dest OTHER over N3; N3 sends it back
        self.rx(N3, ME, OTHER, self.uid, [entry(OTHER, 16), entry(N2, 15), entry(ME, 14, echo=True), entry(N3, 13)],
                ttl=12)
        self.assert_ours_untouched()

    def test_our_loop_return_comes_back_same_uid(self):
        # we turned a foreign request with '*<loop>' (origin ME, dest OTHER); it comes back
        self.rx(N3, ME, OTHER, self.uid, [entry(OTHER, 16), entry(ME, 15), entry(N1, 14), entry(ME, 13, True, ret=5),
                                          entry(N3, 12)], ttl=11)
        self.assert_ours_untouched()

    def test_then_our_real_answer_still_counts(self):
        self.rx(N3, ME, OTHER, self.uid, [entry(OTHER, 16), entry(N2, 15), entry(ME, 14, echo=True), entry(N3, 13)],
                ttl=12)
        self.answer(self.uid)
        res = self.results()[-1]
        self.assertEqual((res['status'], res['dest']), ('ok', DEST))
        self.assertIn(('nrr_ok', N1), self.counted)
        self.assertEqual(self.pair().events[-1][1], True)

    def test_three_bounces_lock_our_way(self):
        # three foreign answers bouncing back, uids colliding with three of our AUTO checks -> our way is locked
        uids = [self.uid, self.request(), self.request()]
        for uid in uids:
            self.rx(N3, ME, OTHER, uid, [entry(OTHER, 16), entry(N2, 15), entry(ME, 14, echo=True), entry(N3, 13)],
                    ttl=12)
        state = self.pair()
        self.assertTrue(state is None or not state.blocked)


# ---------------------------------------------------------------------- (5) edge cases
class TestEdgeCases(_Base):

    def test_dest_in_path_without_star(self):
        uid = self.request()
        self.rx(N1, DEST, ME, uid, [entry(ME, 16), entry(N1, 15), entry(DEST, 14), entry(N1, 13)], ttl=12)
        self.assert_failure(self.results()[-1])

    def test_star_with_reason_local_before_dest_is_ok_per_spec(self):
        uid = self.request()
        self.rx(N1, N1, ME, uid, [entry(ME, 16), entry(N1, 15, echo=True, ret=2)], ttl=14)
        self.assertEqual(self.results()[-1]['status'], 'ok')

    def test_tnn_loop_answer_is_a_loop(self):
        uid = self.request()
        self.rx(N1, N1, ME, uid, [entry(ME, 16), entry(N1, 15), entry(N2, 14), entry(N1, 13, echo=True, ret=5)],
                ttl=12)
        self.assertEqual(self.results()[-1]['status'], 'loop')
        self.assertEqual(self.ok_counted(), [])

    def test_dest_is_the_neighbour(self):
        self.db.add_route(self.n1, N1, 20)
        uid = self.request(dest=N1, via=N1)
        self.rx(N1, N1, ME, uid, [entry(ME, 16), entry(N1, 15, echo=True)], ttl=14)
        res = self.results()[-1]
        self.assertEqual(res['status'], 'ok')
        self.assertGreater(res['rtt'], 0)
        uid = self.request(dest=N1, via=N1)
        self.rx(N2, ME, N1, uid, [entry(ME, 16), entry(N2, 15)], ttl=14)      # came back without reaching N1
        res = self.results()[-1]
        self.assertEqual((res['status'], res['rtt']), ('not_reached', 0.0))
        self.assertIn(f'{N1} not reached, turned at {N2}', res['text'])
        self.assertEqual(self.pair(N1, N1).events[-1][1], False)

    def test_loop_then_real_answer(self):
        uid = self.request()
        self.loop3(uid)
        self.answer(uid)                                     # late duplicate: the request is gone
        statuses = [r['status'] for r in self.results()]
        self.assertEqual(statuses[0], 'not_reached')
        self.assertEqual(len(self.pair().fails), 1)          # the late answer does not touch the count ...
        self.assertEqual(self.ok_counted(), [])              # ... and is no success of the way
        self.assertNotIn(DEST, self.chk.paths)

    def test_real_answer_then_loop(self):
        uid = self.request()
        self.answer(uid)
        self.loop3(uid)
        self.assertEqual([r['status'] for r in self.results()], ['ok'])
        self.assertEqual(self.pair().state, 'ok')
        self.assertEqual(len(self.pair().fails), 0)

    def test_loop_twice(self):
        uid = self.request()
        self.loop3(uid)
        self.loop3(uid)
        self.assertEqual(len(self.results()), 1)
        self.assertEqual(len(self.pair().fails), 1)

    def test_loop_after_timeout(self):
        self.nrr.timeout = 0
        uid = self.request()
        self.nrr.pending[uid]['started'] -= 5
        self.nrr.second_tick()
        self.loop3(uid)
        self.assertEqual([r['status'] for r in self.results()], ['timeout'])
        self.assertEqual(len(self.pair().fails), 1)
        self.assertEqual(self.sent, [])

    def test_real_answer_after_timeout_no_success(self):
        self.nrr.timeout = 0
        uid = self.request()
        self.nrr.pending[uid]['started'] -= 5
        self.nrr.second_tick()
        self.answer(uid)
        self.assertEqual(self.ok_counted(), [])
        self.assertEqual(len(self.pair().fails), 1)

    def test_ssid_variant_of_our_call_in_loop(self):
        uid = self.request()
        self.loop3(uid, second=N2)
        self.assertEqual(self.results()[-1]['status'], 'not_reached')
        uid = self.request()
        self.rx(N2, ME, DEST, uid, [entry(ME, 16), entry(N1, 15), entry(ME + '-1', 14), entry(N2, 13)], ttl=12)
        res = self.results()[-1]
        self.assert_failure(res)
        self.assertIn(f'turned at {N2}', res['text'])

    def test_ssid_variant_first_entry_is_not_our_answer(self):
        uid = self.request()
        self.rx(N1, DEST, ME + '-1', uid, [entry(ME + '-1', 16), entry(N1, 15), entry(DEST, 14, echo=True)], ttl=13)
        self.assertEqual(self.results(), [])
        self.assertIn(uid, self.nrr.pending)


class TestEdgeCasesRed(_Base):
    """H48-NRR-2: a '*' at the wrong place makes the answer 'ok' though the destination never turned it."""

    def test_star_on_our_own_entry(self):
        uid = self.request()
        self.rx(N2, DEST, ME, uid, [entry(ME, 16, echo=True), entry(N1, 15), entry(N2, 14)])
        self.assertNotEqual(self.results()[-1]['status'], 'ok')
        self.assertEqual(self.ok_counted(), [])

    def test_star_direct_at_a_node_before_the_destination(self):
        # N1 marks itself '*' as if it were the destination (return code 'direct', no reason), DEST never seen
        uid = self.request()
        self.rx(N1, N1, ME, uid, [entry(ME, 16), entry(N1, 15, echo=True)], ttl=14)
        self.assertNotEqual(self.results()[-1]['status'], 'ok')
        self.assertNotIn(DEST, self.chk.paths)


class TestLoopReasonRed(_Base):
    """H48-NRR-3 (Klaerung): a TNN-turned answer with '*<loop>' is still HARD_FAIL - one AUTO check makes the way
    dead and locks it at once, while the decision of 23.12. says 'a loop only makes the way suspect'."""

    def test_one_tnn_loop_answer_only_suspect(self):
        uid = self.request()
        self.rx(N1, N1, ME, uid, [entry(ME, 16), entry(N1, 15), entry(N2, 14), entry(N1, 13, echo=True, ret=5)],
                ttl=12)
        self.assertEqual(self.results()[-1]['status'], 'loop')
        self.assertEqual(self.pair().state, 'suspect')
        self.assertFalse(self.pair().blocked)


# ---------------------------------------------------------------------- end to end: triangle of real engines
class TestTriangleSim(unittest.TestCase):
    """A - B - C - A, DEST routed A->B, B->C, C->A: the request circles back to A."""

    A, B, C = 'MD1AAA', 'MD2BBB', 'MD3CCC'

    def setUp(self):
        rsim.WIRE.clear()
        rsim.ENGINES.clear()
        self.a = rsim.make_engine(self.A, 'NODA', [(self.B, rsim.INP), (self.C, rsim.INP)])
        self.b = rsim.make_engine(self.B, 'NODB', [(self.A, rsim.INP), (self.C, rsim.INP)])
        self.c = rsim.make_engine(self.C, 'NODC', [(self.B, rsim.INP), (self.A, rsim.INP)])
        self.engs = (self.a, self.b, self.c)
        for eng in self.engs:
            rsim.ENGINES[eng.node_call] = eng
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
        rsim.link(self.a, self.b)
        rsim.link(self.b, self.c)
        rsim.link(self.c, self.a)
        rsim.pump()
        for _ in range(15):
            for eng in self.engs:
                eng._sim_t += 100
            rsim.run_seconds(self.engs, 1)
        self.a.check.configure(dict(getNew_check_cfg(), effect=True, fail_count=2))
        for eng, nxt in ((self.a, self.B), (self.b, self.C), (self.c, self.A)):
            eng.db.add_route(eng.db.find_peer(nxt, 0), DEST, 150)

    def tearDown(self):
        rsim.WIRE.clear()
        rsim.ENGINES.clear()

    def trace(self, via=''):
        uid, err = self.a.route_trace(DEST, requester='AUTO', via=via)
        self.assertEqual(err, '')
        rsim.pump()
        res = self.a.get_route_traces()[-1]
        self.assertEqual(res['uid'], uid)
        return res

    def test_auto_circle_not_reached_then_dead(self):
        self.assertIs(self.a.db.iscall(DEST)[1], self.a.db.find_peer(self.B, 0))
        res = self.trace()
        self.assertEqual(res['status'], 'not_reached')
        self.assertEqual(res['text'], f'Route (DG): {self.A} {self.B} {self.C} {self.A} - {DEST} not reached, '
                                      f'turned at {self.C} (loop)')
        self.assertEqual(res['rtt'], 0.0)
        self.assertEqual(self.a.check.pairs[(DEST, self.B)].state, 'suspect')
        self.assertEqual(self.a.counters.get('nrr_looped_back'), 1)
        self.assertFalse(self.b.counters.get('nrr_looped_back'))
        self.assertFalse(self.c.counters.get('nrr_looped_back'))
        self.assertEqual(rsim.WIRE, [])
        self.trace()
        state = self.a.check.pairs[(DEST, self.B)]
        self.assertEqual((state.state, state.blocked), ('dead', True))

    def test_forced_first_hop_circle(self):
        res = self.trace(via=self.B)
        self.assertEqual(res['status'], 'not_reached')
        self.assertTrue(res['forced'])

    def test_two_hop_bounce_ends_as_timeout(self):
        # B routes DEST back over A: B drops it (TNN rxpp == topp), A sees a timeout, never 'ok'
        self.b.db.find_peer(self.C, 0).routes.pop(DEST, None)
        self.b.db.add_route(self.b.db.find_peer(self.A, 0), DEST, 150)
        self.a.nrr.timeout = 0
        res_uid, _err = self.a.route_trace(DEST, requester='AUTO')
        rsim.pump()
        self.assertEqual(self.a.get_route_traces(), [])
        self.assertEqual(self.b.counters.get('nrr_dropped'), 1)
        self.a.nrr.pending[res_uid]['started'] -= 5
        self.a.nrr.second_tick()
        res = self.a.get_route_traces()[-1]
        self.assertEqual(res['status'], 'timeout')
        self.assertEqual(self.a.check.pairs[(DEST, self.B)].state, 'suspect')


if __name__ == '__main__':
    unittest.main()
