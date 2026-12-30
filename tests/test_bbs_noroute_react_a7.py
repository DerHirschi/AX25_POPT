""" A7 bbs_forward.md 3.8.3 b (SECURITY>BBS-127 MUSS 1, SOLL 1, SOLL 2): the reaction to a recognised no-route
report - block per partner and recipient, reroute only with noroute_reroute, else Hold, one sysop PN per partner and
UTC day. Every point with its counter test. Invented calls only. """
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from bbs import bbs_noroute as nr
from bbs import bbs_noroute_block as nb
from bbs import bbs_noroute_react as react
from test_bbs_fwd_reroute_t3 import A, B, _Sec
from test_bbs_noroute_t6 import BID, BOX, NOW, Box, report

RKEY = 'MD6GGG@MD8FAR'          # the recipient of our PN (FakeDB: to MD6GGG, target MD8FAR)


class _Base(unittest.TestCase):
    def setUp(self):
        self.sec = _Sec()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.bbs = Box()
        self.bbs._pms_cfg['noroute_reroute'] = False        # factory

    def run_one(self, now=NOW, **kw):
        msg, partner = report(**kw)
        nr.note(self.bbs, msg, partner)
        nr.task(self.bbs, now)

    def hint_whys(self):
        return [h['why'] for h in nr.get_hints(self.bbs).rows()]


class TestMust1(_Base):
    def test_report_over_another_partner_hint_only(self):
        self.bbs.send()                                     # sent over A
        self.run_one(partner=B, path=(f'R:261229/0800z @:{B}.#TST.DEU.EU', f'R:261229/0759z @:{BOX}.#TST.DEU.EU'))
        self.assertEqual(self.hint_whys(), [nr.WHY_PARTNER])
        self.assertEqual(self.bbs._noroute_blocks.entries(), [])
        self.assertEqual(self.bbs.pns, [])

    def test_bid_never_handed_to_that_partner_hint_only(self):
        self.bbs.send()
        self.bbs._db.rows[BID] = [(A, 'F')]                  # no queue row S+
        self.run_one()
        self.assertEqual(self.hint_whys(), [nr.WHY_NO_CAND])
        self.assertEqual(self.bbs._noroute_blocks.entries(), [])

    def test_counts_over_the_same_partner(self):            # counter test
        self.bbs.send()
        self.run_one()
        self.assertEqual([e['key'] for e in self.bbs._noroute_blocks.entries(A)], [RKEY])


class TestReaction(_Base):
    def test_switch_off_hold_no_reroute(self):
        self.bbs.send()
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})
        self.assertEqual(self.sec.audits[-1][2]['step'], react.ACT_HOLD_NONE)     # no DB step yet
        self.assertIn(BOX, self.bbs.pns[-1][1])

    def test_hold_with_the_db_step(self):
        self.bbs._db.bbs_hold_by_bid = mock.Mock(return_value='ok')
        self.bbs.send()
        self.run_one()
        self.bbs._db.bbs_hold_by_bid.assert_called_once_with(BID, 'noroute', 'SYSTEM')
        self.assertEqual(self.sec.audits[-1][2]['step'], react.ACT_HELD)
        self.bbs._db.bbs_hold_by_bid.return_value = 'state'
        self.assertEqual(react._hold(self.bbs, BID), react.ACT_HOLD_FAIL)

    def test_hold_answers_of_the_db_step(self):
        """ DB>BBS-33: 'ok' held now, 'H' held already, another state / None / an error: not held """
        fnc = self.bbs._db.bbs_hold_by_bid = mock.Mock()
        for answer, want in (('ok', react.ACT_HELD), ('H', react.ACT_HELD), ('F', react.ACT_HOLD_FAIL),
                             ('$', react.ACT_HOLD_FAIL), (None, react.ACT_HOLD_FAIL)):
            with self.subTest(answer=answer):
                fnc.return_value = answer
                self.assertEqual(react._hold(self.bbs, BID, {'message_type': 'P'}), want)
        fnc.side_effect = RuntimeError('rolled back')
        with self.assertLogs('BBS', 'ERROR'):
            self.assertEqual(react._hold(self.bbs, BID, {'message_type': 'P'}), react.ACT_HOLD_FAIL)

    def test_hold_only_a_pn(self):
        fnc = self.bbs._db.bbs_hold_by_bid = mock.Mock(return_value='ok')
        self.assertEqual(react._hold(self.bbs, BID, {'message_type': 'B'}), react.ACT_HOLD_FAIL)
        fnc.assert_not_called()
        self.assertEqual(react._hold(self.bbs, BID, {'message_type': 'p'}), react.ACT_HELD)      # counter test

    def test_switch_on_reroute_without_the_blocked(self):
        self.bbs._pms_cfg['noroute_reroute'] = True
        self.bbs.send()
        self.run_one()
        self.assertEqual(self.bbs._db.marks[BID]['from_partner'], A)
        self.assertNotEqual(self.bbs._db.marks[BID]['to_partner'], A)
        self.assertIn(A, self.bbs.lookups[-1])
        self.assertIn(BOX, self.bbs.lookups[-1])

    def test_switch_on_not_a_bool_is_off(self):
        self.bbs._pms_cfg['noroute_reroute'] = 1
        self.bbs.send()
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})

    def test_second_report_over_the_alternative_hold_no_third(self):
        self.bbs._pms_cfg['noroute_reroute'] = True
        self.bbs.send()
        self.run_one()
        to = self.bbs._db.marks[BID]['to_partner']
        self.bbs._db.rows[BID] = [(A, 'S+'), (to, 'S+')]
        self.run_one(partner=to, path=(f'R:261229/0800z @:{to}.#TST.DEU.EU', f'R:261229/0759z @:{BOX}.#TST.DEU.EU'))
        self.assertEqual(sorted(e['partner'] for e in self.bbs._noroute_blocks.entries()), sorted([A, to]))
        self.assertEqual(self.sec.audits[-1][2]['step'], react.ACT_HOLD_NONE)     # one reroute per BID
        self.assertEqual(self.bbs._db.marks[BID]['to_partner'], to)


