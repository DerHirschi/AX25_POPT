"""R73 (DEV-BBS), KOORDINATION RE-DOLLAR: the box list parser (core/boxmail), the PMS compose config and the
checks in bbs/ (forward, hold, beacon, footer, web facade, POP3/NNTP/mail auth, partner host) check with '\\Z',
not '$' - '$' also matches right before a last '\\n'.
One case per pattern with a '\\n' at the end.
Patterns that end in '\\s*' take a line end as blank by design (box lines come with CR LF): for them the case shows
that such a line is still read, so no import or list breaks. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from cfg import pms_compose_cfg as pms
from core.boxmail import formats as fm
from core.boxmail import observer as ob
from bbs import bbs_console_partner, bbs_fwd_w0rli, bbs_fwdneg, bbs_hold, bbs_mail_beacon, bbs_mail_footer
from bbs import bbs_web_facade
from bbs.mail_server import mail_auth, nntp_session, pop3_session

ROW = '12    B    1234   ALL   @DEU    MD1USR 1221/2315 Betreff'
END = '--- Ende von #12 - BID:12_MD1BBS ---'
RULE = '===== ==== ====== ====== ====== ====== ====/==== ======'


class TestNoNewlineAtTheEnd(unittest.TestCase):
    """ a value with a '\\n' after it is not the value """
    CASES = (
        (fm._CALL, 'MD1ABC-3'), (fm._DATE, '21.12.26'), (fm._DATE, '1221/2315'), (fm._TIME, '23:15'),
        (fm._NUM, '12'), (fm._ADDR, 'ALL@DEU'), (fm._WORD, 'ALL'), (pms._CALL, 'MD1ABC-3'),
        (fm.PoptFormat._ROW, ROW),
    )

    def test_value_matches(self):
        for rx, value in self.CASES:
            with self.subTest(rx=rx.pattern, value=value):
                self.assertTrue(rx.match(value))

    def test_value_with_newline_does_not(self):
        for rx, value in self.CASES:
            for tail in ('\n', '\r\n'):
                with self.subTest(rx=rx.pattern, value=value, tail=tail):
                    self.assertIsNone(rx.match(value + tail))

    def test_is_call_and_compose_default(self):
        self.assertFalse(fm.is_call('MD1ABC\n'))
        self.assertTrue(fm.is_call('md1abc'))
        cfg = pms.normalize_pms_signatures_cfg({'sigs': [{'name': 'a', 'text': 't'}],
                                                'default': {'MD1ABC\n': {}, 'MD1ABC\nX': {}}})
        self.assertEqual(sorted(cfg['default']), ['*', 'MD1ABC'], 'stripped first; junk after a line end is not')


class TestBlankEndStillRead(unittest.TestCase):
    """ '\\s*\\Z' patterns: a line end is blank there, so lines with CR LF are read as before """
    def test_rule_end_prompt_read_waiting(self):
        for tail in ('', '\n', '\r\n', '  \r\n'):
            with self.subTest(tail=tail):
                self.assertTrue(fm.PoptFormat._RULE.match(RULE + tail))
                self.assertTrue(fm.PoptFormat._END.match(END + tail))
                self.assertTrue(fm._PROMPT.match('de MD1BBS>' + tail))
                self.assertTrue(ob._READ_CMD.match('R 12' + tail))
                self.assertTrue(ob._WAITING.search('-->' + tail))

    def test_text_after_the_line_end_is_not(self):
        self.assertIsNone(fm.PoptFormat._RULE.match(RULE + '\nX'))
        self.assertIsNone(fm.PoptFormat._END.match(END + '\nX'))
        self.assertIsNone(ob._READ_CMD.match('R 12\n3'))

    def test_public_parsers_with_cr_lf(self):
        fmt = fm.PoptFormat()
        self.assertTrue(fmt.is_rule(RULE + '\r\n'))
        self.assertEqual(fmt.parse_row(ROW + '\r\n').nr, 12)
        self.assertEqual(fmt.read_end(END + '\r\n'), 12)
        self.assertTrue(fm.is_prompt('de MD1BBS>\r\n'))
        row = fm.parse_loose('12 ALL @DEU MD1USR 21.12.26 Betreff\r\n')
        self.assertEqual((row.nr, row.to, row.at, row.frm, row.title), (12, 'ALL', 'DEU', 'MD1USR', 'Betreff'))



class TestBbsChecks(unittest.TestCase):
    """ the 15 checks in bbs/: a value with a line end after it is not the value """
    CASES = (
        (bbs_console_partner._HOST_NAME, 'axip.example.org'), (bbs_fwd_w0rli._SEND_CMD, 'SB ALL @ DEU < MD1USR'),
        (bbs_fwdneg._WINDOW_RE, '22:00-06:00'), (bbs_fwdneg._HEX32_RE, '0123456789abcdef' * 2),
        (bbs_hold._REASON_RE, 'rule:12'), (bbs_hold._REASON_RE, 'no_crc'), (bbs_mail_beacon._CALL_WORD_RE, 'MD1BBS-3'),
        (bbs_mail_footer._SW, '2.127.83'), (bbs_mail_footer._VALUE, 'PoPT2'), (bbs_web_facade._BASE_CALL_RE, 'MD1BBS'),
        (bbs_web_facade._RUBRIC_RE, 'ALL'), (mail_auth.CALL_RE, 'MD1USR-7'), (nntp_session.RANGE_RE, '12-'),
        (nntp_session.DATE_RE, '20261227'), (nntp_session.TIME_RE, '235900'), (pop3_session.USER_RE, 'md1usr'),
    )

    def test_value_matches(self):
        for rx, value in self.CASES:
            with self.subTest(rx=rx.pattern, value=value):
                self.assertTrue(rx.match(value))

    def test_value_with_newline_does_not(self):
        for rx, value in self.CASES:
            for tail in ('\n', '\r\n'):
                with self.subTest(rx=rx.pattern, value=value, tail=tail):
                    self.assertIsNone(rx.match(value + tail))

    def test_host_length_counts_the_newline(self):
        """ the look-ahead of the host name: 253 characters are fine, a '\\n' after them is not """
        host = '.'.join(['a' * 63] * 3) + '.' + 'b' * 61          # 253 characters
        self.assertEqual(len(host), 253)
        self.assertTrue(bbs_console_partner._HOST_NAME.match(host))
        self.assertIsNone(bbs_console_partner._HOST_NAME.match(host + '\n'))
        self.assertEqual(bbs_console_partner.check_host('axip.example.org\r\n'), '', 'stripped first')
        self.assertNotEqual(bbs_console_partner.check_host('axip.example.org\nevil'), '')

    def test_callers_strip_first(self):
        """ the callers read lines with CR LF: they strip first, so nothing that worked breaks """
        self.assertEqual(bbs_fwd_w0rli.parse_send_cmd('SB ALL @ DEU < MD1USR\r\n')['message_type'], 'B')
        self.assertTrue(mail_auth.valid_call('md1usr-7\r\n'))
        self.assertEqual(nntp_session.parse_range('12-15'), (12, 15))
        self.assertIsNone(nntp_session.parse_range('12-15\n'))
        self.assertIsNone(nntp_session.parse_newgroups_time('20261227\n', '235900', True))


if __name__ == '__main__':
    unittest.main()


class TestChainedPatterns(unittest.TestCase):
    """ KOORDINATION RE-DOLLAR addendum: the empty-@ log proposals (bbs_empty_at) and the WP line (bbs_fnc) """
    ADD = '2026-12-27 16:00:00 - INFO: [MD1BBS] RX-Header-Parser> Add : BID-MID: 12_MD1BBS'
    AT = '2026-12-27 16:00:00 - INFO: [MD1BBS] RX-Header-Parser>  recipient_bbs : MD2BBS.#HH.DEU'

    def test_log_lines_read_with_their_line_end(self):
        from bbs import bbs_empty_at as ea
        for tail in ('', '\n', '\r\n'):
            with self.subTest(tail=tail):
                self.assertEqual(ea._ADD_RE.match(self.ADD + tail).group(2), '12_MD1BBS')
                self.assertEqual(ea._AT_LINE_RE.match(self.AT + tail).group(2), 'MD2BBS.#HH.DEU')
        self.assertIsNone(ea._ADD_RE.match(self.ADD + '\nX'))
        self.assertIsNone(ea._AT_LINE_RE.match(self.AT + '\nX'))

    def test_wp_line(self):
        from bbs import bbs_fnc
        rows = bbs_fnc.extract_wp_data('On 261227 MD1USR @ MD1BBS zip D-12345 Hamburg\r')
        self.assertEqual(len(rows), 1)
        self.assertNotIn('\n', str(rows[0]))
