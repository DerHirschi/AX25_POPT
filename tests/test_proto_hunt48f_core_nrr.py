"""
Testwache hunt R48 final (H48F-CORE): NRR next to the not_reached regression (NETROM-108/109): several requests
at once, uid wrap, TTL at the end, late answers, CLI delivery. Helpers of tests/test_proto_hunt48_nrr_loop.py.

Classes whose name ends in 'Red' document findings (fail on d1e7cd9d6):
H48F-CORE-6  an answer to us whose uid is no pending request (late after the timeout, or unknown) is stored as a
             second result 'ok' with destination '?' (results list / GUI trace row green, change log '?: ...')
Calls invented (MD<n>xxx).
"""
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from tests.test_proto_hunt48_nrr_loop import _Base, entry, ME, N1, N2, DEST, DEST2


class TestSeveralAtOnce(_Base):

    def test_two_destinations_answers_in_reverse_order(self):
        uid1, uid2 = self.request(DEST), self.request(DEST2)
        self.answer(uid2, dest=DEST2)
        self.answer(uid1, dest=DEST)
        res = {r['uid']: r for r in self.results()}
        self.assertEqual((res[uid1]['status'], res[uid1]['dest']), ('ok', DEST))
        self.assertEqual((res[uid2]['status'], res[uid2]['dest']), ('ok', DEST2))
        self.assertFalse(self.nrr.pending)

    def test_crossed_answer_is_not_ok_and_the_other_stays_pending(self):
        uid1, uid2 = self.request(DEST), self.request(DEST2)
        self.answer(uid1, dest=DEST2)               # uid of the DEST request, turned by DEST2
        res = self.results()[-1]
        self.assertEqual((res['uid'], res['status']), (uid1, 'not_reached'))
        self.assertIn(uid2, self.nrr.pending)
        self.answer(uid2, dest=DEST2)
        self.assertEqual(self.results()[-1]['status'], 'ok')

    def test_loop_for_one_destination_does_not_touch_the_other(self):
        uid1, uid2 = self.request(DEST), self.request(DEST2)
        self.loop3(uid2, dest=DEST)                 # uid of DEST2, but L3 destination DEST: no match
        self.assertEqual(self.results(), [])
        self.assertEqual(set(self.nrr.pending), {uid1, uid2})
        self.loop3(uid1, dest=DEST)
        self.assertEqual([r['uid'] for r in self.results()], [uid1])
        self.assertIn(uid2, self.nrr.pending)


class TestUidAndTtl(_Base):

    def test_uid_wraps_to_one_never_zero(self):
        self.nrr._uid = 0xFFFF
        uid = self.request()
        self.assertEqual(uid, 1)
        self.answer(uid)
        self.assertEqual(self.results()[-1]['status'], 'ok')

    def test_uid_ffff_answer_matched(self):
        self.nrr._uid = 0xFFFE
        uid = self.request()
        self.assertEqual(uid, 0xFFFF)
        self.loop2(uid)
        self.assertEqual(self.results()[-1]['status'], 'not_reached')

    def test_loop_back_with_ttl_1_still_ends_here(self):
        uid = self.request()
        self.rx(N1, ME, DEST, uid, [entry(ME, 3), entry(N1, 2)], ttl=1)
        self.assertEqual(self.results()[-1]['status'], 'not_reached')
        self.assertEqual(self.sent, [])

    def test_answer_with_ttl_1(self):
        uid = self.request()
        self.rx(N1, DEST, ME, uid, [entry(ME, 5), entry(N1, 4), entry(DEST, 3, echo=True), entry(N1, 2)], ttl=1)
        self.assertEqual(self.results()[-1]['status'], 'ok')

    def test_ttl_0_is_dropped_quietly(self):
        """lifetime gone on the last hop (nrr.rx as TNN nrr_rx: ttl already decremented, 0 ends it): nothing is
        sent on, no result; the request ends as timeout later"""
        uid = self.request()
        self.rx(N1, ME, DEST, uid, [entry(ME, 2), entry(N1, 1)], ttl=0)
        self.rx(N1, DEST, ME, uid, [entry(ME, 4), entry(N1, 3), entry(DEST, 2, echo=True), entry(N1, 1)], ttl=0)
        self.assertEqual((self.results(), self.sent), ([], []))
        self.assertIn(uid, self.nrr.pending)


class TestCliDelivery(_Base):

    def test_cli_waiter_gets_only_its_own_result(self):
        from cli.cli_commands.cli_cmd_routing import CliCmdRouting
        uid1 = self.request(DEST, requester='MD5USR')
        uid2 = self.request(DEST2, requester='GUI')
        cmd = CliCmdRouting.__new__(CliCmdRouting)
        cmd._pending_traces = {uid1: __import__('time').time()}
        cmd._trace_seq = 0
        cmd._engine = lambda: self.eng
        cmd._prefix = lambda engine: ''
        self.eng.get_route_traces = self.nrr.get_results
        self.loop3(uid2, dest=DEST2)
        self.loop3(uid1, dest=DEST)
        out = cmd.cron()
        self.assertIn(f'{DEST} not reached', out)
        self.assertNotIn(DEST2, out)


class TestLateAnswerRed(_Base):
    """H48F-CORE-6"""

    def test_late_answer_after_timeout_gives_no_ok_row(self):
        self.nrr.timeout = 0
        uid = self.request()
        self.nrr.pending[uid]['started'] -= 5
        self.nrr.second_tick()
        self.answer(uid)
        self.assertEqual([r['status'] for r in self.results()], ['timeout'])

    def test_unknown_uid_answer_gives_no_ok_row(self):
        self.answer(4711)
        self.assertNotIn('ok', [r['status'] for r in self.results()])


if __name__ == '__main__':
    unittest.main()
