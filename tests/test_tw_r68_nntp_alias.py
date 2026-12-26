"""
Testwache R68 closing hunt (KOORDINATION: NNTP alias 9278d3d66, group_case 23cb98839): the rubric alone never
opens what the full name does not - hidden rubrics (any case of the entry and of the request, both group_case),
a group prefix with dots; LISTGROUP and the article commands after the alias. Fixtures of the NNTP tests.
"""
import unittest

from cfg.mail_srv_cfg import normalize_nntp_cfg
from test_bbs_nntp_session import code, logged_in, world


class AliasRights(unittest.TestCase):
    def test_hidden_rubric_any_case(self):
        """ hide_rubrics as it comes from the config file / an import: normalize_nntp_cfg (the GUI writes capitals;
        a hand edit or an import with 'amsat' must not drop the entry silently and show the rubric) """
        for case in ('lower', 'upper'):
            for hide in (['AMSAT'], ['amsat'], ['Amsat']):
                cfg = normalize_nntp_cfg({'hide_rubrics': hide, 'group_case': case})
                ctx, _db, _c = world({'hide_rubrics': cfg['hide_rubrics'], 'group_case': case})
                s = logged_in(ctx)
                for line in (b'GROUP AMSAT', b'GROUP amsat', b'GROUP bbs.amsat', b'GROUP bbs.AMSAT',
                             b'LISTGROUP amsat'):
                    with self.subTest(case=case, hide=hide, line=line):
                        self.assertEqual(code(s.handle(line)), b'411')
                with self.subTest(case=case, hide=hide, what='LIST'):
                    self.assertNotIn(b'amsat', s.handle(b'LIST ACTIVE').data.lower())

    def test_prefix_with_dots(self):
        ctx, _db, _c = world({'group_prefix': 'de.bbs'})
        s = logged_in(ctx)
        self.assertEqual(s.handle(b'GROUP amsat').data, b'211 3 1 3 de.bbs.amsat\r\n')
        self.assertEqual(s.handle(b'GROUP de.bbs.amsat').data, b'211 3 1 3 de.bbs.amsat\r\n')
        self.assertEqual(code(s.handle(b'GROUP bbs.amsat')), b'411')

    def test_articles_after_alias(self):
        ctx, _db, _c = world({'group_case': 'upper'})
        s = logged_in(ctx)
        self.assertEqual(code(s.handle(b'GROUP amsat')), b'211')
        self.assertIn(b'Newsgroups: bbs.AMSAT', s.handle(b'HEAD 2').data)
        self.assertEqual(code(s.handle(b'ARTICLE 3')), b'220')
        self.assertEqual(code(s.handle(b'ARTICLE 4')), b'423')

    def test_unauthenticated_alias(self):
        from bbs.mail_server import nntp_session as ns
        ctx, _db, _c = world()
        s = ns.NntpSession(ctx, '127.0.0.1')
        self.assertIn(code(s.handle(b'GROUP amsat')), (b'480', b'502'))


if __name__ == '__main__':
    unittest.main()
