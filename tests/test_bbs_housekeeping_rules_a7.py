"""
A7 housekeeping rules (doc/protokolle/bbs_housekeeping.md 2-3, KOORDINATION>BBS-247, SECURITY>BBS-127): lifetimes per
kind, rules (fnmatch, never regex), LT: with its caps, never-flags, the final stage, config check. Invented calls.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime, timedelta

from bbs import bbs_housekeeping as hk

NOW = datetime(2026, 12, 29, 3, 0, 0)


def mail(days_ago, **kw):
    m = dict(typ='P', flag='F', new=0, rx_time=(NOW - timedelta(days=days_ago)).strftime('%Y-%m-%d %H:%M:%S'),
             to_call='MD3XYZ', from_call='MD1ABC', to_bbs='MD3BBS.#TST.DEU.EU', subject='hello', header=b'',
             local=True, fwd_done=False, open_q=False, marked=False)
    m.update(kw)
    return m


CFG = hk.merged({})


class TestDefaults(unittest.TestCase):

    def test_user_decisions(self):
        self.assertEqual((CFG['hk_pn_read_days'], CFG['hk_pn_unread_days'], CFG['hk_pn_fwd_days'], CFG['hk_bl_days'],
                          CFG['hk_trash_days'], CFG['hk_archive_keep'], CFG['hk_lifetime_max']),
                         (90, 180, 30, 60, 14, 24, 365))
        self.assertTrue(CFG['hk_on'] and CFG['hk_dry_run'] and CFG['hk_archive'])
        self.assertEqual((CFG['hk_hold_hours'], CFG['hk_noroute_return_days']), (0, 0))

    def test_merged_drops_bad_values(self):
        cfg = hk.merged({'hk_bl_days': 'x', 'hk_trash_days': -1, 'hk_on': 1, 'nope': 3, 'hk_pn_read_days': 7,
                         'hk_rules': [{'match': 'to', 'value': 'MD9*', 'days': 3}, {'match': 're', 'value': 'x'}]})
        self.assertEqual((cfg['hk_bl_days'], cfg['hk_trash_days'], cfg['hk_on'], cfg['hk_pn_read_days']),
                         (60, 14, True, 7))
        self.assertEqual(cfg['hk_rules'], [{'match': 'to', 'value': 'MD9*', 'days': 3}])
        self.assertNotIn('nope', cfg)


class TestLifetimes(unittest.TestCase):

    def test_local_pn_read_and_unread(self):
        self.assertFalse(hk.expired(mail(89), CFG, NOW))
        self.assertTrue(hk.expired(mail(90), CFG, NOW))
        self.assertFalse(hk.expired(mail(179, new=1), CFG, NOW))
        self.assertTrue(hk.expired(mail(180, new=1), CFG, NOW))

    def test_forwarded_pn_and_bulletin(self):
        self.assertTrue(hk.expired(mail(30, local=False, fwd_done=True), CFG, NOW))
        self.assertFalse(hk.expired(mail(29, local=False, fwd_done=True), CFG, NOW))
        self.assertIsNone(hk.lifetime_days(mail(400, local=False, fwd_done=False), CFG))   # still on its way
        self.assertTrue(hk.expired(mail(60, typ='B', local=False), CFG, NOW))
        self.assertIsNone(hk.lifetime_days(mail(999, typ='T'), CFG))

    def test_never_by_age(self):
        for kw in (dict(flag='H'), dict(flag='E'), dict(flag='DL'), dict(flag='X'), dict(open_q=True),
                   dict(marked=True)):
            self.assertFalse(hk.expired(mail(5000, **kw), CFG, NOW), kw)

    def test_zero_means_never(self):
        cfg = hk.merged({'hk_bl_days': 0})
        self.assertIsNone(hk.lifetime_days(mail(1, typ='B'), cfg))

    def test_bad_rx_time_never(self):
        self.assertFalse(hk.expired(mail(0, rx_time='2097-xx'), CFG, NOW))
        self.assertFalse(hk.expired(mail(0, rx_time=None), CFG, NOW))


class TestRules(unittest.TestCase):

    def test_first_rule_wins_and_wildcard(self):
        cfg = hk.merged({'hk_rules': [{'match': 'from', 'value': 'md5aut*', 'days': 7},
                                      {'match': 'subject', 'value': 'DAILY*', 'days': 3}]})
        self.assertEqual(hk.lifetime_days(mail(0, from_call='MD5AUT', subject='daily stats'), cfg), 7)
        self.assertEqual(hk.lifetime_days(mail(0, subject='Daily stats'), cfg), 3)
        self.assertEqual(hk.lifetime_days(mail(0, subject='weekly'), cfg), 90)

    def test_regex_is_plain_text(self):
        cfg = hk.merged({'hk_rules': [{'match': 'subject', 'value': '(a+)+$', 'days': 1}]})
        self.assertEqual(hk.lifetime_days(mail(0, subject='aaaaaaaaaaaaaaaaaaaaaaaa!'), cfg), 90)
        self.assertEqual(hk.lifetime_days(mail(0, subject='(A+)+$'), cfg), 1)

    def test_rule_limits(self):
        self.assertTrue(hk.rule_errors({'match': 'to', 'value': 'x' * 41, 'days': 1}))
        self.assertTrue(hk.rule_errors({'match': 'to', 'value': ' ', 'days': 1}))
        self.assertTrue(hk.rule_errors({'match': 'body', 'value': 'x', 'days': 1}))
        self.assertTrue(hk.rule_errors({'match': 'to', 'value': 'x', 'days': True}))
        self.assertEqual(hk.rule_errors({'match': 'at', 'value': '*.DEU.EU', 'days': 0}), [])


class TestLifetimeLine(unittest.TestCase):
    HEAD = (b'R:261228/0100Z @:MD2BBS.#TST.DEU.EU [Box] LT:030\r\n'
            b'R:261227/2300Z @:MD1BBS.#TST.DEU.EU [Box] obcm LT:001\r\n')

    def test_origin_line_counts(self):
        self.assertEqual(hk.lt_days(self.HEAD), 1)
        self.assertIsNone(hk.lt_days(b'R:261227/2300Z @:MD1BBS\r\nLT:5 not an R line\r\n'))

    def test_caps(self):
        self.assertEqual(hk.lifetime_days(mail(0, header=self.HEAD), CFG), 7)              # local PN: at least 7
        self.assertEqual(hk.lifetime_days(mail(0, typ='B', local=False, header=self.HEAD), CFG), 1)
        head = b'R:261227/2300Z @:MD1BBS LT:9999\r\n'
        self.assertEqual(hk.lifetime_days(mail(0, typ='B', header=head), CFG), 365)
        self.assertEqual(hk.lifetime_days(mail(0, header=head), hk.merged({'hk_lifetime': False})), 90)


class TestFinalStage(unittest.TestCase):

    def test_trash_days(self):
        since = (NOW - timedelta(days=14)).strftime('%Y-%m-%d %H:%M:%S')
        self.assertTrue(hk.final_due('X', since, CFG, NOW))
        self.assertTrue(hk.final_due('DL', since, CFG, NOW))
        self.assertFalse(hk.final_due('F', since, CFG, NOW))
        self.assertFalse(hk.final_due('X', NOW - timedelta(days=13), CFG, NOW))
        self.assertFalse(hk.final_due('X', since, hk.merged({'hk_trash_days': 0}), NOW))


class TestCheck(unittest.TestCase):

    def test_good_and_bad(self):
        self.assertEqual(hk.check_cfg({}), [])
        self.assertEqual(hk.check_cfg(dict(hk.HK_DEFAULTS)), [])
        errs = hk.check_cfg({'hk_bl_days': 3651, 'hk_on': 'yes', 'nope': 1, 'hk_rules': [{'match': 'x'}]})
        keys = sorted(e[0] for e in errs)
        self.assertEqual(keys, ['hk_bl_days', 'hk_on', 'hk_rules.days', 'hk_rules.match', 'hk_rules.value', 'nope'])
        self.assertEqual(hk.check_cfg({'hk_rules': [{'match': 'to', 'value': 'x', 'days': 1}] * 51})[0][0],
                         'hk_rules')
        self.assertEqual(hk.check_cfg([]), [('bbs_hk_cfg', 'bbs_err_choice', [])])


if __name__ == '__main__':
    unittest.main()


class TestStepUpHelpers(unittest.TestCase):
    """ SECURITY>BBS-127 SOLL 3, CORE>BBS-28 """

    def test_nothing_changed_or_less(self):
        self.assertEqual(hk.deletes_more({}, {}), [])
        self.assertEqual(hk.deletes_more({}, {'hk_bl_days': 90, 'hk_trash_days': 0, 'hk_archive_keep': 1}), [])
        self.assertEqual(hk.deletes_more({'hk_bl_days': 10}, {'hk_bl_days': 0}), [])        # never = less
        self.assertEqual(hk.deletes_more({}, {'hk_hold_hours': 1, 'hk_noroute_return_days': 2}), [])

    def test_each_widening(self):
        cases = [({}, {'hk_bl_days': 30}, ['hk_bl_days']),
                 ({'hk_pn_read_days': 0}, {'hk_pn_read_days': 900}, ['hk_pn_read_days']),
                 ({}, {'hk_trash_days': 1}, ['hk_trash_days']),
                 ({}, {'hk_archive': False}, ['hk_archive']),
                 ({}, {'hk_dry_run': False}, ['hk_dry_run']),
                 ({'hk_on': False, 'hk_dry_run': False}, {'hk_on': True, 'hk_dry_run': False}, ['hk_on']),
                 ({'hk_lifetime': False}, {'hk_lifetime': True}, ['hk_lifetime']),
                 ({}, {'hk_lifetime_max': 30}, ['hk_lifetime_max']),
                 ({}, {'hk_lifetime_min_pn': 1}, ['hk_lifetime_min_pn'])]
        for old, new, want in cases:
            self.assertEqual(hk.deletes_more(old, new), want, (old, new))

    def test_rules(self):
        rule = {'match': 'from', 'value': 'MD5AUT', 'days': 7}
        self.assertEqual(hk.deletes_more({}, {'hk_rules': [rule]}), ['hk_rules'])
        self.assertEqual(hk.deletes_more({'hk_rules': [rule]}, {'hk_rules': [dict(rule, value=' md5aut')]}), [])
        self.assertEqual(hk.deletes_more({'hk_rules': [rule]}, {'hk_rules': [dict(rule, days=3)]}), ['hk_rules'])
        self.assertEqual(hk.deletes_more({'hk_rules': [rule]}, {'hk_rules': [dict(rule, days=30)]}), [])
        self.assertEqual(hk.deletes_more({'hk_rules': [rule]}, {'hk_rules': []}), [])

    def test_dry_run_over(self):
        self.assertFalse(hk.dry_run_over({}))
        self.assertTrue(hk.dry_run_over({'hk_dry_run': False}))
        self.assertFalse(hk.dry_run_over({'hk_dry_run': False, 'hk_on': False}))
        self.assertFalse(hk.dry_run_over('x'))


class TestDeletesMoreFailClosed(unittest.TestCase):
    """ CORE>BBS-28: missing keys keep the stored value; unknown or bad form counts as deleting more """

    def test_missing_key_keeps_stored(self):
        self.assertEqual(hk.deletes_more({'hk_bl_days': 10}, {'hk_pn_read_days': 120}), [])
        self.assertEqual(hk.deletes_more({'hk_dry_run': False}, {'hk_bl_days': 90}), [])

    def test_unknown_or_bad_form(self):
        self.assertEqual(hk.deletes_more({}, {'nope': 1}), ['nope'])
        self.assertEqual(hk.deletes_more({}, {'hk_bl_days': '5'}), ['hk_bl_days'])
        self.assertEqual(hk.deletes_more({}, {'hk_trash_days': 99999}), ['hk_trash_days'])
        self.assertEqual(hk.deletes_more({}, {'hk_rules': [{'match': 'to'}]}), ['hk_rules'])
        self.assertEqual(hk.deletes_more({}, None), ['bbs_hk_cfg'])
        self.assertEqual(hk.deletes_more({}, {'hk_archive': 0}), ['hk_archive'])


class TestReturn(unittest.TestCase):
    """ spec 5: return of a PN without a way (off by default; the caller keeps the limits) """
    HEAD = b'R:261228/0100Z @:MD2BBS.#TST.DEU.EU\r\nR:261227/2300Z @:MD1BBS.#TST.DEU.EU\r\n'

    def pn(self, **kw):
        m = dict(typ='P', bid='A1MD1BBS', to_call='MD3XYZ', to_bbs='MD9BBS.#TST.DEU.EU', from_call='md1abc-2',
                 subject='hi', header=self.HEAD, msg=b'\r\n'.join(b'l%d' % n for n in range(15)))
        m.update(kw)
        return m

    def test_format(self):
        r = hk.return_mail(self.pn(), 'MD2BBS', 'no route', '29.12.26', 10)
        self.assertEqual((r['to_call'], r['to_bbs'], r['subject']),
                         ('MD1ABC', 'MD1BBS.#TST.DEU.EU', 'Undelivered mail in MD2BBS'))
        lines = r['msg'].split('\r')
        self.assertEqual(lines[:5], ['MD2BBS 29.12.26', 'no route', '', 'SP MD3XYZ @ MD9BBS.#TST.DEU.EU < MD1ABC',
                                     'hi'])
        self.assertEqual(lines[5:-1], [f'l{n}' for n in range(10)])

    def test_never(self):
        for kw in (dict(typ='B'), dict(subject='Undelivered mail in MD9BBS'), dict(from_call='SYSOP'),
                   dict(header=b''), dict(from_call='')):
            self.assertIsNone(hk.return_mail(self.pn(**kw), 'MD2BBS', 'x', 'd'), kw)


class TestCheckAll(unittest.TestCase):
    """ the save path (bbs_cfg_check.check_all) refuses a bad bbs_hk_cfg """

    def test_errors_in_check_all(self):
        from bbs.bbs_cfg_check import check_all
        from cfg.default_config import getNew_BBS_cfg
        good = dict(getNew_BBS_cfg(), user='MD2BBS')
        self.assertFalse([e for e in check_all(good, {})[0] if e[0].startswith('bbs_hk_cfg')])
        bad = dict(good, bbs_hk_cfg={'hk_bl_days': -3})
        self.assertIn(('bbs_hk_cfg.hk_bl_days', 'bbs_err_range', -3),
                      [e for e in check_all(bad, {})[0]])
        self.assertIn('bbs_hk_cfg', [e[0] for e in check_all(dict(good, bbs_hk_cfg=[]), {})[0]])
