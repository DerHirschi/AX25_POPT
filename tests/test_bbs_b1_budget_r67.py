"""Umstiegstest MD2BBS (R67): after an update the box had 201 mails waiting; the queue build encoded every short mail
(B1, up to SYNC_MAX) at once in the core tasker: 6 to 30 s stand still of the station (about 50 ms a mail here, a Pi
is several times slower). Now one queue build encodes at once only until SYNC_BUDGET_S is spent; the rest goes to the
background worker and is queued when ready (same way as a long mail). Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import types
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_bin_encode as be
from tests import test_bbs_fwd_window as fwt     # module import: its Box tests are not collected twice

SHORT = b'Zeile 1234567890 abcdefghijklmnopqrstuvwxyz\r\n' * 60          # 2.7 kB, under SYNC_MAX


class Clock:
    """ fake monotonic clock: every encoding takes `step` seconds """
    def __init__(self, step):
        self.now = 100.0
        self.step = step
        self.calls = []

    def __call__(self):
        return self.now

    def encode(self, content, title):
        self.calls.append(title)
        self.now += self.step
        return b'B1:' + title.encode()


class Budget(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(0.125)
        p = patch.object(be, 'time', types.SimpleNamespace(monotonic=self.clock), create=True)
        p.start()
        self.addCleanup(p.stop)
        self.enc = be.BinEncoder(encode=self.clock.encode)
        self.enc._start = MagicMock()                       # worker run by hand in the test

    def test_short_mails_at_once_only_within_the_budget(self):
        self.enc.begin_round()
        got = [self.enc.get(f'{n}_MD2BBS', f'T{n}', SHORT) for n in range(6)]
        self.assertEqual(got[:3], [b'B1:T0', b'B1:T1', b'B1:T2'])        # 0.25 s < SYNC_BUDGET_S, after 3: spent
        self.assertEqual(got[3:], [None, None, None])                   # left for the worker
        self.assertTrue(self.enc.busy())
        self.assertEqual(self.clock.calls, ['T0', 'T1', 'T2'])

    def test_next_round_has_a_new_budget(self):
        self.enc.begin_round()
        for n in range(4):
            self.enc.get(f'{n}_MD2BBS', f'T{n}', SHORT)
        self.enc.begin_round()
        self.assertEqual(self.enc.get('9_MD2BBS', 'T9', SHORT), b'B1:T9')

    def test_deferred_short_mail_comes_from_the_worker_once(self):
        self.enc.begin_round()
        for n in range(4):
            self.enc.get(f'{n}_MD2BBS', f'T{n}', SHORT)
        self.enc._run()                                     # the worker encodes T3
        self.enc.begin_round()
        self.clock.calls.clear()
        self.assertEqual(self.enc.get('3_MD2BBS', 'T3', SHORT), b'B1:T3')
        self.assertEqual(self.enc.get('3_MD2BBS', 'T3', SHORT), b'B1:T3')   # second partner: no new encoding
        self.assertEqual(self.clock.calls, [])

    def test_without_begin_round_the_budget_stays_spent(self):
        """ guard: begin_round is what opens the budget again (the queue build calls it) """
        for n in range(3):
            self.enc.get(f'{n}_MD2BBS', f'T{n}', SHORT)
        self.assertIsNone(self.enc.get('5_MD2BBS', 'T5', SHORT))


class QueueBuild(unittest.TestCase):
    """ _build_new_fwd_Q_task with many short mails: a few at once, the rest after the worker, none lost """
    at, run_at = fwt.Box.at, fwt.Box.run_at

    def setUp(self):
        fwt.Box.setUp(self)
        self.q = self.bbs._fwd_BBS_q['MD2BBS']
        self.q['bbs_fwd_q'] = {}
        self.bbs._pms_cfg['bin_mode'] = True
        self.bbs._tasker_q_prio = []
        self.bbs._tasker_q = []
        rows = [[f'{n:06d}MD3BBS-MD2BBS', f'{n:06d}MD3BBS', n, 'MD3USR', 'MD3BBS', 'MD3BBS', 'MD4ABC',
                 'MD2BBS', 'MD2BBS', 'MD2BBS', str(len(SHORT)), f'Subj {n}', 'P', 'F', '0', None]
                for n in range(20)]
        self.bbs._db = MagicMock()
        self.bbs._db.pms_get_active_fwd_q.side_effect = lambda: [r for r in rows if r[1] not in self.q['bbs_fwd_q']]
        self.bbs._db.bbs_get_outMsg_by_BID.side_effect = lambda bids: [
            (b, f'Subj {int(b[:6])}', f'Subj {int(b[:6])}\r\n'.encode(), SHORT) for b in bids]
        self.clock = Clock(0.125)
        for p in (patch.object(be, 'time', types.SimpleNamespace(monotonic=self.clock), create=True),
                  patch('bbs.bbs_main.encode_fa_header',
                        side_effect=lambda mail_content, title: self.clock.encode(mail_content, title)),
                  patch.object(be.BinEncoder, '_start', lambda _self: None)):
            p.start()
            self.addCleanup(p.stop)

    def build(self):
        self.run_at(fwt.ts(21, 12), self.bbs._build_new_fwd_Q_task)

    def test_first_build_stays_within_the_budget(self):
        self.build()
        self.assertEqual(len(self.clock.calls), 3)
        self.assertEqual(len(self.q['bbs_fwd_q']), 3)
        self.assertEqual(len(self.q['b1_wait']), 17)            # a call waits for them (B2)

    def test_all_queued_after_the_worker_each_encoded_once(self):
        self.build()
        self.bbs._bin_encoder._run()                            # worker: the 17 left, then the ready callback
        self.assertIn('_build_new_fwd_Q', self.bbs._tasker_q_prio)
        self.build()
        self.assertEqual(len(self.q['bbs_fwd_q']), 20)
        self.assertEqual(self.q['b1_wait'], {})
        self.assertEqual(sorted(self.clock.calls), sorted(f'Subj {n}' for n in range(20)))


if __name__ == '__main__':
    unittest.main()
