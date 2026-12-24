"""KOORDINATION r50 (TestBBS-112 b): mails in the forward queue of a partner that is no longer entered logged
'Build FWD-Q> No BBS FWD-Q-CFG for <call>' as ERROR for every mail every minute. Now once per partner and run a
WARNING and a sysop PN (delete or route them), after that DEBUG only. Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS


def task(fwd_id, bid, call):
    row = [None] * 14
    row[0], row[1], row[9], row[13] = fwd_id, bid, call, 'F'
    return tuple(row)


def box(calls):
    b = object.__new__(BBS)
    b._logTag = 'T: '
    b._fwd_cfg, b._fwd_BBS_q = {}, {}
    tasks = [task(f'{i}_MD1BBS-{c}', f'{i}_MD1BBS', c) for i, c in enumerate(calls)]
    b._db = mock.Mock()
    b._db.pms_get_active_fwd_q.return_value = tasks
    b._db.bbs_get_outMsg_by_BID.return_value = [(t[1],) for t in tasks]
    b.send_sysop_msg = mock.Mock()
    return b


class TestGonePartner(unittest.TestCase):
    def run_build(self, b):
        with mock.patch.object(bbs_main, 'BBS_LOG') as log:
            b._build_new_fwd_Q_task()
        return log

    def test_once_per_partner_then_debug(self):
        b = box(['MD7OLD', 'MD7OLD', 'MD7OLD', 'MD8OLE'])
        log = self.run_build(b)
        log.error.assert_not_called()
        warn = [c[0][0] for c in log.warning.call_args_list]
        self.assertEqual(len(warn), 2, warn)
        self.assertIn('3 mails wait for MD7OLD', warn[0])
        self.assertEqual([c[1]['topic'] for c in b.send_sysop_msg.call_args_list],
                         ['MAILS FOR REMOVED PARTNER MD7OLD', 'MAILS FOR REMOVED PARTNER MD8OLE'])
        self.assertIn('Delete them or route them', b.send_sysop_msg.call_args_list[0][1]['msg'])
        log = self.run_build(b)                     # next minute: DEBUG only
        log.error.assert_not_called()
        log.warning.assert_not_called()
        self.assertEqual(b.send_sysop_msg.call_count, 2)
        self.assertTrue(any('MD7OLD' in c[0][0] for c in log.debug.call_args_list))

    def test_noted_again_after_the_mails_are_gone(self):
        b = box(['MD7OLD'])
        self.run_build(b)
        b._db.pms_get_active_fwd_q.return_value = []
        b._db.bbs_get_outMsg_by_BID.return_value = []
        self.run_build(b)
        self.assertEqual(b._gone_partner_noted, set())
        b._db = box(['MD7OLD'])._db
        self.run_build(b)
        self.assertEqual(b.send_sysop_msg.call_count, 2)

    def test_pn_error_does_not_stop_the_build(self):
        b = box(['MD7OLD'])
        b.send_sysop_msg.side_effect = RuntimeError('db')
        log = self.run_build(b)
        log.error.assert_not_called()


if __name__ == '__main__':
    unittest.main()
