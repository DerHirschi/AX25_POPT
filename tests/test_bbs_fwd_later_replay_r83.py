"""
R83 user finding, replay of the live pattern (anonymised, bbs_forward.md 3.4.1) with the real BBSConnection: every
run (about every 6 min) the session is "FWD [M] > P", the FBB partner answers 'FS =' (or nothing for M), then
"FWD [] > P", the partner's FF and our FQ. Before, M went on like this for days. Now M is given up after the limit
and not offered again; counter: '=' once, then '+' sends it. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from test_bbs_fwd_w0rli_flow import Box, FlowEnv, take

SID_FBB = '[FBB-7.0.10-AB1FHMRX$]'
GREETING = f'{SID_FBB}\rMD2BBS BBS>\r'.encode()
M = '2725_MD5BBS'
RUN_S = 6 * 60


class LiveBox(Box):
    """ the queue as the BBS keeps it: 'SW' goes back to 'S=' at the session end and is offered again; a given-up
        entry ('EL') stays out (BBS._process_bbs_next_fwd_q takes 'F' / 'S=' only) """
    def __init__(self, mails):
        super().__init__('MD2BBS', mails=mails)
        self.flags = {bid: 'F' for bid in self.queue}
        self.offers = 0
        self.tries = 0
        real = object.__new__(BBS)
        real._db = mock.Mock(bbs_fwd_q_tries=lambda _f: self.tries)
        self.real = real
        self.bbs.note_fwd_later = real.note_fwd_later
        self.bbs.send_sysop_msg = lambda topic, msg: self.sysop.append(msg)

    def _ack(self, fwd_id, flag):
        super()._ack(fwd_id, flag)
        self.flags[fwd_id.rsplit('-', 1)[0]] = flag
        if flag != 'SW':
            self.real.__dict__.get('_fwd_later_c', {}).pop(fwd_id, None)

    def next_run(self):
        for bid, flag in self.flags.items():
            if flag == 'SW':
                self.flags[bid] = 'S='
                self.tries += 1
        self.next_q = [bid for bid, flag in self.flags.items() if flag in ('F', 'S=')]


class Replay(FlowEnv):
    def setUp(self):
        super().setUp()
        self.now = 1_800_000_000.0
        patch = mock.patch('bbs.bbs_main.time.time', lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)

    def run_session(self, box, answer=b'FS =\r'):
        """ one run of the live log; True when M was offered """
        box.next_run()
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        out = take(conn)
        offered = M.encode() in out
        if offered:
            box.offers += 1
            self.feed(fwd, answer)
            take(conn)
        if not fwd.is_closed():
            self.feed(fwd, b'FF\r')
            self.assertIn(b'FQ', take(conn))
        self.assertTrue(fwd.is_closed())
        self.now += RUN_S
        return offered

    def test_always_later_not_offered_after_the_limit(self):
        box = LiveBox([('B', 'ROUTING', 'WW', 'MD6NBR', M)])
        runs = 3 * 24 * 3600 // RUN_S                       # three days of runs every 6 min
        offered = [self.run_session(box) for _ in range(runs)]
        limit = min(BBSConnection.FWD_LATER_MAX_TRY, BBSConnection.FWD_LATER_MAX_H * 3600 // RUN_S + 1)
        self.assertEqual(box.offers, limit)                  # before: every run (720)
        self.assertFalse(any(offered[limit:]))
        self.assertEqual(box.acks[M], 'EL')
        self.assertEqual(len(box.sysop), 1)                  # one sysop PN, not one per run
        self.assertIn(M, box.sysop[0])

    def test_no_answer_for_the_mail_same_limit(self):
        box = LiveBox([('B', 'ROUTING', 'WW', 'MD6NBR', M)])
        for _ in range(BBSConnection.FWD_LATER_MAX_TRY + 5):
            self.run_session(box, answer=b'FS \r')
        self.assertEqual(box.acks[M], 'EL')
        self.assertLessEqual(box.offers, BBSConnection.FWD_LATER_MAX_TRY)

    def test_counter_later_once_then_accepted(self):
        box = LiveBox([('B', 'ROUTING', 'WW', 'MD6NBR', M)])
        self.assertTrue(self.run_session(box))
        self.assertEqual(box.acks[M], 'SW')
        box.next_run()
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertIn(M.encode(), take(conn))                # offered again
        self.feed(fwd, b'FS +\r')
        self.assertIn(f'Test {M}'.encode(), take(conn))      # and sent
        self.feed(fwd, b'FF\r')
        self.assertEqual(box.acks[M], 'S+')
        self.assertEqual(box.sysop, [])

    def test_other_mails_of_the_partner_go_on(self):
        other = '2726_MD1BBS'
        box = LiveBox([('B', 'ROUTING', 'WW', 'MD6NBR', M), ('P', 'MD3USR', 'MD2BBS', 'MD4ABC', other)])
        box.next_run()
        fwd, conn = self.master(box)
        self.feed(fwd, GREETING)
        self.assertIn(other.encode(), take(conn))
        self.feed(fwd, b'FS =+\r')                           # the bulletin later, the PN taken
        self.assertIn(f'Test {other}'.encode(), take(conn))
        self.assertEqual(box.acks[M], 'SW')


if __name__ == '__main__':
    unittest.main()
