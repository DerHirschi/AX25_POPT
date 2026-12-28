"""Gap audit R78 C6 (doc/protokolle/bbs_forward.md 5, passive forward; bbs/bbs_passive_fwd.py): the limits no test
held yet - a heard session without frames for IDLE_S (10 min) is dropped, the buffered bytes of all sessions stay
under BYTES_MAX (2 MB: the biggest session goes), and every drop reason counts as 'drop_<reason>' in stats() (the
counters of the GUI), never as a PN. Calls MD<n>xxx (the frames of tests/test_bbs_passive_fwd)."""
import random
import unittest
from unittest import mock

import cli  # noqa: F401
from bbs import bbs_passive_fwd as pf
from tests.test_bbs_passive_fwd import A, B, SID_B1, Air, Base, FakeBBS, bin_mail, mail_text, proposals

T0 = 1_800_000_000.0


class Limits(Base):
    def half_session(self, size=3000):
        """ SID, proposal, FS + and the first part of the mail - then the line is quiet """
        air = Air()
        air.sabm()
        air.send(B, SID_B1)
        air.send(A, SID_B1 + proposals(b'FA B MD5USR WW TEST 501_MD2AAA 300'))
        air.send(B, b'FS +\r')
        rnd = random.Random(5)
        noise = bytes(rnd.randrange(33, 123) for _ in range(size))     # hardly compressible
        mail = bin_mail(mail_text(b'501_MD2AAA', noise), b1=True)
        air.send(A, mail[:len(mail) // 2])
        p = pf.PassiveForward(FakeBBS())
        p.refresh(force=True)
        for f in air.frames:
            p.on_frame(f)
        return p

    def test_spec_values(self):
        self.assertEqual(pf.IDLE_S, 600)
        self.assertEqual(pf.BYTES_MAX, 2_000_000)

    def test_quiet_session_dropped_after_idle_s(self):
        p = self.half_session()
        p.cron(T0)
        self.assertEqual(len(p._sessions), 1)
        p.cron(T0 + pf.IDLE_S - 1)
        self.assertEqual(len(p._sessions), 1)
        self.assertNotIn('drop_' + pf.DROP_INCOMPLETE, p.stats())
        p.cron(T0 + pf.IDLE_S + 1)
        self.assertEqual(p._sessions, {})
        self.assertEqual(p.stats().get('drop_' + pf.DROP_INCOMPLETE), 1)

    def test_bytes_over_the_bound_drop_the_session(self):
        with mock.patch.object(pf, 'BYTES_MAX', 1500):          # the rule; the value is test_spec_values
            p = self.half_session(size=6000)
            p.cron(T0)
        self.assertEqual(p._sessions, {})
        self.assertEqual(p.stats().get('drop_' + pf.DROP_LIMIT), 1)

    def test_under_the_bound_kept(self):
        p = self.half_session(size=6000)
        p.cron(T0)
        self.assertEqual(len(p._sessions), 1)
        self.assertGreater(next(iter(p._sessions.values())).size(), 1500)     # the mail is buffered
        self.assertNotIn('drop_' + pf.DROP_LIMIT, p.stats())


class Counters(Base):
    def test_every_reason_counts_in_stats_and_logs_at_info(self):
        reasons = [v for k, v in vars(pf).items() if k.startswith('DROP_')]
        self.assertEqual(sorted(reasons), sorted(['gap', 'checksum', 'incomplete', 'limit', 'queue', 'have',
                                                  'parse', 'service']))      # service: NETX S1
        for reason in reasons:
            pf._STATS.drop(reason, '601_MD2AAA')
        stats = pf.PassiveForward.stats()
        self.assertEqual({k: v for k, v in stats.items() if k.startswith('drop_')},
                         {'drop_' + r: 1 for r in reasons})
        infos = [c for c in pf.BBS_LOG.info.call_args_list if 'dropped' in str(c)]
        self.assertEqual(len(infos), len(reasons))
        self.assertFalse(pf.BBS_LOG.warning.called)


if __name__ == '__main__':
    unittest.main()
