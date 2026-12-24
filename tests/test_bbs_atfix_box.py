"""
KOORDINATION>BBS-111: ATFIX at the BOX prompt - bulletins stored with an empty @BBS before fix BBS-106.
SYS only; without arguments a read-only preview with the area proposal from the BBS log; 'ATFIX <@BBS> ALL|<no>'
asks J/N; the numbers are those of the last preview of the session, a changed list is shown again.
Real SQLite DB in memory, a BBS log in a temp dir. Calls invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

from cli_fake import make_cli, allowed_full
from db_fixtures import make_memory_db
from test_db_bbs_search import put_in

from bbs import bbs_empty_at

OWN = 'MD1BBS'
LOG = """2026-12-24 12:22:42,740 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser> Add : BID-MID: WP1_MD3AAA
2026-12-24 12:22:42,741 - INFO: BBS-Conn (MD4CCC): RX-Header-Parser> Add : BID-MID: Z2_MD3AAA
2026-12-24 12:22:42,741 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser>   message_type : B
2026-12-24 12:22:42,742 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser>   receiver : WP
2026-12-24 12:22:42,742 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser>   recipient_bbs : EU
2026-12-24 12:22:42,743 - INFO: BBS-Conn (MD4CCC): RX-Header-Parser>   recipient_bbs : WW
2026-12-24 12:22:43,100 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser> Add : BID-MID: X9_MD3AAA
2026-12-24 12:22:43,101 - INFO: BBS-Conn (MD3AAA): RX-Header-Parser>   recipient_bbs : E\x01U
"""


class Base(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        put_in(self.db, 'WP1_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')
        put_in(self.db, 'Z2_MD3AAA', to_call='Z', to_bbs='', typ='B', flag='F')
        put_in(self.db, 'N3_MD3AAA', to_call='INFO', to_bbs='', typ='B', flag='H')
        put_in(self.db, 'OK4_MD3AAA', to_call='WP', to_bbs='EU', typ='B', flag='F')
        self.logs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.logs)
        with open(os.path.join(self.logs, 'bbs261224.log'), 'w', encoding='latin-1') as fh:
            fh.write(LOG)
        p = patch('cli.cli_frontends.cliBOX.log_throttled')
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(bbs_empty_at, 'BBS_LOG')
        p.start()
        self.addCleanup(p.stop)
        self.checks = []

    def box(self, sysop=True):
        c, sent = make_cli('BOX', allowed=allowed_full('BOX') + ['ATFIX'], sysop=sysop)
        c._bbs.empty_at_preview = lambda: bbs_empty_at.preview(self.db, OWN, log_dir=self.logs)

        def apply(mids, at, by=''):
            changed = bbs_empty_at.apply(self.db, mids, at, by)
            if changed:
                self.checks.append(by)
            return changed
        c._bbs.empty_at_apply = apply
        return c

    @staticmethod
    def run_cmd(c, args=''):
        c._parameter = [w.encode() for w in args.split()]
        return c._cmd_box_atfix()

    def at_of(self, bid):
        return tuple(self.db._send_query_bin("SELECT to_bbs, flag FROM pms_in_msg WHERE BID = %s;", (bid,))[0])


class TestLogProposals(Base):

    def test_from_the_add_block_of_its_session(self):
        found = bbs_empty_at.log_proposals(['WP1_MD3AAA', 'Z2_MD3AAA', 'X9_MD3AAA', 'N3_MD3AAA'], self.logs)
        self.assertEqual({'WP1_MD3AAA': 'EU', 'Z2_MD3AAA': 'WW'}, found)          # control byte: not taken

    def test_newest_log_wins_and_no_dir(self):
        with open(os.path.join(self.logs, 'bbs261225.log'), 'w') as fh:
            fh.write("x - INFO: BBS-Conn (MD3AAA): RX-Header-Parser> Add : BID-MID: WP1_MD3AAA\n"
                     "x - INFO: BBS-Conn (MD3AAA): RX-Header-Parser>   recipient_bbs : DEU\n")
        self.assertEqual({'WP1_MD3AAA': 'DEU'}, bbs_empty_at.log_proposals(['WP1_MD3AAA'], self.logs))
        self.assertEqual({}, bbs_empty_at.log_proposals(['WP1_MD3AAA'], os.path.join(self.logs, 'none')))
        self.assertEqual({}, bbs_empty_at.log_proposals([], self.logs))


class TestAtfix(Base):

    def test_sysop_only(self):
        c = self.box(sysop=False)
        self.assertIn('Sysop only', self.run_cmd(c))
        self.assertIn('Sysop only', self.run_cmd(c, 'EU ALL'))
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))

    def test_preview_reads_only(self):
        c = self.box()
        out = self.run_cmd(c)
        lines = [ln for ln in out.split('\r') if ln]
        self.assertTrue(lines[0].startswith('Bulletins without @BBS: 3'))
        self.assertEqual(['No', 'BID', 'From', 'To', 'Proposal', 'Received'], lines[1].split())
        self.assertEqual(['1', 'WP1_MD3AAA', 'MD2XYZ', 'WP', 'EU'], lines[2].split()[:5])
        self.assertEqual(['2', 'Z2_MD3AAA', 'MD2XYZ', 'Z', 'WW'], lines[3].split()[:5])
        self.assertEqual(['3', 'N3_MD3AAA', 'MD2XYZ', 'INFO', '-'], lines[4].split()[:5])  # not in the log
        self.assertTrue(all(len(ln) <= 79 for ln in lines))
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))
        self.assertEqual([], self.checks)

    def test_apply_asks_then_sets(self):
        c = self.box()
        self.run_cmd(c)
        self.assertIn('Set @EU for 1 bulletin(s) (1)', self.run_cmd(c, 'eu 1'))
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))                    # nothing before the yes
        self.assertIn('@EU set: 1.', c._atfix_answer(b'J\r'))
        self.assertEqual(('EU', '$'), self.at_of('WP1_MD3AAA'))
        self.assertEqual(['MD1USR'], self.checks)
        # the numbers are used up: the next pick needs a new preview, the rest keeps its numbering then
        self.assertIn('First ATFIX', self.run_cmd(c, 'WW 1'))
        out = self.run_cmd(c)
        self.assertIn('Bulletins without @BBS: 2', out)
        self.assertIn('Set @WW for 2 bulletin(s) (1, 2)', self.run_cmd(c, 'WW ALL'))
        self.assertIn('@WW set: 1, 2.', c._atfix_answer(b'y\r'))
        self.assertEqual(('WW', '$'), self.at_of('Z2_MD3AAA'))
        self.assertEqual(('WW', 'H'), self.at_of('N3_MD3AAA'))                   # held stays held
        self.assertIn('No bulletins without @BBS', self.run_cmd(c))

    def test_changed_list_shown_again(self):
        c = self.box()
        self.run_cmd(c)
        put_in(self.db, 'NEW5_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')
        out = self.run_cmd(c, 'EU 1')
        self.assertIn('The list has changed', out)
        self.assertIn('Bulletins without @BBS: 4', out)
        self.assertIsNone(c._atfix_pending)
        self.assertIn('Set @EU', self.run_cmd(c, 'EU 4'))                       # the new preview counts now
        self.assertIn('@EU set: 4.', c._atfix_answer(b'J\r'))
        self.assertEqual(('EU', '$'), self.at_of('NEW5_MD3AAA'))

    def test_changed_between_question_and_yes(self):
        c = self.box()
        self.run_cmd(c)
        self.run_cmd(c, 'EU 1,2')
        self.db._commit_query_bin("UPDATE pms_in_msg SET to_bbs='WW' WHERE BID='Z2_MD3AAA';", ())
        out = c._atfix_answer(b'J\r')
        self.assertIn('@EU set: 1.', out)
        self.assertIn('they have an @BBS now): 2', out)
        self.assertEqual(('WW', 'F'), self.at_of('Z2_MD3AAA'))

    def test_no_late_or_other_answer(self):
        c = self.box()
        self.run_cmd(c)
        self.run_cmd(c, 'EU 1')
        self.assertIn('Cancelled', c._atfix_answer(b'N\r'))
        self.run_cmd(c, 'EU 1')
        self.assertIsNone(c._atfix_answer(b'L\r'))                               # another command: runs
        self.assertIsNone(c._atfix_pending)
        self.run_cmd(c, 'EU 1')
        at, mids, nums, _deadline = c._atfix_pending
        c._atfix_pending = (at, mids, nums, time.time() - 1)
        self.assertIn('Cancelled', c._atfix_answer(b'J\r'))
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))
        self.assertEqual([], self.checks)

    def test_sys_ended_before_yes(self):
        c = self.box()
        self.run_cmd(c)
        self.run_cmd(c, 'EU 1')
        c._BaycomAuth_srv._is_auth = False
        self.assertIn('Sysop only', c._atfix_answer(b'J\r'))
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))

    def test_bad_input(self):
        c = self.box()
        self.assertIn('First ATFIX', self.run_cmd(c, 'EU 1'))
        self.run_cmd(c)
        self.assertIn('Not a valid @BBS: E..U', self.run_cmd(c, 'E..U 1'))
        self.assertIn('Unknown number: 9', self.run_cmd(c, 'EU 1,9'))
        for args in ('EU', 'EU x', 'EU 0', 'EU 3-1'):
            with self.subTest(args):
                self.assertIn('ATFIX [<from no>]', self.run_cmd(c, args))
        self.assertIsNone(c._atfix_pending)
        self.assertEqual(('', 'F'), self.at_of('WP1_MD3AAA'))

    def test_paging(self):
        for n in range(30):
            put_in(self.db, f'P{n}_MD3AAA', to_call='WP', to_bbs='', typ='B', flag='F')
        c = self.box()
        out = self.run_cmd(c)
        self.assertIn('... 13 more: ATFIX 21', out)
        out = self.run_cmd(c, '21')
        self.assertIn('\r 21 ', out)
        self.assertNotIn('... ', out)

    def test_error_is_text(self):
        c = self.box()
        c._bbs.empty_at_preview = lambda: (_ for _ in ()).throw(RuntimeError('db gone'))
        self.assertIn('cannot be read', self.run_cmd(c))


class TestNumsText(unittest.TestCase):

    def test_ranges(self):
        from cli.cli_frontends.cliBOX import _nums_text
        self.assertEqual('1-3, 5, 7, 8, 10-12', _nums_text([12, 1, 2, 3, 5, 7, 8, 10, 11]))
        self.assertEqual('', _nums_text([]))


if __name__ == '__main__':
    unittest.main()
