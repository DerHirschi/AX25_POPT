"""R68 J1 (BBS hunt R68, KOORDINATION): the B1 budget (R67) sends hundreds of short mails to the worker, but the
encoder kept only CACHE_MAX (32) results - the older ones were pushed out before a queue build took them and were
encoded again (2000 mails: 7649 encodings), and the call to the partner waited B1_WAIT_S again and again (the
expired wait was deleted, the next build put it back with a new time). Now: every mail encoded once, results not
taken yet kept (bounded in bytes: the worker pauses), an expired wait stays expired until the mail is queued or
leaves the queue. Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import types
import unittest
from unittest.mock import patch

from bbs import bbs_bin_encode as be
from tests import test_bbs_fwd_window as fwt     # module import: its Box tests are not collected twice
from tests.test_bbs_b1_budget_r67 import QueueBuild

N = 2000


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Encoder(unittest.TestCase):
    def setUp(self):
        self.calls, self.starts = [], []
        self.clock = Clock()
        for p in (patch.object(be, 'SYNC_BUDGET_S', 0.0),             # every short mail goes to the worker
                  patch.object(be, 'time', types.SimpleNamespace(monotonic=self.clock), create=True),
                  patch.object(be, 'BBS_LOG'),
                  patch.object(be.BinEncoder, '_start', lambda _self: self.starts.append(1))):
            p.start()
            self.addCleanup(p.stop)
        self.enc = be.BinEncoder(encode=self.encode)
        self.mails = [(f'{n}_MD3BBS', f'T{n}', b'%06d' % n * 50) for n in range(N)]

    def encode(self, content, title):
        self.calls.append(title)
        return b'B1' + content

    def build(self) -> int:
        """ one queue build: the mails it got """
        self.enc.begin_round()
        return sum(self.enc.get(*m) is not None for m in self.mails)

    def test_2000_mails_each_encoded_once(self):
        self.assertEqual(self.build(), 0)
        self.enc._run()                                 # the worker makes all of them before the next build
        self.assertEqual(self.build(), N)
        self.assertEqual(len(self.calls), N)
        self.assertEqual(self.build(), N)                # asked in the last build: kept
        self.assertEqual(len(self.calls), N)
        self.enc.begin_round()                          # a build that asks for none: they all go
        self.enc.begin_round()
        self.assertEqual(len(self.enc._done), 0)

    def test_results_of_mails_gone_do_not_stall_the_worker(self):
        """ Testwache R68: the byte bound full of results nobody asks for any more """
        with patch.object(be, 'PENDING_MAX_BYTES', 30 * 1024):
            gone, still = self.mails[:200], self.mails[200:210]
            self.enc.begin_round()
            for m in gone + still:
                self.enc.get(*m)
            self.enc._run()                             # paused: the bound is full
            self.enc.begin_round()                      # the build that asked for gone + still
            for m in still:                             # the next build: the gone ones left the queue
                self.enc.get(*m)
            self.enc.begin_round()                      # results nobody asked for go, the worker goes on
            self.enc._run()
            self.assertEqual(sum(self.enc.get(*m) is not None for m in still), len(still))

    def test_untaken_bounded_in_bytes_worker_pauses_and_goes_on(self):
        with patch.object(be, 'PENDING_MAX_BYTES', 30 * 1024):
            self.build()
            self.enc._run()
            made = len(self.calls)
            self.assertLess(made, N)                    # paused near the bound
            self.assertLessEqual(self.enc._untaken_bytes(), 30 * 1024 + 400)
            got, self.starts[:] = self.build(), []
            self.assertEqual(got, made)
            self.enc._run()                             # (the next get started it; _start is a fake here)
            self.assertGreater(len(self.calls), made)
        self.assertEqual(len(set(self.calls)), len(self.calls))  # still no mail twice

    def test_a_result_never_taken_may_go(self):
        self.enc.get(*self.mails[0])
        self.enc._run()
        key = be._key(*self.mails[0])
        self.clock.t += be.PENDING_MAX_S + 1
        self.enc._prune()
        self.assertNotIn(key, self.enc._untaken)        # no longer held against the byte bound
        self.enc.begin_round()
        self.enc.begin_round()                          # a build that did not ask for it
        self.assertNotIn(key, self.enc._done)

class Box(QueueBuild):
    """ the queue build of bbs_main with many short mails, and the call's wait for them """

    def test_each_mail_encoded_once_with_more_than_the_cache(self):
        rows = [[f'{n:06d}MD3BBS-MD2BBS', f'{n:06d}MD3BBS', n, 'MD3USR', 'MD3BBS', 'MD3BBS', 'MD4ABC',
                 'MD2BBS', 'MD2BBS', 'MD2BBS', '20', f'Subj {n}', 'P', 'F', '0', None] for n in range(200)]
        self.bbs._db.pms_get_active_fwd_q.side_effect = lambda: [r for r in rows if r[1] not in self.q['bbs_fwd_q']]
        self.build()
        self.bbs._bin_encoder._run()
        self.build()
        self.assertEqual(len(self.q['bbs_fwd_q']), 200)
        self.assertEqual(self.q['b1_wait'], {})
        self.assertEqual(len(self.clock.calls), 200)

    def test_call_waits_once_not_again_and_again(self):
        t0 = fwt.ts(21, 12)
        self.run_at(t0, self.bbs._build_new_fwd_Q_task)
        self.assertTrue(self.run_at(t0 + 5, self.bbs._b1_pending, 'MD2BBS', self.q))
        late = t0 + self.bbs.B1_WAIT_S + 1
        self.assertFalse(self.run_at(late, self.bbs._b1_pending, 'MD2BBS', self.q))
        self.run_at(late + 1, self.bbs._build_new_fwd_Q_task)        # worker still busy: the mails still wait
        self.assertFalse(self.run_at(late + 2, self.bbs._b1_pending, 'MD2BBS', self.q))

    def test_wait_of_a_mail_gone_from_the_queue_goes(self):
        self.build()
        self.assertTrue(self.q['b1_wait'])
        self.bbs._db.pms_get_active_fwd_q.side_effect = lambda: []
        self.build()
        self.assertEqual(self.q['b1_wait'], {})


if __name__ == '__main__':
    unittest.main()