class TestMust1Step4(_Base):
    def test_third_partner_after_the_reroute_blocks_nothing(self):
        """ SECURITY>BBS-132: step 4 under MUSS 1 too - a report of Q for a BID that only went to P and its
            alternative blocks nothing """
        self.bbs._pms_cfg['noroute_reroute'] = True
        self.bbs.send()
        self.run_one()
        to = self.bbs._db.marks[BID]['to_partner']
        self.bbs._db.rows[BID] = [(A, 'S+'), (to, 'S+')]
        other = next(c for c in self.bbs._fwd_cfg if c not in (A, to))
        self.run_one(partner=other, path=(f'R:261229/0800z @:{other}.#TST.DEU.EU',
                                          f'R:261229/0759z @:{BOX}.#TST.DEU.EU'))
        self.assertEqual([e['partner'] for e in self.bbs._noroute_blocks.entries()], [A])
        self.assertEqual(self.hint_whys()[-1], nr.WHY_PARTNER)


class TestKeyNorm(unittest.TestCase):
    def test_one_form(self):
        """ SECURITY>BBS-132 KANN 1: upper case, no SSID, the box without its H part """
        for call, box in (('md6ggg', 'md8far.#tst.deu.eu'), ('MD6GGG-3', 'MD8FAR-1'), (' MD6GGG ', 'MD8FAR.DEU.EU')):
            with self.subTest(call=call, box=box):
                self.assertEqual(nb.key(call, box), RKEY)
        self.assertEqual(nb.key('', 'MD8FAR'), '')
        self.assertEqual(react.recipient_key({'receiver': 'md6ggg-2', 'recipient_bbs': 'MD8FAR.#TST.DEU.EU'}), RKEY)


