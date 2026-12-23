"""
Testwache, independent cases for R44 FWDNEG with a BBS login password (DEV-BBS 91ab6c9ba, sketch
SKIZZE_FWDNEG_LOGIN_R44: PLAN-PROTOKOLL MUSS 1/2, SOLL 3, KANN 4; SECURITY a-g). Line ends and packet borders as
they come on air and over telnet, SID answers of other boxes, lines behind the end, long digits.
Calls and passwords invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from tests.log_assert import assert_no_logs
try:
    from bbs import bbs_user_login as ul
    from tests.test_bbs_fwdneg_login import Base, SID
    HAVE_FL = True
except ImportError:         # stand without R44 FWDNEG-Login (91ab6c9ba)
    HAVE_FL = False
    Base, SID = unittest.TestCase, ''


@unittest.skipUnless(HAVE_FL, "R44 FWDNEG-Login not in this stand")
class TestLineEnds(Base):
    def _negotiates(self, chunks):
        c, sent = self.box()
        sent.clear()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            for chunk in chunks:
                self.feed(c, chunk)
        self.assertIsNotNone(c._fwdneg, chunks)
        self.assertTrue(self.text(sent).startswith('NEG HELLO 1 '), chunks)
        self.assertEqual(self.kinds(), [], chunks)

    def test_crlf(self):
        """ telnet clients end lines with CR LF """
        for raw in (b'FWDNEG 1\r\n',):
            with self.subTest(raw=raw):
                ul.reset()
                self.reports.clear()
                self._negotiates([raw])

    @unittest.expectedFailure   # TESTWACHE 23.12. (BBS-FL1): _fwdneg_at_login checks the packet, not the line - a
    # line in pieces (node chains re-packet L4 data, telnet segments) or more lines in one packet go to the login check
    # as a failed login ('BBS login (MD5) ... failed'), so FWDNEG through a node chain can fail and count
    def test_split_over_packets(self):
        """ the line comes in two or more AX.25 packets """
        for chunks in ([b'FWD', b'NEG 1\r'], [b'FWDNEG ', b'1', b'\r'], [bytes([x]) for x in b'FWDNEG 1\r']):
            with self.subTest(chunks=chunks):
                ul.reset()
                self.reports.clear()
                self._negotiates(chunks)

    @unittest.expectedFailure   # TESTWACHE 23.12. (BBS-FL1): _fwdneg_at_login checks the packet, not the line - a
    # line in pieces (node chains re-packet L4 data, telnet segments) or more lines in one packet go to the login check
    # as a failed login ('BBS login (MD5) ... failed'), so FWDNEG through a node chain can fail and count
    def test_whole_negotiation_byte_by_byte(self):
        """ A's lines reach B one octet per packet: the negotiation still ends, no login try """
        c, sent = self.box()
        feed = self.feed
        self.feed = lambda cc, raw: [feed(cc, bytes([x])) for x in raw]
        try:
            a, _wire = self.talk(c, sent)
        finally:
            self.feed = feed
        self.assertEqual(len(self.drafts), 1)
        self.assertEqual(self.kinds(), [])
        self.assertFalse(c._user_login_done)
        self.assertEqual(c._crone_state_index, 100)


@unittest.skipUnless(HAVE_FL, "R44 FWDNEG-Login not in this stand")
class TestSidAnswers(Base):
    def test_sid_answers_are_refused_not_counted(self):
        """ MUSS 2: a SID in the answer is never a login try - also alone, with BayCom blocks, lower case hex """
        for raw in (b'[FBB-7.0.10-AB1FHMRX$]\r',
                    b'[FBB-7.0.10-AB1FHMRX$] 12345 67890 13579 24680 11223\r',
                    b'[BPQ-6.0.24.1-B1FIHJM$] 0123456789ABCDEF0123456789ABCDEF\r',
                    SID.encode() + b'\r'):
            with self.subTest(raw=raw):
                ul.reset()
                self.reports.clear()
                c, sent = self.box()
                self.feed(c, raw)
                self.assertNotIn(('bbs_login', 'login_fail'), self.kinds())
                self.assertIn(('bbs_login', 'fwd_refused'), self.kinds())
                self.assertFalse(c._user_login_done)
                self.assertEqual(c._crone_state_index, 100)


