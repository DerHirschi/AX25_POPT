"""
R41 held mails in the BOX (SKIZZE_HELD_MAILS §3, agreements DEV-CLI CLI>BBS-31/32 and DEV-Rechte RECHTE>BBS-1):
LH / RH / RE / KH / HOLD [R|OK|DEL|UNDO], the J/N question, the rights (SYS, or the function right with a proven
call) and the hint after the BOX entry. The DB is FakeHoldDB (the DEV-DB contract). Calls invented (MD<n>xxx).
"""
import time
import unittest
from unittest.mock import patch

from cli_fake import make_cli, resolve, allowed_full
from bbs import bbs_hold, bbs_hold_cli
from test_bbs_hold import FakeHoldDB

HOLD_CMDS = ['HOLD', 'LH', 'RH', 'RE', 'KH']


class Base(unittest.TestCase):

    def setUp(self):
        self.db = FakeHoldDB()
        self.db.add(1, '31_MD3BB', subject='Treffen\x1b[2J', msg=b'Hallo\x1b[31m rot\r')
        self.db.add(2, '32_MD5BB', typ='B', to='ALLE', to_bbs='EU', reason='rule:3')
        self.db.add(3, '33_MD6BB', typ='B', reason='no_crc')
        self.log_p = patch('cli.cli_frontends.cliBOX.log_throttled')
        self.log_p.start()
        self.hold_log = patch.object(bbs_hold, 'logger')
        self.hold_log.start()

    def tearDown(self):
        self.log_p.stop()
        self.hold_log.stop()

    def box(self, sysop=True, right=False, proven=True):
        c, sent = make_cli('BOX', allowed=allowed_full('BOX') + HOLD_CMDS, sysop=sysop)
        c._bbs.get_hold.return_value = bbs_hold.BBSHold(self.db)
        c.rights_manager.is_cli_right.return_value = right
        c.is_unproven_guest = lambda: not proven
        c._call_unproven = lambda: not proven
        return c

    def run_cmd(self, c, name, args=''):
        c._parameter = [w.encode() for w in args.split()]
        return getattr(c, {'HOLD': '_cmd_box_hold', 'LH': '_cmd_box_lh', 'RH': '_cmd_box_rh', 'RE': '_cmd_box_re',
                           'KH': '_cmd_box_kh'}[name])()

    def flags(self):
        return {bid: r['flag'] for bid, r in self.db.rows.items()}


class TestRights(Base):

    def test_no_right_nothing(self):
        c = self.box(sysop=False, right=False)
        for name, args in (('LH', ''), ('RH', '1'), ('RE', '1'), ('KH', '1'), ('HOLD', 'UNDO 1')):
            self.assertIn('Sysop only', self.run_cmd(c, name, args))
        self.assertEqual(self.db.calls, [])                                     # not even the list was read
        self.assertEqual(set(self.flags().values()), {'H'})

    def test_right_without_sys_needs_a_proven_call(self):
        c = self.box(sysop=False, right=True, proven=False)                       # a Telnet guest claiming a call
        self.assertIn('Sysop only', self.run_cmd(c, 'LH'))
        c = self.box(sysop=False, right=True, proven=True)
        self.assertIn('Held mails: 3', self.run_cmd(c, 'LH'))
        # not a Telnet guest for sysop_right, but the BOX does not count the call as proven (_pn_call):
        # a right without SYS is not enough then (F-RM1)
        c._call_unproven = lambda: True
        self.assertIn('Sysop only', self.run_cmd(c, 'LH'))
        c._BaycomAuth_srv._is_auth = True                                          # with SYS it is
        self.assertIn('Held mails: 3', self.run_cmd(c, 'LH'))

    def test_release_needs_its_own_right_too(self):
        c = self.box(sysop=False, right=True)
        c.rights_manager.is_cli_right.side_effect = lambda call, right, auth, **kw: right == 'bbs_hold_view'
        self.assertIn('Held mails', self.run_cmd(c, 'LH'))
        self.assertIn('Sysop only', self.run_cmd(c, 'RE', '1'))
        self.assertIn('Sysop only', self.run_cmd(c, 'KH', '1'))
        self.assertEqual(set(self.flags().values()), {'H'})