class TestBlockList(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = NOW
        self.blocks = nb.Blocks(self.dir, clock=lambda: self.now)

    def test_add_known_expire_lift(self):
        self.assertEqual(self.blocks.add(A, RKEY, BID, 'bcm_unknown', 30), 'added')
        self.assertEqual(self.blocks.add(A, RKEY, BID, 'bcm_unknown', 30), 'known')
        self.assertEqual(self.blocks.partners_for(RKEY), {A})
        self.assertEqual(self.blocks.partners_for('MD6GGG@MD9ZZZ'), set())         # another recipient
        self.now += 31 * 86400
        self.assertEqual(self.blocks.partners_for(RKEY), set())
        self.now = NOW
        self.assertTrue(self.blocks.lift(A, RKEY))
        self.assertFalse(self.blocks.lift(A, RKEY))
        self.assertEqual(self.blocks.partners_for(RKEY), set())

    def test_full_pushes_nothing_out(self):
        """ SOLL 1 """
        for n in range(nb.ENTRIES_MAX):
            self.assertEqual(self.blocks.add(A, f'MD{n:04d}@MD8FAR', BID, 'bcm_unknown'), 'added')
        self.assertEqual(self.blocks.add(A, RKEY, BID, 'bcm_unknown'), 'full')
        self.assertEqual(len(self.blocks.entries(A)), nb.ENTRIES_MAX)
        self.assertIn('MD0000@MD8FAR', [e['key'] for e in self.blocks.entries(A)])
        self.assertEqual(self.blocks.add(B, RKEY, BID, 'bcm_unknown'), 'added')     # another partner has room

    def test_days_range(self):
        self.assertEqual([nb.days_of(v) for v in (1, 365, 0, 366, True, '5', None)], [1, 365, 30, 30, 30, 30, 30])

    def test_bad_values(self):
        for args in (('MD 1', RKEY, BID), (A, 'x@y z', BID), (A, RKEY, 'bad bid!')):
            with self.subTest(args=args):
                self.assertEqual(self.blocks.add(*args, 'bcm_unknown'), 'bad')
        self.assertEqual(self.blocks.add(A, RKEY, BID, 'other'), 'bad')

    def test_file_0600_and_broken(self):
        self.blocks.add(A, RKEY, BID, 'bcm_unknown')
        path = os.path.join(self.dir, nb.FILE_NAME)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(nb.Blocks(self.dir, clock=lambda: NOW).partners_for(RKEY), {A})
        with open(path) as f:
            data = json.load(f)
        data['partners'][A][RKEY]['reason'] = 'x'
        with open(path, 'w') as f:
            json.dump(data, f)
        self.assertEqual(nb.Blocks(self.dir, clock=lambda: NOW).entries(), [])


class TestFullList(_Base):
    def test_full_hold_and_hint(self):
        self.bbs._pms_cfg['noroute_reroute'] = True
        for n in range(nb.ENTRIES_MAX):
            self.bbs._noroute_blocks.add(A, f'MD{n:04d}@MD9ZZZ', BID, 'bcm_unknown')
        self.bbs.send()
        self.run_one()
        self.assertEqual(self.bbs._db.marks, {})                    # full: no reroute, Hold
        self.assertEqual(self.sec.audits[-1][2]['block'], 'full')
        self.assertIn('200', self.bbs.pns[-1][1])


class TestSysopPn(_Base):
    def test_one_pn_per_partner_and_day(self):
        """ SOLL 2 """
        for n in range(3):
            bid = f'{n}_MD0AAA'
            subject = f'Meeting number {n} next weekend at the club'
            self.bbs.send(bid=bid, subject=subject)
            self.run_one(subject='UNKNOWN:' + subject)
        self.assertEqual(len(self.bbs.pns), 1)                      # the first report at once
        self.assertIn('0_MD0AAA', self.bbs.pns[0][1])
        nr.task(self.bbs, min(NOW + 3600, NOW - NOW % 86400 + 86399))   # NOW is the clock: stay in its UTC day
        self.assertEqual(len(self.bbs.pns), 1)                      # the same UTC day: nothing more
        nr.task(self.bbs, NOW + 86400)
        self.assertEqual(len(self.bbs.pns), 2)                      # the next day: the two that waited
        self.assertIn('1_MD0AAA', self.bbs.pns[1][1])
        self.assertIn('2_MD0AAA', self.bbs.pns[1][1])
        self.assertIn(A, self.bbs.pns[1][0])

    def test_react_limit_per_partner(self):
        self.bbs._noroute_react_day = {'day': react._day(NOW), A: react.REACT_PER_PARTNER}
        self.bbs.send()
        self.run_one()
        self.assertEqual(self.hint_whys(), [nr.WHY_LIMIT])
        self.assertEqual(self.bbs._noroute_blocks.entries(), [])


class TestLookupSkip(unittest.TestCase):
    def test_pn_lookup_skips_the_blocked_partner(self):
        from bbs.bbs_main import BBS
        b = object.__new__(BBS)
        b._fwd_cfg = {}
        b._noroute_blocks = nb.Blocks('', clock=lambda: NOW, persist=False)
        b._noroute_blocks.add(A, RKEY, BID, 'bcm_unknown')
        seen = []
        b._pn_lookup = lambda msg, skip, trace: seen.append(tuple(skip)) or ''
        b._get_fwd_bbs_pn({'receiver': 'MD6GGG', 'recipient_bbs_call': 'MD8FAR'})
        b._get_fwd_bbs_pn({'receiver': 'MD6GGG', 'recipient_bbs_call': 'MD9ZZZ'})
        self.assertEqual(seen, [(A,), ()])


class TestKeys(unittest.TestCase):
    def test_k1_defaults(self):
        from bbs import bbs_cfg_compat as k1
        self.assertEqual((k1.new_key({}, 'noroute_reroute'), k1.new_key({}, 'noroute_block_days')), (False, 30))
        self.assertEqual(k1.factory_new_install({})['noroute_reroute'], False)
        self.assertEqual(k1.new_key({'noroute_block_days': 400}, 'noroute_block_days'), 30)


if __name__ == '__main__':
    unittest.main()