@unittest.skipUnless(HAVE_FL, "R44 FWDNEG-Login not in this stand")
class TestAfterTheEnd(Base):
    def test_no_line_after_a_failed_negotiation(self):
        """ g: wrong password, then more lines in the same packet - nothing answered after NEG NO """
        c, sent = self.box()
        a, wire = self.talk(c, sent, secret=('AUTH', 'falsch'))
        self.assertIn('NEG NO auth', wire)
        sent.clear()
        self.feed(c, b'FWDNEG 1\rL\rMD3USR\r')
        self.assertEqual(self.text(sent), '')
        self.assertEqual([k for k in self.kinds() if k[1] == 'login_fail'], [('bbs_login', 'login_fail')])

    @unittest.expectedFailure   # TESTWACHE 23.12. (BBS-FL1): _fwdneg_at_login checks the packet, not the line - a
    # line in pieces (node chains re-packet L4 data, telnet segments) or more lines in one packet go to the login check
    # as a failed login ('BBS login (MD5) ... failed'), so FWDNEG through a node chain can fail and count
    def test_second_fwdneg_in_the_same_packet(self):
        """ two FWDNEG lines in one packet: one negotiation only """
        c, sent = self.box()
        sent.clear()
        self.feed(c, b'FWDNEG 1\rFWDNEG 1\r')
        self.assertEqual(self.text(sent).count('NEG HELLO'), 1)
        self.assertNotIn(('bbs_login', 'login_fail'), self.kinds())


@unittest.skipUnless(HAVE_FL, "R44 FWDNEG-Login not in this stand")
class TestDigits(Base):
    def test_long_or_unknown_version(self):
        """ SOLL 3 lets digits through to the negotiation (91ab6c9ba: 1-5 digits): it must answer and end, never
            fall to the login """
        for raw in (b'FWDNEG 0\r', b'FWDNEG 99\r', b'FWDNEG 99999\r'):
            with self.subTest(raw=raw):
                ul.reset()
                self.reports.clear()
                c, sent = self.box()
                sent.clear()
                with assert_no_logs(self, 'PoPT', level='ERROR'):
                    self.feed(c, raw)
                self.assertNotIn(('bbs_login', 'login_fail'), self.kinds())
                self.assertFalse(c._user_login_done)
                self.assertNotIn('Welcome', self.text(sent))


@unittest.skipUnless(HAVE_FL, "R44 FWDNEG-Login not in this stand")
class TestCounterChecks(Base):
    """ Gegenproben: the same lines without the R44 conditions are login answers """
    def test_switch_off_crlf_is_a_failed_login(self):
        c, sent = self.box(accept=False)
        self.feed(c, b'FWDNEG 1\r\n')
        self.assertIsNone(c._fwdneg)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])

    def test_six_digits_are_a_login_answer(self):
        """ 91ab6c9ba takes 1-5 digits; 6 digits are a normal (failed) login answer """
        c, sent = self.box()
        self.feed(c, b'FWDNEG 123456\r')
        self.assertIsNone(c._fwdneg)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])

    def test_switch_off_sid_answer_still_refused(self):
        """ MUSS 2 holds also with the switch off: a SID answer is never checked as a login """
        c, sent = self.box(accept=False)
        self.feed(c, b'[FBB-7.0.10-AB1FHMRX$] 0123456789abcdef0123456789abcdef\r')
        self.assertEqual(self.kinds(), [('bbs_login', 'fwd_refused')])

    def test_login_answer_over_packet_borders_is_one_try(self):
        """ the login itself buffers a line in pieces: one wrong answer in 3 packets is one failed try, not 3 """
        c, sent = self.box()
        for chunk in (b'0123456789abcdef', b'0123456789abcdef', b'\r'):
            self.feed(c, chunk)
        self.assertEqual(self.kinds(), [('bbs_login', 'login_fail')])


if __name__ == '__main__':
    unittest.main()
