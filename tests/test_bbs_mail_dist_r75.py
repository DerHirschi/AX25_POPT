"""R75 (KOORDINATION decision A, SECURITY>BBS-86): the distributors of mail clients (SMTP, NNTP POST) are
web_bl_dist and then local_dist (they stay in the box; no setting of its own, the label says it: "Bulletin
distributors for the web and mail clients"); a reply without Distribution header goes into the one of the
original, else web_bl_dist[0], else local_dist[0]. To the own box only a rubric becomes a bulletin of the own box
(is_rubric_name): XYZRUBRIK@<own box> made a new rubric past the sysop list. Memory DB, no socket, no Tk; invented
calls MD<n>xxx."""
import unittest

import cli  # noqa: F401
from bbs.mail_server import mail_submit as ms
from fnc.str_fnc import get_strTab
from test_bbs_nntp_feed import add
from test_bbs_nntp_post_r70 import code, logged_in, post, post_world
from test_bbs_nntp_reply_dist_r74 import reply_to

OWN = 'MD1BOX'


class TestList(unittest.TestCase):
    def test_union_in_order_once(self):
        class Box:
            def get_pms_cfg(self):
                return {'web_bl_dist': ['DEU', 'eu'], 'local_dist': ['LOCAL', 'deu ', 'HOME', '']}
        self.assertEqual(ms._dists(Box()), ['DEU', 'EU', 'LOCAL', 'HOME'])

    def test_no_cfg(self):
        class Box:
            def get_pms_cfg(self):
                return None
        self.assertEqual(ms._dists(Box()), [])
        self.assertEqual(ms._dists(object()), [])

    def test_label_and_tooltip_in_all_languages(self):
        for lang in range(11):
            with self.subTest(lang=lang):
                label, tip = get_strTab('bbs_lbl_web_bl_dist', lang), get_strTab('bbs_tip_web_bl_dist', lang)
                self.assertTrue(label and tip and 'SMTP' in tip and 'NNTP' in tip)
        self.assertIn('Mail-Clients', get_strTab('bbs_lbl_web_bl_dist', 0))
        self.assertIn('mail clients', get_strTab('bbs_lbl_web_bl_dist', 1))
        self.assertIn('mail clients', ms.DIST_PATH)


class TestPost(unittest.TestCase):
    def world(self, web=(), local=('LOCAL', 'HOME')):
        ctx, bbs, _l = post_world(dists=web)
        bbs.cfg['local_dist'] = list(local)
        db = ctx.feed._db
        add(db, 21, dist='LOCAL')
        add(db, 22, dist='DEU')
        db.db.conn.commit()
        return ctx, bbs

    def test_local_distributor_without_web_list(self):
        ctx, bbs = self.world()
        s = logged_in(ctx)
        self.assertEqual(code(post(s, reply_to(''))), b'240')
        self.assertEqual(bbs.sent[-1][3], 'LOCAL')                      # local_dist[0]
        self.assertEqual(code(post(s, reply_to('21_MD2BBS'))), b'240')    # the original in a local distributor
        self.assertEqual(bbs.sent[-1][3], 'LOCAL')
        self.assertEqual(code(post(s, reply_to('', dist_head=b'HOME'))), b'240')
        self.assertEqual(bbs.sent[-1][3], 'HOME')

    def test_order_original_web_local(self):
        ctx, bbs = self.world(web=('WW', 'DEU'))
        s = logged_in(ctx)
        self.assertEqual(code(post(s, reply_to('22_MD2BBS'))), b'240')
        self.assertEqual(bbs.sent[-1][3], 'DEU')                        # the original
        self.assertEqual(code(post(s, reply_to('99_MD2BBS'))), b'240')
        self.assertEqual(bbs.sent[-1][3], 'WW')                         # web_bl_dist[0] before local_dist[0]

    def test_net_distributor_still_needs_the_sysop_list(self):
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), reply_to('22_MD2BBS'))
        self.assertEqual(code(reply), b'441')
        self.assertIn(b'distributor DEU not allowed', reply.data)
        self.assertIn(b'for the web and mail clients', reply.data)
        self.assertEqual(bbs.sent, [])

    def test_both_empty_no_bulletins(self):
        ctx, _bbs = self.world(local=())
        reply = post(logged_in(ctx), reply_to(''))
        self.assertEqual(code(reply), b'441')
        self.assertIn(b'the sysop list is empty', reply.data)


