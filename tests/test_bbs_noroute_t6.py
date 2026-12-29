"""PRIO 154 T6 (bbs_forward.md 3.8.2, SECURITY>BBS-125): pattern 1 of a foreign box's "no route" answer -> the one
reroute of 3.8.1 (reason bcm_unknown); everything else only a hint. The fake BBS/DB of the T3 tests plus the outbox
page. Invented calls only."""
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

from bbs import bbs_fwd_reroute as rr
from bbs import bbs_noroute as nr
from bbs.bbs_noroute_block import Blocks
from test_bbs_fwd_reroute_t3 import A, B, C, OWN, FakeBBS, FakeDB, _Sec

NOW = time.time()
USER = 'MD7USR'
BOX = 'MD8FAR'                  # the box that reports 'unknown'
BID = '41_MD0AAA'
SUBJECT = 'Meeting next weekend at the club house'
X_INFO = b'X-Info: This message was generated automatically\n'


def stamp(days):
    return datetime.fromtimestamp(NOW - days * 86400).strftime(nr.TIME_FORMAT)


class OutDB(FakeDB):
    def __init__(self):
        super().__init__()
        self.sent = []          # (MID, BID, from, to, to_bbs, subject, time, flag), newest first
        self.ways = {}

    def bbs_web_out_page(self, from_call, exclude_flags=(), before_id=None, limit=100):
        rows = [r for r in self.sent if r[2] == from_call and (before_id is None or r[0] < before_id)]
        return rows[:limit]

    def bbs_get_fwdPaths_lowHop(self, dest):
        return self.ways.get(dest, [])


class Box(FakeBBS):
    def __init__(self):
        super().__init__()
        self._db = OutDB()
        self._noroute_hints = nr.Hints('', lambda: NOW)
        self._noroute_blocks = Blocks('', lambda: NOW, persist=False)
        self._pms_cfg['noroute_reroute'] = True         # A7 3.8.3 b: the reroute needs its switch (factory off)

    def send(self, bid=BID, subject=SUBJECT, to_bbs=BOX + '.#TST.DEU.EU', days=2, flag='S+', over=A, mid=None):
        mid = mid or 100 + len(self._db.sent)
        self._db.sent.insert(0, (mid, bid, USER, 'MD9DST', to_bbs, subject, stamp(days), flag))
        self._db.out[bid] = {'at': to_bbs}
        self._db.rows[bid] = [(over, 'S+')]


def report(subject='UNKNOWN:' + SUBJECT, header=X_INFO, text=b'', box=BOX + '.#TST.DEU.EU',
           path=(f'R:261229/0800z @:{A}.#TST.DEU.EU', f'R:261229/0759z @:{BOX}.#TST.DEU.EU'), partner=A,
           to=USER, at=OWN, typ='P'):
    return dict(bid='9_' + BOX, message_type=typ, subject=subject, header=header, msg=text, receiver=to,
                recipient_bbs=at, sender='MAILER', sender_bbs=box, path=list(path)), partner


class Base(unittest.TestCase):
    def setUp(self):
        self.sec = _Sec()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.bbs = Box()

    def run_one(self, *args, **kw):
        msg, partner = report(*args, **kw)
        queued = nr.note(self.bbs, msg, partner)
        nr.task(self.bbs, NOW)
        return queued


class TestPattern(unittest.TestCase):
    def test_both_marks_and_an_empty_text(self):
        self.assertEqual(nr.pattern1('UNKNOWN:hello', X_INFO, b'\n \n'), 'hello')
        self.assertIsNone(nr.pattern1('UNKNOWN:hello', b'X-Info: other\n', b''))       # only the subject
        self.assertIsNone(nr.pattern1('hello', X_INFO, b''))                             # only the X-Info line
        self.assertIsNone(nr.pattern1('UNKNOWN:hello', X_INFO, b'text\n'))              # a text
        self.assertIsNone(nr.pattern1('UNKNOWN:', X_INFO, b''))

    def test_subject_compare(self):
        self.assertTrue(nr.subject_matches(SUBJECT, '  meeting next weekend AT the club house '))
        self.assertTrue(nr.subject_matches(SUBJECT, SUBJECT[:20]))                       # cut at 20
        self.assertFalse(nr.subject_matches(SUBJECT, SUBJECT[:19]))
        self.assertTrue(nr.subject_matches('short', 'short'))
        self.assertFalse(nr.subject_matches(SUBJECT, 'Meeting next weekend at the club housX'))


