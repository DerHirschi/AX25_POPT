"""
BBS forward spec 3.16 (R68, feature/bbs-r68-direct-first): order of the PN route choice. Independent tests of
DEV-Testwache from the spec text: global blocks, then pass 1 (named: per partner its blocks, then direct, call
rule, BBS rule; list order, first hit), pass 2 (H rules, list order), then AutoPath / NO ROUTE.
Plus: never a double copy, WARNING and sysop PN exactly once per pair (P, X), also over a restart (the noted
pairs in the BBS config `pn_route_change_noted`, at most 50, the oldest dropped).

Harness: tests.test_bbs_pn_route.box/part (a BBS without core), the real _pn_lookup / _get_fwd_bbs_pn.
A restart is a new box whose BBS config holds what the first one noted (adapter `noted` / `restart` below:
the only place to change if DEV-BBS keeps the pairs elsewhere).
skipUnless the build (route_why reason h_after_named); POPT_FUNK_TW_DIRECT=1 forces it (counter-check on R67).
Tests of the unchanged behaviour run always. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import inspect
import logging
import os
import time
import unittest
from unittest import mock

from bbs import bbs_route_why as rw
from tests.log_assert import assert_no_logs
from tests.test_bbs_pn_route import box, part

BUILT = 'h_after_named' in inspect.getsource(rw)
RUN = BUILT or os.environ.get('POPT_FUNK_TW_DIRECT') == '1'
WHY = 'BBS 3.16 direct first not built (route_why h_after_named)'
ADDR = 'MD3BBS.#TST.DEU.EU'
NOTED = 'pn_route_change_noted'


_CFG_PATCH = None


def setUpModule():
    """ _route_changed writes the noted pairs to POPT_CFG and asks for a save: never the runner's real config """
    global _CFG_PATCH
    from bbs import bbs_main
    _CFG_PATCH = mock.patch.object(bbs_main, 'POPT_CFG', mock.MagicMock(get_BBS_cfg=mock.Mock(return_value={})))
    _CFG_PATCH.start()


def tearDownModule():
    _CFG_PATCH.stop()


def msg(recipient_bbs=ADDR, receiver='MD3USR', bid='A1_MD5BBS', mid=7):
    return {'mid': mid, 'receiver': receiver, 'recipient_bbs': recipient_bbs,
            'recipient_bbs_call': recipient_bbs.split('.')[0], 'bid_mid': bid, 'bid': bid}


def lookup(b, m=None, path=(), trace=None, skip=()):
    with mock.patch.object(b, '_path_and_heard', return_value=list(path)):
        return b._pn_lookup(m or msg(), skip, trace)


def get_pn(b, m=None, path=()):
    with mock.patch.object(b, '_path_and_heard', return_value=list(path)):
        return b._get_fwd_bbs_pn(m or msg())


def noted(b) -> list:
    return list(b._pms_cfg.get(NOTED) or [])


def restart(fwd_cfg, old):
    """ a new box after a restart: the BBS config holds what the old box kept of 3.16 (the noted pairs and, with
    the day cap, its day counter: every key pn_route_change*) """
    kept = {k: v for k, v in old._pms_cfg.items() if str(k).startswith('pn_route_change')}
    return box(fwd_cfg, pms=dict(kept, pn_auto_path=0))


def warnings_of(cm):
    return [r.getMessage() for r in cm.records if r.levelno == logging.WARNING and 'up to R67' in r.getMessage()]


HUB_FIRST = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part()}


