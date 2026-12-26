"""TESTBBS>BBS-52/53 B2: since the B1 encoding of a long mail runs in the background (TESTBBS>BBS-45 F1), the call to
the partner started before that PN was queued; the first block went without it although 'PN before bulletins'
(pn_prio) was on; with pn_prio off the send limit ended the session after the first block and the mail missed the
call altogether (BBS-53). A new call now waits for any mail in the B1 encoder, at most B1_WAIT_S."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock

from bbs.bbs_main import BBS
from tests import test_bbs_fwd_window as fwt     # module import: its Box tests are not collected twice

ts = fwt.ts


class PnWait(unittest.TestCase):
    at, run_at = fwt.Box.at, fwt.Box.run_at

    def setUp(self):
        fwt.Box.setUp(self)
        self.bbs._st = MagicMock()
        self.bbs._st.return_value.is_blocked.return_value = False
        self.q = self.bbs._fwd_BBS_q['MD2BBS']
        self.t0 = ts(21, 12)

    def tasks(self, when):
        self.run_at(when, self.bbs._check_new_port_task)
        return self.bbs._fwd_ports[0]['block_fwd_tasks']

    def test_call_waits_for_the_pn(self):
        self.q['b1_wait'] = {'P2': self.t0}
        self.assertEqual(self.tasks(self.t0 + 5), [])
        self.assertEqual(self.q['bbs_fwd_next_q'], [], 'no block built without the PN')

    def test_pn_ready_call_goes(self):
        self.q['b1_wait'] = {'P2': self.t0}
        self.q['b1_wait'].pop('P2')                  # what _build_new_fwd_Q_task does when it queues P2
        self.assertEqual(self.tasks(self.t0 + 5), ['MD2BBS'])

    def test_waits_at_most(self):
        self.q['b1_wait'] = {'P2': self.t0}
        self.assertEqual(self.tasks(self.t0 + BBS.B1_WAIT_S + 1), ['MD2BBS'])
        # R68 J1: the expired entry stays (a queue build must not start the wait again); it goes when the mail
        # is queued or leaves the queue (_b1_wait_prune)
        self.assertEqual(self.q['b1_wait'], {'P2': self.t0})

    def test_without_pn_prio_waits_too(self):
        """ TESTBBS>BBS-53: with pn_prio off the mail missed the call too (send limit after the first block) """
        self.cfg['pn_prio'] = False
        self.q['b1_wait'] = {'P2': self.t0}
        self.assertEqual(self.tasks(self.t0 + 5), [])

    def test_bulletin_waits_too(self):
        self.q['b1_wait'] = {'B2': self.t0}
        self.assertEqual(self.tasks(self.t0 + 5), [])

    def test_running_block_not_held(self):
        """ a next queue already built (e.g. a failed call) goes as before """
        self.q['b1_wait'] = {'P2': self.t0}
        self.q['bbs_fwd_next_q'] = ['B1']
        self.assertEqual(self.tasks(self.t0 + 5), ['MD2BBS'])


class BuildMarks(unittest.TestCase):
    """ _build_new_fwd_Q_task notes a PN left out for the background encoder and clears it once queued """
    at, run_at = fwt.Box.at, fwt.Box.run_at

    def setUp(self):
        fwt.Box.setUp(self)
        self.q = self.bbs._fwd_BBS_q['MD2BBS']
        self.q['bbs_fwd_q'] = {}
        self.bbs._pms_cfg['bin_mode'] = True
        row = ['P3-MD2BBS', 'P3', 'M1', 'MD3USR', 'MD1BBS', 'MD1BBS', 'MD4ABC', 'MD2BBS', 'MD2BBS', 'MD2BBS',
               '30000', 'Subj', 'P', 'F', '0', None]
        self.bbs._db = MagicMock()
        self.bbs._db.pms_get_active_fwd_q.return_value = [row]
        self.bbs._db.bbs_get_outMsg_by_BID.return_value = [('P3', 'Subj', b'Subj\r\n', b'x' * 30000)]

    def build(self, enc_result):
        self.bbs._bin_encode = MagicMock(return_value=enc_result)
        self.run_at(ts(21, 12), self.bbs._build_new_fwd_Q_task)

    def test_left_out_then_queued(self):
        self.build(None)
        self.assertIn('P3', self.q['b1_wait'])
        self.assertNotIn('P3', self.q['bbs_fwd_q'])
        self.build(b'\x01encoded')
        self.assertIn('P3', self.q['bbs_fwd_q'])
        self.assertEqual(self.q['b1_wait'], {})

    def test_bulletin_marked_too(self):
        self.bbs._db.pms_get_active_fwd_q.return_value[0][12] = 'B'
        self.build(None)
        self.assertIn('P3', self.q['b1_wait'])


if __name__ == '__main__':
    unittest.main()
