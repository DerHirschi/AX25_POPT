"""R68 (KOORDINATION, user decision): NNTP group names <prefix>.<RUBRIC> as a choice, config group_case 'lower'
(default, bbs.afu) or 'upper' (bbs.AFU); the search stays case-blind and the alias without a prefix stays.
bbs_nntp.md 3.3 and 9; GUI field in the Mail-Server tab (no sub-tab). Memory SQLite, invented calls."""
import unittest

from bbs.mail_server import newsfeed as nf
from bbs.mail_server.cfg_apply import AUDIT_KEYS_SERVER
from cfg.mail_srv_cfg import check_nntp, getNew_nntp_cfg, normalize_nntp_cfg
from test_bbs_nntp_feed import World
from test_bbs_nntp_session import code, logged_in, world


class Config(unittest.TestCase):
    def test_default_lower_and_values(self):
        self.assertEqual(getNew_nntp_cfg()['group_case'], 'lower')
        self.assertEqual(normalize_nntp_cfg({'group_case': 'upper'})['group_case'], 'upper')
        for bad in ('UPPER', 'mixed', 1, None):
            self.assertEqual(normalize_nntp_cfg({'group_case': bad})['group_case'], 'lower', bad)

    def test_check_and_audit(self):
        base = dict(getNew_nntp_cfg(), on=True, port=10094)
        self.assertEqual(check_nntp(dict(base, group_case='upper')), [])
        self.assertEqual(check_nntp(dict(base, group_case='x')), [['group_case', 'mailsrv_err_case']])
        self.assertIn('group_case', AUDIT_KEYS_SERVER['nntp'])


class Upper(unittest.TestCase):
    def test_names(self):
        self.assertEqual(nf.group_name('bbs', 'AFU'), 'bbs.afu')
        self.assertEqual(nf.group_name('bbs', 'AFU', 'upper'), 'bbs.AFU')
        w = World({'group_case': 'upper'})
        self.assertEqual([g.name for g in w.feed.groups()], ['bbs.AMSAT', 'bbs.DX'])

    def test_session_names_and_case_blind_search(self):
        ctx, _db, _c = world({'group_case': 'upper'})
        s = logged_in(ctx)
        for line in (b'GROUP bbs.AMSAT', b'GROUP bbs.amsat', b'GROUP AMSAT', b'GROUP amsat'):
            with self.subTest(line):
                self.assertEqual(s.handle(line).data, b'211 3 1 3 bbs.AMSAT\r\n')
        self.assertIn(b'bbs.AMSAT 3 1 n', s.handle(b'LIST ACTIVE').data)
        head = s.handle(b'HEAD 1').data
        self.assertIn(b'Newsgroups: bbs.AMSAT\r\n', head)
        self.assertNotIn(b'bbs.amsat', head)
        over = s.handle(b'OVER 1').data
        self.assertIn(b'Xref: MD1BOX bbs.AMSAT:1', over)
        self.assertEqual(code(s.handle(b'GROUP BBS.NOSUCH')), b'411')

    def test_lower_default_unchanged(self):
        ctx, _db, _c = world()
        s = logged_in(ctx)
        self.assertEqual(s.handle(b'GROUP bbs.AMSAT').data, b'211 3 1 3 bbs.amsat\r\n')
        self.assertIn(b'Newsgroups: bbs.amsat\r\n', s.handle(b'HEAD 1').data)


if __name__ == '__main__':
    unittest.main()