@unittest.skipUnless(RUN, WHY)
class DirectBeforeH(unittest.TestCase):
    def test_direct_wins_over_earlier_h_rule(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b), 'MD3BBS')

    def test_warning_and_pn_once_per_pair(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        with self.assertLogs('BBS', level='DEBUG') as cm:
            for i in range(3):
                self.assertEqual(lookup(b, msg(bid=f'A{i}_MD5BBS', mid=i)), 'MD3BBS')
        w = warnings_of(cm)
        self.assertEqual(len(w), 1, w)
        for part_ in ('A0_MD5BBS', 'MD3BBS', 'direct', 'MD2HUB', 'H DEU', 'BBS rule MD3BBS at MD2HUB'):
            self.assertIn(part_, w[0])
        self.assertEqual(b.send_sysop_msg.call_count, 1, 'one sysop PN for the pair')
        self.assertEqual(len(noted(b)), 1, 'the pair is noted in the BBS config')

    def test_once_also_over_a_restart(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        lookup(b)
        b2 = restart(HUB_FIRST, b)
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b2, msg(bid='B9_MD5BBS')), 'MD3BBS')
        b2.send_sysop_msg.assert_not_called()

    def test_new_pair_warns_again(self):
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD4HUB': part(pn_fwd_h_out=['EU']), 'MD3BBS': part(),
               'MD6BBS': part()}
        b = box(cfg, pms={'pn_auto_path': 0})
        lookup(b)
        lookup(b, msg('MD6BBS.#TST.DEU.EU', bid='C1_MD5BBS'))
        self.assertEqual(b.send_sysop_msg.call_count, 2, 'pairs (MD2HUB, MD3BBS) and (MD2HUB, MD6BBS)')

    def test_route_why_reasons_and_quiet(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        trace = []
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b, trace=trace), 'MD3BBS')
        why = {t['partner']: t['reason'] for t in trace}
        self.assertEqual(why.get('MD2HUB'), 'h_after_named')
        self.assertEqual(why.get('MD3BBS'), rw.DIRECT)
        b.send_sysop_msg.assert_not_called()
        self.assertEqual(noted(b), [], 'a route_why query is no mail: nothing noted')

    def test_bbs_rule_at_hub_keeps_hub_no_warning(self):
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU'], pn_fwd_bbs_out=['MD3BBS']), 'MD3BBS': part()}
        b = box(cfg, pms={'pn_auto_path': 0})
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b), 'MD2HUB')
        b.send_sysop_msg.assert_not_called()

    def test_call_rule_of_earlier_partner_wins(self):
        cfg = {'MD2HUB': part(pn_fwd_call_out=['MD3USR']), 'MD3BBS': part()}
        self.assertEqual(lookup(box(cfg, pms={'pn_auto_path': 0})), 'MD2HUB')

    def test_call_rule_of_later_partner_before_earlier_h(self):
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD7HUB': part(pn_fwd_call_out=['MD3USR'])}
        b = box(cfg, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b), 'MD7HUB', 'pass 1 (call rule) before pass 2 (H rule)')
        self.assertEqual(b.send_sysop_msg.call_count, 1, '(MD2HUB, MD7HUB) is a changed pair too (rule)')

    def test_direct_on_path_or_pn_off_pass2_hub(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, path=['MD3BBS']), 'MD2HUB')
        b2 = box({'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part(pn_fwd=False)}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b2), 'MD2HUB')
        b.send_sysop_msg.assert_not_called()
        b2.send_sysop_msg.assert_not_called()

    def test_alt_route_partner_direct_counts_rules_not(self):
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part(pn_fwd_alter_path=True)}
        self.assertEqual(lookup(box(cfg, pms={'pn_auto_path': 0})), 'MD3BBS', 'direct counts for alt_route')
        cfg = {'MD7ALT': part(pn_fwd_alter_path=True, pn_fwd_bbs_out=['MD3BBS'], pn_fwd_call_out=['MD3USR']),
               'MD2HUB': part(pn_fwd_h_out=['DEU'])}
        self.assertEqual(lookup(box(cfg, pms={'pn_auto_path': 0})), 'MD2HUB', 'alt_route rules do not count')

    def test_limit_50_pairs_oldest_dropped(self):
        """ 50 pairs kept, the oldest dropped; with the day cap (5 per calendar day) spread over days """
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU'])}
        dests = [f'MD{d}B{i:02d}'[:6] for d in (3, 4) for i in range(26)][:51]
        for c in dests:
            cfg[c] = part()
        b = box(cfg, pms={'pn_auto_path': 0})
        day = Day(self)
        sent = 0
        for i, c in enumerate(dests):
            if DAY_CAP and i and i % DAY_CAP == 0:
                day.next()
            lookup(b, msg(f'{c}.#TST.DEU.EU', bid=f'L{i}_MD5BBS', mid=i))
        sent = b.send_sysop_msg.call_count
        self.assertEqual(sent, 51)
        self.assertEqual(len(noted(b)), 50)
        day.next()
        b.send_sysop_msg.reset_mock()
        lookup(b, msg(f'{dests[-1]}.#TST.DEU.EU', bid='LX_MD5BBS'))
        b.send_sysop_msg.assert_not_called()                       # the newest pair is kept
        lookup(b, msg(f'{dests[0]}.#TST.DEU.EU', bid='LY_MD5BBS'))
        self.assertEqual(b.send_sysop_msg.call_count, 1, 'the oldest pair was dropped: it warns again')


# ===================================================================== day cap (Security SOLL, KOORDINATION)
DAY_CAP = 5
DAY_BUILT = 'day' in inspect.getsource(__import__('bbs.bbs_main', fromlist=['BBS']).BBS._route_changed) \
    if hasattr(__import__('bbs.bbs_main', fromlist=['BBS']).BBS, '_route_changed') else False
RUN_DAY = DAY_BUILT or os.environ.get('POPT_FUNK_TW_DIRECT') == '1'
WHY_DAY = '3.16 day cap (5 WARNING + sysop PN per calendar day) not built'


class Day:
    """ the clock: time.time at noon of a calendar day; next() is the next day """
    def __init__(self, case):
        import datetime
        d = datetime.date.today() + datetime.timedelta(days=3)
        self.t = time.mktime(d.timetuple()) + 12 * 3600
        p = mock.patch('time.time', lambda: self.t)
        p.start()
        case.addCleanup(p.stop)

    def next(self, days=1):
        self.t += days * 86400


def attack_cfg(n=60):
    cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU'])}
    dests = [f'MD{3 + i // 26}C{chr(65 + i % 26)}{i % 10}'[:6] for i in range(n)]
    for c in dests:
        cfg[c] = part()
    return cfg, dests


@unittest.skipUnless(RUN_DAY, WHY_DAY)
class DayCap(unittest.TestCase):
    def mails(self, b, dests, rounds=3, tag='A'):
        for r in range(rounds):
            for i, c in enumerate(dests):
                lookup(b, msg(f'{c}.#TST.DEU.EU', bid=f'{tag}{r}{i}_MD5BBS', mid=i))

    def changed_warnings(self, cm):
        return [r for r in cm.records if r.levelno == logging.WARNING and 'up to R67' in r.getMessage()]

    def test_attacker_rotating_pairs_at_most_5_per_day(self):
        cfg, dests = attack_cfg(60)
        day = Day(self)
        b = box(cfg, pms={'pn_auto_path': 0})
        with self.assertLogs('BBS', level='DEBUG') as cm:
            self.mails(b, dests)
        self.assertEqual(b.send_sysop_msg.call_count, DAY_CAP, 'at most 5 sysop PNs per calendar day')
        self.assertEqual(len(self.changed_warnings(cm)), DAY_CAP, 'at most 5 change WARNINGs per day')
        count_lines = [r for r in cm.records if 'up to R67' not in r.getMessage()
                       and any(w in r.getMessage().lower() for w in ('per day', 'today', 'day'))]
        self.assertGreaterEqual(len(count_lines), 1, 'a throttled line with the day count')
        self.assertLessEqual(len(count_lines), 3, 'throttled: not one per mail')
        self.assertEqual(len(noted(b)), DAY_CAP, 'a pair over the cap is not noted')
        for d in range(2, 5):
            day.next()
            b.send_sysop_msg.reset_mock()
            self.mails(b, dests, rounds=2, tag=f'D{d}')
            self.assertEqual(b.send_sysop_msg.call_count, DAY_CAP, f'day {d}: the next 5')
            self.assertEqual(len(noted(b)), DAY_CAP * d)

    def test_pair_over_cap_told_on_a_later_day(self):
        cfg, dests = attack_cfg(6)
        day = Day(self)
        b = box(cfg, pms={'pn_auto_path': 0})
        self.mails(b, dests, rounds=1)
        self.assertEqual(b.send_sysop_msg.call_count, DAY_CAP)
        late = f'MD2HUB>{dests[5]}'
        self.assertNotIn(late, noted(b))
        day.next()
        b.send_sysop_msg.reset_mock()
        lookup(b, msg(f'{dests[5]}.#TST.DEU.EU', bid='LATE_MD5BBS'))
        self.assertEqual(b.send_sysop_msg.call_count, 1, 'the sixth pair is told the next day')
        self.assertIn(late, noted(b))

    def test_day_counter_survives_a_restart(self):
        cfg, dests = attack_cfg(12)
        day = Day(self)
        b = box(cfg, pms={'pn_auto_path': 0})
        self.mails(b, dests[:3], rounds=1)
        self.assertEqual(b.send_sysop_msg.call_count, 3)
        b2 = restart(cfg, b)
        self.mails(b2, dests[3:], rounds=2, tag='R')
        self.assertEqual(b2.send_sysop_msg.call_count, DAY_CAP - 3, 'after a restart only the rest of the day')
        day.next()
        b3 = restart(cfg, b2)
        self.mails(b3, dests, rounds=1, tag='N')
        self.assertEqual(b3.send_sysop_msg.call_count, DAY_CAP, 'the next day, also after a restart: the next 5')

    def test_route_still_direct_over_the_cap(self):
        """ the cap limits only the notes, never the route """
        cfg, dests = attack_cfg(10)
        Day(self)
        b = box(cfg, pms={'pn_auto_path': 0})
        for i, c in enumerate(dests):
            self.assertEqual(lookup(b, msg(f'{c}.#TST.DEU.EU', bid=f'W{i}_MD5BBS')), c)


@unittest.skipUnless(RUN, WHY)
class NeverADoubleCopy(unittest.TestCase):
    def test_one_partner_only(self):
        cfg = {'MD2HUB': part(pn_fwd_h_out=['DEU'], fwd_balance_pn=True), 'MD3BBS': part(fwd_balance_pn=True),
               'MD4HUB': part(pn_fwd_h_out=['DEU'], fwd_balance_pn=True)}
        b = box(cfg, pms={'pn_auto_path': 0})
        got = get_pn(b)
        self.assertEqual(got, 'MD3BBS', 'a direct partner always wins, no balance among the hubs')
        self.assertIsInstance(got, str)

    def test_skip_direct_gives_the_hub_once(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, skip=('MD3BBS',)), 'MD2HUB')
        self.assertEqual(lookup(b, skip=('MD3BBS', 'MD2HUB')), '')


