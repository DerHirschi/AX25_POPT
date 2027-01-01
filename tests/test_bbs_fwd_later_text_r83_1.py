"""
R83-1 C12 (KOORDINATION>CORE-354, user 01.01.): the sysop mail of a forward given up with 'EL' (bbs_spn_later) said
'953 times ... for 0 h' - the count came from the column try (every '=' answer ever, kept over months), the hours
only from the first answer of this run. Now: 'N times in all, M of them since <time of the first one of this run>',
11 languages. Harness of tests/test_bbs_fwd_later_limit_r83 (real note_fwd_later / fwd_later_run). Calls invented.
"""
import time
import unittest
from unittest import mock

from cfg.string_tab_bbs_spn import SPN
from test_bbs_fwd_later_limit_r83 import Base, FakeDB, M, P, fid


class TestLaterText(Base):
    def setUp(self):
        super().setUp()
        self.db = FakeDB(tries=118)                                    # 118 answers before this run
        self.real._db = self.db
        self.bbs.fwd_later_run = self.real.fwd_later_run
        # the partner warning is throttled per partner for the process: here plain, so no later module loses it
        patch = mock.patch('bbs.bbs_fwd_connection.log_throttled',
                           lambda log, level, _key, text, *a, **k: log.log(level, text))
        patch.start()
        self.addCleanup(patch.stop)

    def msg(self):
        self.bbs.send_sysop_msg.assert_called_once()
        return self.bbs.send_sysop_msg.call_args.kwargs['msg']

    def test_in_all_and_this_run_apart(self):
        first = self.now + 0.1 * 3600                                  # the first '=' of this run
        self.session()
        with self.assertLogs('BBS', 'WARNING'):
            self.session()                                             # 120 in all: given up
        text = self.msg()
        since = time.strftime('%Y-%m-%d %H:%M', time.localtime(first))
        self.assertIn(P, text)
        self.assertRegex(text, r'\b120\b')
        self.assertIn(since, text)
        self.assertRegex(text, r'\b2\b')                               # of this run
        self.assertNotIn(' 0 h', text)

    def test_run_count_and_reset(self):
        self.real.note_fwd_later(fid(M))
        self.now += 7200
        self.real.note_fwd_later(fid(M))
        self.assertEqual(self.real.fwd_later_run(fid(M)), (2, 1_800_000_000.0))
        self.assertEqual(self.real.fwd_later_run('none'), (0, 0.0))

    def test_texts_11_languages_with_both_numbers(self):
        texts = SPN['bbs_spn_later']
        self.assertEqual(len(texts), 11)
        for i, text in enumerate(texts):
            with self.subTest(lang=i):
                out = text.format('BID', 'FID', 'MD7BOX', 953, 2, '2027-01-01 20:00')
                for part in ('953', ' 2', '2027-01-01 20:00', 'MD7BOX', '(EL)'):
                    self.assertIn(part, out)


if __name__ == '__main__':
    unittest.main()