class TestCommands(Base):

    def test_list(self):
        out = self.run_cmd(self.box(), 'LH')
        lines = [ln for ln in out.split('\r') if ln]
        self.assertTrue(lines[0].startswith('Held mails: 3'))
        self.assertTrue(lines[1].split()[:3] == ['No', 'T', 'From'])
        self.assertIn('Treffen?[2J', out)
        self.assertNotIn('\x1b', out)
        self.assertIn('rule 3', out)
        self.assertTrue(all(len(ln) <= bbs_hold_cli.LINE_MAX for ln in lines))

    def test_read_cleaned(self):
        c = self.box()
        out = self.run_cmd(c, 'RH', '1')
        self.assertIn('Hallo?[31m rot', out)
        self.assertNotIn('\x1b', out)
        self.assertIn('RE 1 release', out)
        self.assertEqual(out, self.run_cmd(c, 'HOLD', 'R 1'))

    def test_release_and_race(self):
        c = self.box()
        self.run_cmd(c, 'LH')
        self.assertIn('Released: 1, 3', self.run_cmd(c, 'RE', '1,3'))
        self.assertEqual(self.flags(), {'31_MD3BB': '$', '32_MD5BB': 'H', '33_MD6BB': '$'})
        self.assertIn('no longer in this state): 1', self.run_cmd(c, 'HOLD', 'OK 1'))
        self.assertEqual(self.db.calls[-1][3:], ('MD1USR', 'BOX'))               # who and which way, for the log

    def test_discard_asks_and_undo(self):
        c = self.box()
        self.assertIn('(Y/N)', self.run_cmd(c, 'KH', '2'))
        self.assertIn('Cancelled', c._hold_answer(b'N\r'))
        self.assertEqual(self.flags()['32_MD5BB'], 'H')
        self.run_cmd(c, 'HOLD', 'DEL 2')
        self.assertIn('Discarded: 2', c._hold_answer(b'j\r'))
        self.assertEqual(self.flags()['32_MD5BB'], 'DL')
        self.assertIn('Restored: 2', self.run_cmd(c, 'HOLD', 'UNDO 2'))           # the number of the last list
        self.assertEqual(self.flags()['32_MD5BB'], 'H')

    def test_other_line_cancels_and_runs(self):
        c = self.box()
        self.run_cmd(c, 'KH', '2')
        self.assertIsNone(c._hold_answer(b'LH\r'))                               # run as a command
        self.assertIsNone(c._hold_pending)
        self.assertEqual(self.flags()['32_MD5BB'], 'H')

    def test_late_yes_does_nothing(self):
        c = self.box()
        self.run_cmd(c, 'KH', '2')
        action, bids, nums, _deadline = c._hold_pending
        c._hold_pending = (action, bids, nums, time.time() - 1)
        self.assertIn('Cancelled', c._hold_answer(b'J\r'))
        self.assertEqual(self.flags()['32_MD5BB'], 'H')

    def test_many_release_asks(self):
        for n in range(4, 10):
            self.db.add(n, f'3{n}_MD7BB')
        c = self.box()
        self.run_cmd(c, 'LH')
        self.assertIn('(Y/N)', self.run_cmd(c, 'RE', '1-6'))                    # 6: question first
        self.assertEqual(set(self.flags().values()), {'H'})
        self.assertIn('Released: 1, 2, 3, 4, 5', c._hold_answer(b'Y\r'))
        self.assertEqual(list(self.flags().values()).count('$'), 6)
        self.assertIn('Released: 7, 8, 9', self.run_cmd(c, 'RE', '7-9'))       # 3: no question

    def test_bad_numbers(self):
        c = self.box()
        self.assertIn('Unknown number: 9', self.run_cmd(c, 'RH', '9'))
        for args in ('x', '0', '3-1', '1-100', ''):
            self.assertIn('HOLD [R|OK|DEL|UNDO]', self.run_cmd(c, 'RE', args))
        self.assertIn('HOLD [R|OK|DEL|UNDO]', self.run_cmd(c, 'HOLD', 'XY 1'))
        self.assertEqual(set(self.flags().values()), {'H'})

    def test_no_held_mails(self):
        self.db.rows.clear()
        self.assertIn('No held mails', self.run_cmd(self.box(), 'LH'))

    def test_db_error(self):
        self.db.bbs_hold_list = lambda limit=200: (_ for _ in ()).throw(RuntimeError('db gone'))
        self.assertIn('cannot be read', self.run_cmd(self.box(), 'LH'))


class TestLoginHint(Base):

    def test_hint(self):
        c = self.box()
        c._bbs.held_summary.return_value = dict(count=3, pn=1, bl=2, oldest_ts=None)
        self.assertIn('*** 3 mails held (1 PN, 2 bulletins)', c._hold_login_hint(c._bbs))
        c._bbs.held_summary.return_value = dict(count=0, pn=0, bl=0, oldest_ts=None)
        self.assertEqual(c._hold_login_hint(c._bbs), '')

    def test_no_hint_without_the_right(self):
        c = self.box(sysop=False, right=False)
        c._bbs.held_summary.return_value = dict(count=3, pn=1, bl=2, oldest_ts=None)
        self.assertEqual(c._hold_login_hint(c._bbs), '')
        c._bbs.held_summary.assert_not_called()


class TestResolve(Base):

    def test_names(self):
        c = self.box()
        for text, cmd in (('LH', 'LH'), ('RH', 'RH'), ('RE', 'RE'), ('KH', 'KH'), ('HO', 'HOLD'), ('HOLD', 'HOLD'),
                          ('L', 'L'), ('R', 'R'), ('K', 'K'), ('LL', 'LL'), ('KM', 'KM')):
            self.assertEqual(resolve(c, text), cmd, text)


class TestParse(unittest.TestCase):

    def test_numbers(self):
        self.assertEqual(bbs_hold_cli.parse_numbers([b'1,3', b'2']), [1, 2, 3])
        self.assertEqual(bbs_hold_cli.parse_numbers(['2-4']), [2, 3, 4])
        for bad in ([], ['a'], ['0'], ['5-2'], ['1-60'], [','.join(str(n) for n in range(1, 60))], ['-3']):
            with self.assertRaises(ValueError):
                bbs_hold_cli.parse_numbers(bad)


if __name__ == '__main__':
    unittest.main()