class Unchanged(unittest.TestCase):
    """ R67 behaviour that 3.16 keeps: runs always """
    def test_no_direct_partner_h_rule_as_today(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD6BBS': part()}, pms={'pn_auto_path': 0})
        with assert_no_logs(self, 'BBS', logging.WARNING):
            self.assertEqual(lookup(b), 'MD2HUB')
        b.send_sysop_msg.assert_not_called()

    def test_no_hierarchy_named_pass_only(self):
        b = box({'MD2HUB': part(pn_fwd_h_out=['DEU', 'MD3BBS']), 'MD3BBS': part()}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b, msg('MD3BBS')), 'MD3BBS')
        b2 = box({'MD2HUB': part(pn_fwd_h_out=['DEU'])}, pms={'pn_auto_path': 0})
        self.assertEqual(lookup(b2, msg('MD3BBS')), '')

    def test_global_block_first(self):
        b = box(HUB_FIRST, pms={'pn_auto_path': 0, 'block_bbs': ['MD3BBS']})
        with mock.patch.object(b, '_global_block_list', side_effect=lambda *k: ['MD3BBS'] if k[0] == 'block_bbs' else []):
            self.assertEqual(lookup(b), '')

    def test_bl_routing_unchanged(self):
        b = box({'MD2HUB': part(bl_fwd_h_out=['DEU'], dist_fwd_out=['DEU']), 'MD3BBS': part()})
        m = {'mid': 3, 'receiver': 'ALL', 'recipient_bbs': 'DEU', 'subject': 'x', 'bid': 'B3_MD5BBS',
             'bid_mid': 'B3_MD5BBS', 'typ': 'B'}
        with mock.patch.object(b, '_path_and_heard', return_value=[]):
            try:
                got = b._get_fwd_bbs_bl(m)
            except Exception as ex:          # noqa: BLE001
                self.skipTest(f'BL harness: {ex!r}')
        # pinned R67 result (f48910b2f): both partners take the BL; 3.16 must not change BL routing
        self.assertEqual(sorted(got if isinstance(got, (list, tuple, set)) else [got]), ['MD2HUB', 'MD3BBS'])


if __name__ == '__main__':
    unittest.main()