class TestMatch(Base):
    def test_pattern1_one_candidate_one_reroute(self):
        self.bbs.send()
        self.assertTrue(self.run_one())
        self.assertEqual(self.bbs._db.marks[BID]['reason'], rr.REASON_BCM_UNKNOWN)
        self.assertEqual(self.bbs._db.marks[BID]['from_partner'], A)
        self.assertEqual(self.bbs._db.rows[BID][-1], (B, 'F'))          # A sent it: the next candidate
        self.assertEqual(self.sec.audits[-1], ('bbs', 'bbs_noroute_react', dict(
            call=A, bid=BID, box=BOX, step='rerouted', block='added')))         # A7 3.8.3 b
        self.assertIn(BOX, self.bbs.pns[-1][1])
        self.assertIn('S+', self.bbs.pns[-1][1])                       # KANN: on its way twice now

    def test_reporting_box_that_is_a_partner_is_left_out(self):
        self.bbs.send(to_bbs=C + '.#TST.DEU.EU')
        self.run_one(box=C + '.#TST.DEU.EU', path=(f'R:261229/0800z @:{B}.#TST.DEU.EU',
                                                   f'R:261229/0759z @:{C}.#TST.DEU.EU'))
        self.assertIn(C, self.bbs.lookups[-1])                          # the reporting partner skipped
        self.assertEqual(self.bbs._db.rows[BID][-1][1], 'F')
        self.assertNotEqual(self.bbs._db.rows[BID][-1][0], C)

    def test_cut_subject_still_matches(self):
        self.bbs.send()
        self.run_one(subject='UNKNOWN:' + SUBJECT[:20])
        self.assertIn(BID, self.bbs._db.marks)

    def test_two_candidates_hint_only(self):
        self.bbs.send(bid='41_MD0AAA')
        self.bbs.send(bid='42_MD0AAA')
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.bbs._noroute_hints.rows()[-1]['why'], nr.WHY_MANY)

    def test_box_neither_target_nor_before_it(self):
        self.bbs.send(to_bbs='MD9DST.#OTHER.EU')
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.bbs._noroute_hints.rows()[-1]['why'], nr.WHY_NO_CAND)
        self.bbs._db.ways['MD9DST'] = [(A, 2, f'{A}>{BOX}>MD9DST')]   # on a stored way: behind it
        self.run_one()
        self.assertIn(BID, self.bbs._db.marks)

    def test_short_region_only_for_a_known_box(self):
        """ KOORDINATION (T6, Testwache MD9FAK.EU probe): region 'EU' alone is not enough """
        fake = 'MD9FAK'
        self.bbs.send(to_bbs='MD9DST.EU')
        path = (f'R:261229/0800z @:{B}.#TST.DEU.EU', f'R:261229/0759z @:{fake}.EU')
        self.run_one(box=fake + '.EU', path=path)
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.bbs._noroute_hints.rows()[-1]['why'], nr.WHY_NO_CAND)
        self.bbs._db.ways[fake] = [(A, 1, f'{A}>{fake}')]                # known by the way table
        self.run_one(box=fake + '.EU', path=path)
        self.assertIn(BID, self.bbs._db.marks)

    def test_short_region_known_by_the_user_db(self):
        from types import SimpleNamespace
        fake = 'MD9FAK'
        self.bbs.send(to_bbs='MD9DST.EU')
        udb = mock.Mock()
        udb.get_entry.return_value = SimpleNamespace(TYP='BBS')
        self.bbs.get_userDB = lambda: udb
        self.run_one(box=fake + '.EU', path=(f'R:261229/0800z @:{B}.#TST.DEU.EU', f'R:261229/0759z @:{fake}.EU'))
        self.assertIn(BID, self.bbs._db.marks)

    def test_two_part_region_counts(self):
        self.bbs.send(to_bbs='MD9DST.DEU.EU')
        self.run_one(box=BOX + '.DEU.EU', path=(f'R:261229/0800z @:{B}.#TST.DEU.EU', f'R:261229/0759z @:{BOX}.DEU.EU'))
        self.assertIn(BID, self.bbs._db.marks)

    def test_no_way_keeps_the_mark_free(self):
        """ KOORDINATION (T6): no way after a foreign report - a later real FS R may still reroute """
        self.bbs.send()
        self.bbs.order = [A]                                            # A sent it: no other candidate
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.bbs._db.rows[BID], [(A, 'S+')])
        self.bbs.order = [A, B, C]
        out = rr.refused(self.bbs, BID, f'{BID}-{A}', A, now=NOW)       # a real refusal later
        self.assertEqual(out['result'], rr.REROUTED)

    def test_region_suffix_is_behind(self):
        self.bbs.send(to_bbs='MD9DST.#TST.DEU.EU')
        self.run_one()
        self.assertIn(BID, self.bbs._db.marks)

    def test_only_30_days_and_only_sent(self):
        self.bbs.send(days=31)
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})
        self.bbs._db.sent.clear()
        self.bbs.send(flag='F')
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})

    def test_rerouted_already_no_second(self):
        self.bbs.send()
        self.bbs._db.marks[BID] = dict(reason='fs_r')
        self.run_one()
        self.assertEqual(self.bbs._db.marks[BID], dict(reason='fs_r'))
        self.assertEqual(self.bbs._db.rows[BID], [(A, 'S+')])


