"""R75 PRIO 127 a F5, KOORDINATION decision a (spec bbs_fwdneg.md 5.2): the step time of a negotiation starts when
our lines are acknowledged on L2, not when they are queued - on a busy digi channel the own sending ate the step of
the other side (B timed out while its summary was still on the air). A step waits at most STEP_HARD_S (3 x STEP_S)
from queueing; the whole negotiation stays at TOTAL_S. Without a connection that can tell (watch_l2) all is as
before. Invented calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from bbs import bbs_fwdneg as fn
from tests.test_bbs_fwdneg import A, B, PW, env_b, offer_a

GREETING = 'PoPT 2.127.58 [PoPTBOX-2.127.58-BFMH$]\r'


class Conn:
    def __init__(self, left=0):
        self.left = left

    def _tx_pending_bytes(self):
        return self.left


def b_waiting(conn=None):
    """ side B after its NEG HELLO, queued at 0 """
    b = fn.NegB(A, env_b(), now=0)
    if conn is not None:
        b.watch_l2(conn)
    assert b.start('FWDNEG 1', 0)[0].startswith('NEG HELLO')
    return b


class TestStepTimer(unittest.TestCase):
    def test_without_l2_as_before(self):
        b = b_waiting()
        self.assertEqual(b.tick(fn.STEP_S - 1), [])
        self.assertEqual(b.tick(fn.STEP_S + 1), ['NEG NO timeout'])

    def test_waits_while_not_acknowledged(self):
        conn = Conn(left=40)
        b = b_waiting(conn)
        for t in (fn.STEP_S + 1, 2 * fn.STEP_S, fn.STEP_HARD_S - 1):
            b.l2_check(conn, t)
            self.assertEqual(b.tick(t), [], t)
        conn.left = 0
        b.l2_check(conn, 300)                                   # acknowledged at 300 s
        self.assertEqual(b.tick(300 + fn.STEP_S - 1), [])
        self.assertEqual(b.tick(300 + fn.STEP_S + 1), ['NEG NO timeout'])

    def test_hard_limit_for_a_hanging_link(self):
        conn = Conn(left=40)
        b = b_waiting(conn)
        b.l2_check(conn, fn.STEP_HARD_S)
        self.assertEqual(b.tick(fn.STEP_HARD_S), [])
        self.assertEqual(b.tick(fn.STEP_HARD_S + 1), ['NEG NO timeout'])
        self.assertEqual((b.state, b.reason), (fn.S_ABORT, fn.R_TIMEOUT))
        self.assertEqual(fn.STEP_HARD_S, 3 * fn.STEP_S)

    def test_total_still_counts(self):
        conn = Conn(left=40)
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=0)
        a.watch_l2(conn)
        a.greeting(GREETING, 0)
        a._start = -fn.TOTAL_S                                  # 10 minutes are over
        self.assertEqual(a.tick(1), ['NEG NO timeout'])

    def test_an_answer_ends_the_wait(self):
        conn = Conn(left=40)
        a = fn.NegA(B, offer_a(), ('AUTH', PW), now=0)
        a.watch_l2(conn)
        a.greeting(GREETING, 0)
        a.feed('NEG HELLO 1 0115244939', 50)                    # B got FWDNEG: the step of A runs again
        conn.left = 0
        a.l2_check(conn, 60)                                    # the AUTH line acknowledged
        self.assertEqual(a.tick(60 + fn.STEP_S - 1), [])
        self.assertEqual(a.tick(60 + fn.STEP_S + 1), ['NEG NO timeout'])

    def test_no_endless_wait_on_unreadable_buffers(self):
        for left in (None, mock.Mock(), 'x', True):
            with self.subTest(left=left):
                conn = Conn(left=left)
                b = b_waiting(conn)
                b.l2_check(conn, 1)
                self.assertEqual(b.tick(fn.STEP_S + 1), ["NEG NO timeout"])      # from queueing at 0, as before
        broken = mock.Mock()
        broken._tx_pending_bytes.side_effect = OSError('gone')
        b = b_waiting(broken)
        b.l2_check(broken, 1)
        self.assertEqual(b.tick(fn.STEP_S + 1), ["NEG NO timeout"])

    def test_watch_only_with_a_buffer_reading(self):
        b = fn.NegB(A, env_b(), now=0)
        self.assertFalse(b.watch_l2(object()))
        self.assertTrue(b.watch_l2(Conn()))


class TestOverTheAir(unittest.TestCase):
    """ KOORDINATION: every seed of the radio model green, also over a digipeater; the longest run under TOTAL_S """
    def test_every_seed(self):
        from tests.test_proto_bbs_fwdneg import radio_run
        times, bad = [], []
        for hoeren, seeds in (('digi', range(3, 55)), ('alle', range(1, 7)), ('versteckt', range(1, 7))):
            for seed in seeds:
                a, b, took = radio_run(hoeren, seed)
                times.append(took)
                if (a.state, b.state) != (fn.S_DONE, fn.S_DONE):
                    bad.append((hoeren, seed, a.reason, b.reason))
        self.assertEqual(bad, [])
        self.assertLess(max(times), fn.TOTAL_S)


if __name__ == '__main__':
    unittest.main()