class TestReplyToOwnBox(unittest.TestCase):
    """ TW-R75-1 (KOORDINATION>BBS-182): SMTP makes ALL@<own box> a bulletin of the own box (rule 3); a news reply
        to it names the own box as distributor and was refused with 441 """
    def world(self, web=('WW',), local=('LOCAL',)):
        ctx, bbs, _l = post_world(dists=web)
        bbs.cfg['local_dist'] = list(local)
        add(ctx.feed._db, 31, rubric='AMSAT', dist=OWN)            # what SMTP stored for AMSAT@MD1BOX
        ctx.feed._db.db.conn.commit()
        return ctx, bbs

    def test_reply_to_the_own_box_bulletin(self):
        ctx, bbs = self.world()
        s = logged_in(ctx)
        self.assertEqual(code(post(s, reply_to('31_MD2BBS'))), b'240')
        self.assertEqual(bbs.sent[-1][1:4], ('B', 'AMSAT', OWN))
        self.assertEqual(code(post(s, reply_to('', dist_head=OWN.encode()))), b'240')     # the header names it
        self.assertEqual(bbs.sent[-1][3], OWN)
        self.assertEqual(code(post(s, reply_to('', dist_head=OWN.lower().encode() + b'-3'))), b'441')

    def test_still_needs_a_distributor_list(self):
        """ like SMTP rule 3: only while bulletins of mail clients are on (a list not empty) """
        ctx, bbs = self.world(web=(), local=())
        reply = post(logged_in(ctx), reply_to('31_MD2BBS'))
        self.assertEqual(code(reply), b'441')
        self.assertIn(b'the sysop list is empty', reply.data)
        self.assertEqual(bbs.sent, [])

    def test_another_box_is_still_refused(self):
        ctx, bbs = self.world()
        reply = post(logged_in(ctx), reply_to('', dist_head=b'MD3BOX'))
        self.assertEqual(code(reply), b'441')
        self.assertEqual(bbs.sent, [])

    def test_without_own_call_nothing_changes(self):
        ctx, bbs = self.world()
        bbs.cfg['user'] = ''
        self.assertEqual(code(post(logged_in(ctx), reply_to('31_MD2BBS'))), b'441')


class TestOwnBoxOnlyRubrics(unittest.TestCase):
    """ SECURITY>BBS-86 tests """
    def cls(self, local, users=(), dists=('DL',)):
        return ms.classify(local, OWN, list(dists), [OWN], own=OWN, themes=(), rubric=lambda n: False,
                           is_user=lambda n: n in users)

    def test_unknown_name_to_the_own_box_is_refused(self):
        for local in ('XYZRUBRIK', 'IRGENDWAS'):
            with self.subTest(local):
                with self.assertRaises(ms.Refused) as cm:
                    self.cls(local)
                self.assertEqual((cm.exception.code, cm.exception.status), ('550', '5.7.1'))
        with self.assertRaises(ms.Refused):
            ms.classify('XYZRUBRIK', OWN + '.#XX.DEU.EU', ['DL'], [OWN], own=OWN)

    def test_rubric_to_the_own_box_is_a_bulletin(self):
        self.assertEqual(self.cls('ALL'), ms.Rcpt('B', 'ALL', OWN, f'ALL@{OWN}'))
        got = ms.classify('INFO', OWN + '.#XX.DEU.EU', ['DL'], [OWN], own=OWN)
        self.assertEqual((got.typ, got.at), ('B', OWN))

    def test_a_user_named_like_a_rubric_gets_a_pn(self):
        self.assertEqual(self.cls('INFO', users=('INFO',)).typ, 'P')

    def test_own_box_in_the_list_takes_any_name(self):
        self.assertEqual(self.cls('XYZRUBRIK', dists=('DL', OWN)).typ, 'B')


if __name__ == '__main__':
    unittest.main()
