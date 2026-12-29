"""PRIO 154 T6 (bbs_forward.md 3.8.2, SECURITY>BBS-125), cross-check of DEV-Testwache (KOORDINATION>TESTWACHE-154)
on the build of DEV-BBS (4d39bc0cf): pattern 1 ('UNKNOWN:' + subject, X-Info head line, empty text) of a foreign
box -> the one reroute of 3.8.1, reason bcm_unknown; else only a hint.

Unlike the fakes of tests/test_bbs_noroute_t6, the whole chain is real here: the mail text through the forward
session's parser (parse_rx_mail, CR and CR LF), bbs_noroute.note/task, the real PN lookup on the BBS object of
tests/test_bbs_pn_route, SQL_Database on in-memory SQLite (pms_out_msg / pms_fwd_q / pms_fwd_reroute).
The testing list of 3.8.2 and both SOLL of Security: SOLL 1 day limit 10 per reporting session partner, 30 in all;
SOLL 2 the From box must be the box of the lowest R: line. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import unittest

try:
    from bbs import bbs_noroute as nr
    from bbs.bbs_fnc import parse_forward_header
    from bbs.bbs_fwd_connection import parse_rx_mail
    from tests.test_bbs_fwd_reroute_t3_r80 import _Box, part, NOW, REGIO
    HAVE = hasattr(nr, 'note') and hasattr(nr, 'task')
except ImportError:         # before the build
    HAVE, _Box = False, unittest.TestCase
NEED = 'T6 not built yet: bbs.bbs_noroute (bbs_forward.md 3.8.2)'
USER, FAR, OWN = 'MD5ABC', 'MD7FAR', 'MD1BBS'
SUBJECT = 'Meeting next weekend at the club house'
XINFO = b'X-Info: This message was generated automatically'
NET4 = {'MD2AAA': part(), 'MD3BBB': part(), 'MD4CCC': part(), 'MD6DDD': part()}


def bcm_text(subject='UNKNOWN:' + SUBJECT, box=FAR, from_box=None, lowest=None, head=(XINFO,), body=(),
             over='MD2AAA', eol=b'\r', region=REGIO):
    """ an OpenBCM 'unknown' answer as it comes in: subject, R: lines (newest first), head lines, blank, text """
    from_box = from_box or box
    lowest = lowest or box
    lines = [subject.encode(), f'R:270101/0002z @:{over}.{REGIO} [Test]'.encode(),
             f'R:270101/0001z @:{lowest}.{region} [Test] obcm1.08'.encode(),
             f'From: MAILER @ {from_box}.{region}'.encode(), f'To:   {USER} @ {OWN}.{REGIO}'.encode()]
    lines += list(head) + [b''] + list(body)
    return eol.join(lines) + eol


@unittest.skipUnless(HAVE, NEED)
class _T6(_Box):
    def setUp(self):
        super().setUp()
        self.b = self.box({call: dict(cfg) for call, cfg in NET4.items()})     # own copies: tests switch partners
        self.b._pms_cfg['noroute_reroute'] = True       # A7 3.8.3 b: the reroute needs its switch (factory off)
        self.n = 0

    def sent(self, bid='A1_MD1BBS', subject=SUBJECT, to_bbs=FAR, over='MD2AAA', flag='S+'):
        """ our PN of USER, sent (flag S+ in pms_out_msg and its queue row) """
        self.mail(bid=bid, subject=subject, to_bbs=to_bbs, partner=over, from_call=USER)
        self.sql("UPDATE pms_out_msg SET flag = ? WHERE BID = ?;", (flag, bid))
        self.sql("UPDATE pms_fwd_q SET flag = ? WHERE BID = ?;", (flag, bid))
        return bid

    def report(self, over='MD2AAA', typ='P', to_at=OWN, now=None, to=None, **kw):
        # SECURITY>BBS-127 MUSS 1 (A7 3.8.3 b): a report counts only over the partner our PN went to (MD2AAA)
        """ the report through the real parser, queued by the session hook, read by the cron """
        self.n += 1
        frm = 'MAILER'
        hdr = parse_forward_header(f'FA {typ} {frm} {to_at} {to or (USER if typ == "P" else "ALL")} {self.n}_{FAR} 80')
        hdr.update(hold=False, bin_mode=False)
        headers = {hdr['bid_mid']: hdr}
        parse_rx_mail(headers, bcm_text(over=over, **kw), 'T ')
        msg = headers[hdr['bid_mid']]
        queued = self.b.note_noroute(msg, over)
        nr.task(self.b, NOW if now is None else now)
        return queued

    def hints(self):
        return nr.get_hints(self.b).rows()


class TestChain(_T6):
    def test_real_bcm_answer_one_reroute(self):
        bid = self.sent()
        self.assertTrue(self.report())
        marks = self.marks(bid)
        self.assertEqual(len(marks), 1)
        self.assertEqual((marks[0][1], marks[0][3]), ('MD2AAA', 'bcm_unknown'))
        self.assertNotIn(marks[0][2], ('', 'MD2AAA'))
        self.assertIn(marks[0][2], self.rows(bid))                  # the new queue row

    def test_crlf_text(self):
        bid = self.sent()
        self.report(eol=b'\r\n')
        self.assertEqual(len(self.marks(bid)), 1)

    def test_cut_subject_20_characters(self):
        bid = self.sent()
        self.report(subject='UNKNOWN:' + SUBJECT[:20])
        self.assertEqual(len(self.marks(bid)), 1)

    def test_cut_subject_19_characters_no(self):
        bid = self.sent()
        self.report(subject='UNKNOWN:' + SUBJECT[:19])
        self.assertEqual(self.marks(bid), [])

    def test_only_one_mark_nothing(self):
        bid = self.sent()
        self.report(head=())                                         # subject only
        self.report(subject=SUBJECT)                                 # X-Info only
        self.assertEqual(self.marks(bid), [])

    def test_x_info_in_the_text_is_no_head_line(self):
        bid = self.sent()
        self.report(head=(), body=(XINFO,))
        self.assertEqual(self.marks(bid), [])

    def test_text_not_empty(self):
        bid = self.sent()
        self.report(body=(b'Mail for MD5ABC not deliverable',))
        self.assertEqual(self.marks(bid), [])

    def test_bulletin_never(self):
        bid = self.sent()
        self.report(typ='B', to_at='DEU')
        self.assertEqual(self.marks(bid), [])

    def test_bulletin_to_the_user_at_this_box_never(self):
        bid = self.sent()
        self.report(typ='B', to=USER)
        self.assertEqual(self.marks(bid), [])

    def test_older_than_30_days(self):
        bid = self.sent()
        self.sql("UPDATE pms_out_msg SET time = '2026-11-30 12:00:00' WHERE BID = ?;", (bid,))
        self.report()
        self.assertEqual(self.marks(bid), [])

    def test_out_mail_not_marked_sent(self):
        """ the queue row has S+, the mail itself not (yet): no candidate """
        bid = self.sent()
        self.sql("UPDATE pms_out_msg SET flag = 'F' WHERE BID = ?;", (bid,))
        self.report()
        self.assertEqual(self.marks(bid), [])

    def test_other_box_of_the_region_counts_as_before_it(self):
        bid = self.sent(to_bbs='MD8OTH')                             # MD8OTH.#TST.DEU.EU, the box MD7FAR.#TST.DEU.EU
        self.report(box='MD7FAR')
        self.assertEqual(len(self.marks(bid)), 1)

    def test_sysop_note_style_subject_no_hint(self):
        self.sent()
        self.report(subject=f'*** {SUBJECT} ***', head=())
        self.assertEqual(self.hints(), [])
        self.report(subject=f'Re: {SUBJECT}', head=())                # a reply is a subject hint (3.8.2)
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_SUBJECT])

    def test_not_from_a_configured_partner(self):
        bid = self.sent()
        self.assertFalse(self.report(over='MD9XXX'))
        self.assertEqual(self.marks(bid), [])

    def test_mail_for_a_foreign_box(self):
        bid = self.sent()
        self.report(to_at='MD8OTH')
        self.assertEqual(self.marks(bid), [])

    def test_not_sent_yet_no_candidate(self):
        bid = self.sent(flag='F')
        self.report()
        self.assertEqual(self.marks(bid), [])

    def test_two_candidates_hint_only(self):
        self.sent('A1_MD1BBS')
        self.sent('A2_MD1BBS')
        self.report()
        self.assertEqual(self.marks('A1_MD1BBS') + self.marks('A2_MD1BBS'), [])
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_MANY])

    def test_box_neither_target_nor_before_it(self):
        """ our PN went to a box in another region, MD7FAR is not on a stored way to it (the region rule of 3.8.2:
            a box of the same region counts as 'before it') """
        bid = self.sent(to_bbs='MD8OTH')
        self.sql("UPDATE pms_out_msg SET to_bbs = 'MD8OTH.#XX.DEU.EU' WHERE BID = ?;", (bid,))
        self.report(box='MD7FAR')
        self.report(box='MD9NOT')                                    # an unknown box
        self.assertEqual(self.marks(bid), [])
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_NO_CAND] * 2)

    def test_box_on_a_stored_way_is_before_it(self):
        bid = self.sent(to_bbs='MD8OTH')
        self.sql("UPDATE pms_out_msg SET to_bbs = 'MD8OTH.#XX.DEU.EU' WHERE BID = ?;", (bid,))
        self.b._db.bbs_get_fwdPaths_lowHop = lambda dest: [('MD2AAA', 2, 'MD2AAA>MD7FAR>MD8OTH')] \
            if dest == 'MD8OTH' else []
        self.report(box='MD7FAR')
        self.assertEqual(len(self.marks(bid)), 1)

    def test_forged_box_with_a_short_region_hint_only(self):
        """ 1bf2dffcc (KOORDINATION decision): a region of one part ('EU') of an unknown box is no 'before it' """
        bid = self.sent(to_bbs='MD8OTH')
        self.sql("UPDATE pms_out_msg SET to_bbs = 'MD8OTH.#XX.DEU.EU' WHERE BID = ?;", (bid,))
        self.report(box='MD9FAK', region='EU')
        self.assertEqual(self.marks(bid), [])
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_NO_CAND])

    def test_no_way_after_the_report_leaves_no_mark(self):
        """ 1bf2dffcc: no other partner for the target - no mark, a later real FS R may still reroute """
        bid = self.sent()
        for call in ('MD3BBB', 'MD4CCC', 'MD6DDD'):
            self.b._fwd_cfg[call]['pn_fwd'] = False
        self.report(over='MD2AAA')
        self.assertEqual(self.marks(bid), [])

    def test_rerouted_already_none_more(self):
        bid = self.sent()
        self.sql("INSERT INTO pms_fwd_reroute (BID, from_partner, to_partner, reason, ts) VALUES (?,?,?,?,?);",
                 (bid, 'MD2AAA', 'MD4CCC', 'fs_r', NOW - 3600))
        self.report()
        self.assertEqual(self.marks(bid), [(bid, 'MD2AAA', 'MD4CCC', 'fs_r')])

    def test_own_sysop_note_never(self):
        bid = self.sent(subject='*** NO ROUTE ***')
        self.report(subject='*** NO ROUTE ***')
        self.assertEqual(self.marks(bid), [])


class TestSecurity(_T6):
    def test_soll2_from_box_is_not_the_lowest_r_line(self):
        """ a partner forges From: the box of our PN, but the mail starts at the partner (lowest R:) """
        bid = self.sent()
        self.report(from_box=FAR, lowest='MD3BBB')
        self.assertEqual(self.marks(bid), [])
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_FROM])

    def test_soll2_lowest_r_is_the_box(self):
        bid = self.sent()
        self.report(from_box=FAR, lowest=FAR)
        self.assertEqual(len(self.marks(bid)), 1)

    def subj(self, n):
        return f'Topic number {n:03d} of the week for all'

    def test_soll1_ten_per_reporting_session_partner(self):
        for n in range(12):
            self.sent(f'P{n}_MD1BBS', subject=self.subj(n), over='MD3BBB')         # MUSS 1: the same partner
            self.report(subject='UNKNOWN:' + self.subj(n), over='MD3BBB')
        done = [n for n in range(12) if self.marks(f'P{n}_MD1BBS')]
        self.assertEqual(done, list(range(nr.DAY_PER_PARTNER)))
        self.assertEqual(nr.DAY_PER_PARTNER, 10)
        self.assertEqual([h['why'] for h in self.hints()], [nr.WHY_LIMIT] * 2)

    def test_soll1_thirty_in_all_and_a_new_utc_day(self):
        n = 0
        for over in ('MD3BBB', 'MD4CCC', 'MD6DDD', 'MD2AAA'):
            for _k in range(10):
                self.sent(f'Q{n}_MD1BBS', subject=self.subj(n), over=over)
                self.report(subject='UNKNOWN:' + self.subj(n), over=over)
                n += 1
        done = sum(1 for k in range(n) if self.marks(f'Q{k}_MD1BBS'))
        self.assertEqual(nr.DAY_ALL, 30)
        self.assertEqual(done, 30)
        self.sent('Z1_MD1BBS', subject=self.subj(99), over='MD3BBB')
        self.report(subject='UNKNOWN:' + self.subj(99), over='MD3BBB', now=NOW + 86400)
        self.assertEqual(len(self.marks('Z1_MD1BBS')), 1)            # a new UTC day

    def test_limit_counts_reroutes_not_reports(self):
        """ reports that end as hints (forged From) do not use up the day limit """
        for n in range(15):
            self.sent(f'F{n}_MD1BBS', subject=self.subj(n))
            self.report(subject='UNKNOWN:' + self.subj(n), lowest='MD3BBB')
        self.sent('G1_MD1BBS', subject=self.subj(50))
        self.report(subject='UNKNOWN:' + self.subj(50))
        self.assertEqual(len(self.marks('G1_MD1BBS')), 1)

    def test_limit_counts_reroutes_not_once(self):
        """ reports of BIDs that had their reroute already (result once) do not use up the day limit """
        for n in range(12):
            bid = self.sent(f'O{n}_MD1BBS', subject=self.subj(n))
            self.sql("INSERT INTO pms_fwd_reroute (BID, from_partner, to_partner, reason, ts) VALUES (?,?,?,?,?);",
                     (bid, 'MD2AAA', 'MD4CCC', 'fs_r', NOW - 3600))
            self.report(subject='UNKNOWN:' + self.subj(n))
        self.sent('G2_MD1BBS', subject=self.subj(60))
        self.report(subject='UNKNOWN:' + self.subj(60))
        self.assertEqual(len(self.marks('G2_MD1BBS')), 1)

    def test_hint_list_has_no_subject_and_no_text(self):
        self.sent('A1_MD1BBS')
        self.sent('A2_MD1BBS')
        self.report()
        text = repr(self.hints()) + repr(self.sec.audits)
        for word in ('Meeting', 'club', USER):
            self.assertNotIn(word, text)

    def test_hint_list_limits(self):
        hints = nr.Hints('', lambda: NOW)
        for n in range(nr.HINTS_MAX + 20):
            hints.add(f'{n}_MD7FAR', '', FAR)
        self.assertEqual(len(hints.rows()), 500)
        self.assertEqual(hints.rows()[0]['bid'], '20_MD7FAR')        # the oldest went first
        old = nr.Hints('', lambda: NOW + 31 * 86400)
        old._rows = hints.rows()
        self.assertEqual(old.rows(), [])                              # 30 days


if __name__ == '__main__':
    unittest.main()