class TestNeverCounts(Base):
    def test_not_queued(self):
        self.bbs.send()
        cases = (dict(partner='MD6NEW'), dict(typ='B'), dict(at='MD9FAR.#X.EU'),
                 dict(box=OWN + '.#TST.DEU.EU'), dict(subject='*** NO ROUTE ***'))
        for kw in cases:
            with self.subTest(**kw):
                self.assertFalse(self.run_one(**kw))
        self.assertEqual(self.bbs._db.marks, {})

    def test_mail_with_a_text_is_no_pattern(self):
        self.bbs.send()
        self.run_one(text=b'Your mail could not be delivered\n')
        self.assertEqual(self.bbs._db.marks, {})


class TestSecurity(Base):
    def test_soll2_from_box_is_not_the_lowest_r_line(self):
        self.bbs.send()
        self.run_one(path=(f'R:261229/0800z @:{B}.#TST.DEU.EU', 'R:261229/0759z @:MD5OTH.#TST.DEU.EU'))
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.bbs._noroute_hints.rows()[-1]['why'], nr.WHY_FROM)

    def test_soll1_day_limit_per_partner_and_in_all(self):
        for i in range(nr.DAY_PER_PARTNER + 2):
            bid = f'{50 + i}_MD0AAA'
            self.bbs.send(bid=bid, subject=f'{SUBJECT} {i:02d}')
            self.run_one(subject=f'UNKNOWN:{SUBJECT} {i:02d}')
        self.assertEqual(len(self.bbs._db.marks), nr.DAY_PER_PARTNER)
        self.assertEqual(self.bbs._noroute_hints.rows()[-1]['why'], nr.WHY_LIMIT)
        state = self.bbs._noroute_day
        state['per'] = {}
        state['all'] = nr.DAY_ALL
        self.bbs.send(bid='99_MD0AAA', subject='last one of today')
        self.run_one(subject='UNKNOWN:last one of today')
        self.assertNotIn('99_MD0AAA', self.bbs._db.marks)               # the total limit
        self.bbs._noroute_day['day'] -= 1                               # the next UTC day
        self.run_one(subject='UNKNOWN:last one of today')
        self.assertIn('99_MD0AAA', self.bbs._db.marks)

    def test_hint_audit_and_list_without_subject(self):
        self.bbs.send(bid='41_MD0AAA')
        self.bbs.send(bid='42_MD0AAA')
        self.run_one()
        row = self.bbs._noroute_hints.rows()[-1]
        self.assertEqual(set(row), {'bid', 'answers', 'box', 'time', 'pattern', 'why'})
        self.assertNotIn('Meeting', repr(row) + repr(self.sec.audits))


class TestFacade(Base):
    def test_noroute_hints_admin_local_only_no_subject(self):
        import bbs.bbs_ui_port  # noqa: F401  (registers the names)
        from core.ui_port.queries import QUERIES
        q = QUERIES['bbs.noroute_hints']
        self.assertEqual((q.role, q.local_only), ('admin', True))
        self.bbs.send(bid='41_MD0AAA')
        self.bbs.send(bid='42_MD0AAA')
        self.run_one()
        core = mock.Mock()
        core.get_bbs.return_value = self.bbs
        rows = q.fnc(core)
        self.assertEqual(set(rows[-1]), {'bid', 'answers', 'box', 'time', 'pattern', 'why'})
        self.assertEqual((rows[-1]['box'], rows[-1]['why']), (BOX, nr.WHY_MANY))
        self.assertNotIn('Meeting', repr(rows))
        core.get_bbs.return_value = None
        self.assertEqual(q.fnc(core), [])


class TestHints(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_noroute_')
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_limits_file_and_age(self):
        clock = [NOW]
        hints = nr.Hints(self.dir, lambda: clock[0])
        for i in range(nr.HINTS_MAX + 5):
            hints.add(f'{i}_X', '', BOX)
        self.assertEqual(len(hints.rows()), nr.HINTS_MAX)
        self.assertEqual(hints.rows()[0]['bid'], '5_X')                   # the oldest went first
        import os
        import stat
        path = os.path.join(self.dir, nr.FILE_NAME)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(len(nr.Hints(self.dir, lambda: clock[0]).rows()), nr.HINTS_MAX)    # survives a restart
        clock[0] += (nr.HINT_DAYS + 1) * 86400
        self.assertEqual(hints.rows(), [])

    def test_a_subject_hint_for_a_non_pattern_mail(self):
        sec = _Sec()
        with mock.patch('core.security.get_security', lambda: sec):
            bbs = Box()
            bbs.send()
            msg, partner = report(subject='Re: ' + SUBJECT, header=b'')
            nr.note(bbs, msg, partner)
            nr.task(bbs, NOW)
        self.assertEqual(bbs._noroute_hints.rows()[-1]['why'], nr.WHY_SUBJECT)
        self.assertEqual(bbs._db.marks, {})


if __name__ == '__main__':
    unittest.main()
